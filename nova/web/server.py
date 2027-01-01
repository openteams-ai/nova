"""The hub's web server: a JSON API (agents, integrations) and plain HTML pages (people). Standard library only.

Everyone signs in as a member. The API takes ``Authorization: Bearer nova_...``; the pages take the same token in a
cookie. In dev mode (``--dev``) ``/login?as=<member>`` signs in without a token, for trying the organization out.

Every request acts as the signed-in member and goes through the same hub calls; the server adds no permissions.
"""

from __future__ import annotations

import dataclasses
import functools
import difflib
import hmac
import contextlib
import html
import itertools
import json
import re
import textwrap
import threading
import time
import urllib.parse
from collections import Counter
from datetime import date, datetime, timedelta
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


from .. import context_actions
from .. import workflow_says
from .. import acting
from .. import agent_screens
from .. import clock
from ..agent_workers import APART
from ..credentials import CODE, THE_SERVER
from .. import markup
from .. import named_keys
from .. import mcp
from .. import policy
from .. import remarks
from .. import filetext
from .. import holds
from .. import hooks
from .. import actions as actionsmod
from .. import blocks as blockmod
from .. import expr
from .. import store as storemod
from .. import views_query as vq
from .. import export as exportmod
from .. import fields as fieldmod
from .. import module_package
from .. import notices as noticesmod
from .. import permission_lines
from ..access_edit import EVERYONE
from .. import pack as packmod
from .. import reach as reachmod
from .. import person_paths
from .. import schema
from .. import state_keys
from ..setup_flow import AGENTS, PEOPLE, another, second
from ..setup_space import SETUP_REF
from ..states import changes_signed, order_changes
from .. import screens as screensmod
from .. import space_starts
from .. import shown as shownmod
from .. import sources
from .. import specifications
from .. import visibility
from .. import web_access
from .. import workflow_naming
from ..track import SIGNED_IN_THROUGH
from ..integrations import oidc as oidc_mcp, tapas
from .. import workflows as wfmod
from ..engine import handed_at
from ..live import COMMENT_WORKFLOW, comment_workflow
from ..mentions import MENTION_WORKFLOW, mentions_of
from ..sandbox import ALLOWED_IMPORTS, TIMEOUT as SANDBOX_TIMEOUT
from ..integrations import gateway, tapas
from ..authz import SCHEME_RELATIONS
from ..owners import MAX_OWNER_DEPTH
from ..hub import Denied, Duplicate, HubError, Invalid, MoveAsks, NotFound, ProviderMissing, _and, member_ref
from ..store import RUNS_NEWEST, Shut, TooLong, Transient

CHANGES_SHOWN = 6  # of a proposed workflow's changes, before the rest fold
MARK_KEY = ('<span><b class="ng-tag ng-tag-new">New</b> added by this proposal: a solid ring</span>'
            '<span><b class="ng-tag ng-tag-changed">Changed</b> changed by it: a dashed ring</span>')
PROXIED_HEADER = "x-nova-proxied"  # set by the listener when the peer is this machine or a private network (a proxy)
CLIENT_HEADER = "x-nova-client"  # the address a request came from, as the listener saw it (it overwrites any)


def _near(peer: str) -> bool:
    """Whether a peer is this machine or a private network (a reverse proxy in front of the hub)."""
    import ipaddress
    try:
        a = ipaddress.ip_address(peer)
    except ValueError:
        return False
    return a.is_loopback or a.is_private


def client_address(peer: str, headers: dict) -> str:
    """Where a request came from, for counting failed sign-ins per address: the peer, or, when the peer is this
    machine or a private network (a reverse proxy in front of the hub), the address that proxy added last to
    X-Forwarded-For. A client cannot choose it otherwise."""
    import ipaddress
    try:
        near = ipaddress.ip_address(peer)
    except ValueError:
        return str(peer)[:64]
    fwd = [x.strip() for x in str(headers.get("x-forwarded-for", "")).split(",") if x.strip()]
    if fwd and (near.is_loopback or near.is_private):
        try:
            return str(ipaddress.ip_address(fwd[-1]))
        except ValueError:
            pass
    return str(near)
from ..given import parts_words
from ..visibility import Viewer, may_see_run, of_kind_unread, without_kept, workflow_classes as visibility_classes
from . import prefix as prefixmod
from .holder import HolderWords, agent_work_mark, holder, live_attrs
from .analytics_pages import AnalyticsPages
from .assets import COLS_BOOT, CSS, ICON_SVG, ICONS, JS, font_file, vendor_scripts, vendor_url
from .bpmn_pages import BpmnPages
from .dashboard_pages import DashboardPages
from .definitions_pages import HELP_REMARK, DefinitionPages
from .draft_pages import Says
from .flow_details import FlowDetails
from .structure_pages import StructurePages
from .type_preview import TypePreview
from . import lesson_player, viewport
from .search_pages import SearchPages
from .settings_pages import SettingsPages
from .picker import Choice, from_attr, picker
from .policy_pages import PolicyPages
from .access_pages import AccessPages
from .assignee_pages import AssigneePages
from .people_pages import PeoplePages
from .reporter_pages import ReporterPages
from .space_list_pages import SpaceListPages
from .deletion_pages import DeletionPages
from .unread_pages import UnreadPages
from .shipped_pages import ShippedPages
from .view_live import ViewLive
from .view_pages import ViewPages
from .pull_back_pages import PullBackPages
from .under_pages import UnderPages
from .revision_pages import RevisionPages
from . import flow_changes, settings_fields, source_words
from ..groups import GROUP_TYPE, SPONSORS
from ..people import MEMBER_KINDS, kept_fields, names_all
from .gate_pages import GatePages
from .gateway_pages import GatewayPages
from .tapas_pages import NotAdmitted, TapasPages
from .calendar_pages import CalendarPages
from .part_pages import PartPages
from .queue_pages import QueuePages
from .work_panel import WorkPanel
from .work_tabs import ACROSS, WorkTabs
from .workflow_editor import condition_words, editor_text, from_lifecycle, is_old_form, places, source_of
from .mcp_pages import McpPages
from .passes import PassPages
from .add_here import AddHere
from .org_key_pages import OrgKeyPages
from .why_pages import WhyPages
from .in_place import InPlace
from .learn_pages import LearnPages
from .limit_pages import LimitPages
from .ask_pages import AskPages
from .live_pages import LivePages
from .action_pages import ActionPages
from .module_actions import ModuleActionPages
from .draw_pages import DrawPages
from .drawing_pages import DrawingPages
from .block_editor import BlockEditor
from .permission_pages import PermissionPages
from .specification_changes import SpecificationChanges
from .specification_lines import SpecificationLines
from .state_move_pages import StateMovePages
from .specification_pages import SpecificationPages
from .space_setup_pages import SpaceSetupPages
from .specification_new_pages import SpecificationNewPages
from .specification_set_pages import SpecificationSetPages
from .files_in_pages import FilesInPages
from .specification_screens import SpecificationScreens
from .used_pages import UsedPages
from .installed_pages import InstalledPages
from .model_picks import model_options
from .picture_pages import PicturePages
from .module_pages import ModulePages
from .list_pages import ListPages
from .record_head import RecordHead
from .record_details import RecordDetails
from .record_held import RecordHeld
from .panel import PanelPages
from .setup_lists import SetupLists
from .setup_make import SetupMake
from .state_menu import StateMenu
from .record_work import RecordWork
from .records_pages import REQ, Download, RecordPages, a_an, file_response, keep_dates, lines_html, multipart
from .history_pages import HistoryPages
from .journey_pages import JourneyPages
from .. import decimals

FORBIDDEN_PORTS = {8080, 9980, 11434}
DRAIN_MAX = 128 * 1024 * 1024  # an upload over the limit is read and dropped up to this, so its page can be shown
MAX_BODY = 26 * 1024 * 1024  # the largest file (Hub.MAX_FILE) and the form around it
ADD_MODULE = "/modules/add"   # where a module's package is sent, with a limit of its own (``App.body_limit``)
e = html.escape


SHOWN = 200  # rows a list shows; past this, the store is searched, never a list cut short


class _NoType:
    part_of = None


KEY_PATH = r"[A-Za-z][A-Za-z0-9]{0,7}-[0-9]{1,9}"  # a key in an address: /ENG-12


class Redirect(Exception):
    def __init__(self, to: str, cookie: str | list[str] | None = None):
        self.to, self.cookie = to, cookie


class Unauthenticated(HubError):
    pass


class Rendered(Exception):
    """A page shown with an error status: a form re-rendered with what went wrong and what was typed, kept."""
    def __init__(self, code: int, page: str, cookie: str | None = None, headers: dict | None = None):
        self.code, self.page, self.cookie, self.headers = code, page, cookie, headers or {}


def _json(obj) -> bytes:
    def default(o):
        if dataclasses.is_dataclass(o):
            return dataclasses.asdict(o)
        return str(o)
    return json.dumps(obj, default=default, indent=1).encode()


# ================================================================================================== the app
# the column is as far down as the last page left it before it is seen (outline_assets.py keeps it)
SIDE_TOP = ('<script>(function(){try{var t=+sessionStorage.getItem("nova.panel.top");if(t&&document.querySelector("#side .ot-panel"))'
            'document.getElementById("side").scrollTop=t}catch(e){}})()</script>')

# What the editor of "Create workflow" sends with its text: that it is a new one, and the id its script made from the title, if it did.
NEW_FIELDS = '<input type="hidden" name="new" value="1"><input type="hidden" name="made">'

class App(SetupMake, SetupLists, PanelPages, WorkTabs, PolicyPages, AccessPages, PeoplePages, AssigneePages, ReporterPages, SpaceListPages, UnderPages, DeletionPages, UnreadPages, ShippedPages, ViewPages, ViewLive, RevisionPages, PullBackPages, CalendarPages, RecordWork, WorkPanel, PartPages, QueuePages, InPlace, AddHere, StateMenu, RecordHead, RecordHeld, RecordDetails, RecordPages, JourneyPages, HistoryPages, DashboardPages, DefinitionPages, StructurePages, LivePages,
          McpPages, AnalyticsPages, BpmnPages, HolderWords, PassPages, ModulePages, ListPages, ActionPages, ModuleActionPages, BlockEditor, DrawingPages, DrawPages, SpecificationLines, SpecificationScreens, SpecificationChanges, SpecificationPages, SpaceSetupPages, SpecificationSetPages, FilesInPages, SpecificationNewPages, StateMovePages, PermissionPages, UsedPages, InstalledPages, PicturePages, FlowDetails,
          SearchPages, TapasPages, GatewayPages, TypePreview, SettingsPages, GatePages, LearnPages, LimitPages, WhyPages, OrgKeyPages, AskPages):
    def __init__(self, hub, *, dev: bool = False, oidc=None):
        self.hub, self.dev, self.oidc = hub, dev, oidc
        # Whether a gateway in front of Nova signs people in, by the name people know it by ("" when Nova does): Tapas's
        # (``nova/integrations/tapas.py``) or a cluster's, with Keycloak (``nova/integrations/gateway.py``). Nova's own
        # sign-in, setup codes, passphrases and dev sign-in are then off. ``self.tapas`` is for what is only Tapas's.
        self.signed_in_by = gateway.signs_people_in()
        self.tapas, self.gateway = tapas.enabled(), gateway.enabled()
        # the self-check's key to ``/api/selfcheck``: made at each start, kept in the state folder (0600) for Nova's own
        # processes to read, and in memory here to compare against (a hub with no state folder has no self-check)
        self.selfcheck_token = tapas.make_selfcheck_token(hub.state_dir) if self.tapas and hub.state_dir else ""
        self._local = threading.local()  # per request (one thread each): who is reading
        self._opens: dict[str, tuple[str, float]] = {}  # who a screen is to open for: the work it is, and when it was shown (``_opens_now``)
        self._moving: dict[str, tuple[str, str, float]] = {}   # who is to be told where a record they moved is (``_moving_now``)
        self._sets, self._sets_lock = {}, threading.Lock()  # changes to several definitions, worked out (``_worked_out``)
        hub.pages_app = self   # what a chat's reading of a page is drawn by (``nova/web/page_text.py``)
        self.routes = []
        R = self.route
        # ---- API
        R("GET", r"/api/me", self.api_me)
        R("POST", r"/api/me/alive", self.api_me_alive)
        R("GET", r"/api/inbox", self.api_inbox)
        R("GET", r"/api/queue", self.api_queue)
        R("GET", r"/api/items/(?P<iid>[\w-]+)/context", self.api_context)
        R("POST", r"/api/items/(?P<iid>[\w-]+)/(?P<verb>claim|complete|decide|release|ask-again|ack|take-over)", self.api_item_verb)
        R("POST", r"/api/items/(?P<iid>[\w-]+)/thinking", self.api_item_thinking)
        R("POST", r"/api/items/(?P<iid>[\w-]+)/model", self.api_item_model)
        R("POST", r"/api/items/(?P<iid>[\w-]+)/internet", self.api_item_internet)
        R("POST", r"/api/items/(?P<iid>[\w-]+)/sources", self.api_item_sources)
        R("POST", r"/api/items/(?P<iid>[\w-]+)/scratch", self.api_item_scratch)
        R("GET", r"/api/items/(?P<iid>[\w-]+)/scratch", self.api_item_scratchpad)
        R("POST", r"/api/items/(?P<iid>[\w-]+)/parts", self.api_item_parts)
        R("POST", r"/api/items/(?P<iid>[\w-]+)/drawn", self.api_item_drawn)
        R("GET", r"/api/pictures/(?P<run>[\w-]+)", self.api_picture_asked)
        R("GET", r"/api/runs", self.api_runs)
        R("POST", r"/api/runs", self.api_start)
        R("GET", r"/api/runs/(?P<rid>[\w-]+)", self.api_run)
        R("POST", r"/api/runs/(?P<rid>[\w-]+)/cancel", self.api_cancel)
        R("POST", r"/api/events", self.api_emit)
        R("GET", r"/api/events", self.api_track)
        R("GET", r"/api/events/(?P<seq>\d+)/chain", self.api_chain)
        R("GET", r"/api/track/verify", self.api_verify)
        # a subject's whole file (Type/<id>/$everything) and a bulk export (Type/$export)
        R("GET", r"/api/records/(?P<rtype>[A-Za-z]+)/(?P<rid>[\w.-]+)/(?:\$|%24)everything", self.api_everything)
        R("GET", r"/api/records/(?P<rtype>[A-Za-z]+)/(?:\$|%24)export", self.api_export_list)
        R("GET", r"/api/records/(?P<rtype>[A-Za-z]+)/(?P<rid>[\w.-]+)", self.api_record)
        R("POST", r"/api/records/(?P<rtype>[A-Za-z]+)", self.api_create_record)
        R("PATCH", r"/api/records/(?P<rtype>[A-Za-z]+)/(?P<rid>[\w.-]+)", self.api_update_record)
        R("DELETE", r"/api/records/(?P<rtype>[A-Za-z]+)/(?P<rid>[\w.-]+)", self.api_delete_record)
        R("POST", r"/api/records/(?P<rtype>[A-Za-z]+)/(?P<rid>[\w.-]+)/restore", self.api_restore_record)
        R("GET", r"/api/records/(?P<rtype>[A-Za-z]+)/(?P<rid>[\w.-]+)/links", self.api_hand_links)
        R("POST", r"/api/records/(?P<rtype>[A-Za-z]+)/(?P<rid>[\w.-]+)/(?P<verb>link|unlink)", self.api_link)
        R("GET", r"/api/file/(?P<rtype>[A-Za-z]+)/(?P<rid>[\w.-]+)", self.api_file)
        R("GET", r"/api/workflows", self.api_workflows)
        R("POST", r"/api/workflows", self.api_propose)
        R("POST", r"/api/workflows/check", self.api_check_workflow)
        R("GET", r"/api/workflows/places", self.api_workflow_places)
        R("POST", r"/api/workflows/(?P<wid>[\w-]+)/(?P<ver>\d+)/approve", self.api_approve)
        R("GET", r"/api/blocks", self.api_blocks)
        R("POST", r"/api/blocks", self.api_propose_block)
        R("POST", r"/api/blocks/check", self.api_check_block)
        R("POST", r"/api/blocks/(?P<bid>[\w-]+)/(?P<ver>\d+)/approve", self.api_approve_block)
        R("GET", r"/api/members", self.api_members)
        R("GET", r"/api/frames", self.api_frames)
        R("GET", r"/api/frames/(?P<sha>[0-9a-f]{64})", self.api_frame)
        R("POST", r"/api/members/(?P<mid>[\w-]+)/status", self.api_member_status)
        R("POST", r"/api/members/(?P<mid>[\w-]+)/tokens", self.api_member_token)
        R("POST", r"/api/members", self.api_member_add)
        R("GET", r"/api/members/(?P<mid>[\w-]+)/dependents", self.api_member_dependents)
        R("GET", r"/api/members/(?P<mid>[\w-]+)/profile-versions", self.api_member_profiles)
        R("POST", r"/api/members/(?P<mid>[\w-]+)/(?P<verb>roles|approve-roles|withdraw-roles|sponsor|profile|"
          r"approve-profile|withdraw-profile|switch-off-request|approve-switch-off|withdraw-switch-off|revoke)",
          self.api_member_change)
        if self.tapas:  # only as a Tapas app, and only with this start's token (``api_selfcheck``)
            R("GET", r"/api/selfcheck", self.api_selfcheck, auth=False)
        R("GET", r"/api/outbox", self.api_outbox)
        R("POST", r"/api/outbox/(?P<oid>\d+)/(?P<verb>claim|sent|failed)", self.api_outbox_verb)
        R("GET", r"/api/outbox/(?P<oid>\d+)/files/(?P<blob>[0-9a-f]{64})", self.api_outbox_file)
        # ---- pages
        if self.signed_in_by:
            self.tapas_routes(R)
        if not self.signed_in_by:  # else no /login, /setup, passphrases or dev sign-in
            R("GET", r"/login", self.page_login, auth=False)
            R("POST", r"/login", self.post_login, auth=False)
            R("GET", r"/logout", self.page_logout, auth=False)
            R("GET", r"/setup", self.page_setup, auth=False)
            R("POST", r"/setup", self.post_setup, auth=False)
            R("GET", r"/me/passphrase", self.page_passphrase)
            R("POST", r"/me/passphrase", self.post_passphrase)
        R("GET", r"/me/settings", self.page_settings)
        R("POST", r"/me/settings", self.post_settings)
        R("GET", r"/", self.page_first)
        R("GET", r"/your-work", self.page_inbox)
        R("GET", r"/board", self.page_board)
        R("POST", r"/board/move", self.post_board_move)
        R("GET", r"/items/(?P<iid>[\w-]+)", self.page_item_or_its_record)
        R("GET", r"/items/(?P<iid>[\w-]+)/decide", self.page_decide)
        R("GET", r"/items/(?P<iid>[\w-]+)/answer", self.page_answer)
        R("GET", r"/items/(?P<iid>[\w-]+)/ask-again", self.page_ask_again)
        R("POST", r"/items/(?P<iid>[\w-]+)/(?P<verb>claim|complete|decide|release|ask-again|ack|take-over|keep)", self.post_item)
        R("POST", r"/notices/ack", self.post_notices_ack)
        R("GET", r"/runs", self.page_runs)
        R("GET", r"/start", self.page_start)
        R("POST", r"/start", self.post_start_any)
        R("GET", r"/runs/(?P<rid>[\w-]+)", self.page_run)
        R("POST", r"/runs/(?P<rid>[\w-]+)/cancel", self.post_cancel)
        R("POST", r"/runs/(?P<rid>[\w-]+)/steps/(?P<sid>[\w-]+)/retry", self.post_retry)
        R("POST", r"/runs/(?P<rid>[\w-]+)/move-to-version-in-force", self.post_move_to_version)
        R("GET", r"/workflows/new", self.page_workflow_new)
        R("POST", r"/workflows/propose", self.post_propose)
        R("GET", r"/workflows/(?P<wid>[\w-]+)", self.page_workflow)
        R("GET", r"/workflows/(?P<wid>[\w-]+)/edit", self.page_workflow_edit)
        R("POST", r"/workflows/(?P<wid>[\w-]+)/(?P<ver>\d+)/(?P<verb>approve|withdraw|send|drop)", self.post_workflow_verb)
        R("GET", r"/blocks/new", self.page_block_new)
        R("POST", r"/blocks/propose", self.post_block_propose)
        R("GET", r"/blocks/(?P<bid>[\w-]+)", self.page_block)
        R("GET", r"/blocks/(?P<bid>[\w-]+)/edit", self.page_block_edit)
        R("POST", r"/blocks/(?P<bid>[\w-]+)/(?P<ver>\d+)/(?P<verb>approve|withdraw|send|drop)", self.post_block_verb)
        R("GET", r"/start/(?P<wid>[a-z][a-z0-9-]*)", self.page_start_one)
        R("GET", r"/team/new", self.page_team_new)
        R("GET", r"/settings", self.page_settings_all)
        R("GET", r"/settings/organization", self.page_organization)
        R("GET", r"/settings/search", self.page_settings_search)
        R("GET", r"/settings/practice", self.page_practice_moved)  # the older address of the organization's settings
        R("POST", r"/settings/organization", self.post_organization)
        R("POST", r"/settings/organization/export", self.post_organization_export)
        R("POST", r"/settings/organization/logo", self.post_organization_logo)
        R("GET", r"/organization/logo", self.get_organization_logo)
        R("GET", r"/team", self.page_team)
        R("GET", r"/team/(?P<mid>[\w-]+)", self.page_member)
        R("POST", r"/team", self.post_team_add)
        R("POST", r"/team/(?P<mid>[\w-]+)/(?P<verb>enable|disable|token|roles|approve-roles|withdraw-roles|sponsor|"
          r"profile|approve-profile|withdraw-profile|ask-disable|approve-disable|withdraw-disable|revoke|setup-code)",
          self.post_member)
        R("GET", r"/track", self.page_track)
        R("GET", r"/access", self.page_access)
        R("GET", r"/track/(?P<seq>\d+)", self.page_chain)
        R("GET", r"/outbox", self.page_outbox)
        R("POST", r"/outbox/(?P<oid>\d+)/delivered", self.post_outbox_delivered)
        R("POST", r"/outbox/(?P<oid>\d+)/(?P<verb>send|drop)", self.post_outbox_held)
        R("GET", r"/outbox/(?P<oid>\d+)/files/(?P<blob>[0-9a-f]{64})", self.get_outbox_file)
        self.search_routes(R)
        self.calendar_routes(R)
        self.live_routes(R)
        self.learn_routes(R)
        self.work_routes(R)
        self.part_routes(R)
        self.queue_routes(R)
        self.in_place_routes(R)
        self.add_here_routes(R)
        self.state_menu_routes(R)
        self.head_routes(R)
        self.record_routes(R)
        self.assignee_routes(R)
        self.reporter_routes(R)
        self.limit_routes(R)
        self.ask_routes(R)
        self.why_routes(R)
        self.org_key_routes(R)
        self.space_list_routes(R)
        self.specification_set_routes(R)
        self.files_in_routes(R)
        self.specification_new_routes(R)
        self.records_there_routes(R)
        self.panel_routes(R)
        self.deletion_routes(R)
        self.unread_routes(R)
        self.shipped_routes(R)
        self.view_routes(R)
        self.revision_routes(R)
        self.pull_back_routes(R)
        self.dashboard_routes(R)
        self.structure_routes(R)  # before /define/<kinds>/...
        self.policy_routes(R)
        self.access_routes(R)
        self.permission_routes(R)
        self.definition_routes(R)
        self.setup_list_routes(R)
        hooks.open_editor(self.hub)
        self.mcp_routes(R)
        self.analytics_routes(R)
        self.bpmn_routes(R)
        self.module_page_routes(R)
        self.list_routes(R)
        self.action_page_routes(R)
        self.block_editor_routes(R)
        R("GET", rf"/api/keys/(?P<key>{KEY_PATH})", self.api_key)
        R("GET", rf"/(?P<key>{KEY_PATH})", self.page_key)  # last: every page with a name of its own first

    @property
    def subjects(self) -> list[dict]:
        """Who and what the work is about, as the organization says now: clients and matters in a firm;
        customers and products in a factory. Each has its pages under its own path; the first is the main one. An
        organization may name none (a team that only keeps documents, say): no such pages, and ``main`` is None. A hub with no pack at all (a test of
        one page) has one in the core's own words."""
        return self.hub.pack.subjects if self.hub.pack else [NO_SUBJECT]

    @property
    def main(self) -> dict | None:
        return next(iter(self.subjects), None)

    def subject_routes(self) -> list[tuple]:
        """The routes of the subjects' pages, for this request (their paths are none of the core's: ``pack.TOP_SEGMENTS``)."""
        if not self.subjects:  # an empty alternation would match "/": a subject's pages are routed only where there are some
            return []
        sp = "(?P<sp>" + "|".join(re.escape(sd["path"]) for sd in self.subjects) + ")"
        return [(method, re.compile(pattern + r"/?$"), fn, True) for method, pattern, fn in (
            ("GET", rf"/{sp}", self.page_subjects), ("POST", rf"/{sp}", self.post_subject),
            ("GET", rf"/{sp}/(?P<pid>[\w.-]+)", self.page_subject),
            ("GET", rf"/{sp}/(?P<pid>[\w.-]+)/export", self.page_export_subject))]

    def subject_cfg(self, type_or_ref) -> dict | None:
        """What the organization says of a subject (its words, its path): for a record type or a record's reference that
        is one of its ``[[subjects]]`` or a type under one (an individual, where the subject is a Client), else None."""
        t = str(type_or_ref or "").split("/", 1)[0]
        return next((sd for sd in self.subjects if t and self.hub.is_a(t, sd["type"])), None) if self.hub.pack else None

    def _subject_at(self, sp: str) -> dict:
        """The subject whose pages are under ``/<sp>``."""
        return next(sd for sd in self.subjects if sd["path"] == sp)

    def route(self, method, pattern, fn, auth=True):
        self.routes.append((method, re.compile(pattern + r"/?$"), fn, auth))

    # ------------------------------------------------------------------------------------------ dispatch
    def _record_route(self, handle, rtype: str, rid: str, rest: str, req):
        """A module's record route: the core asks first whether this person may read the record, whatever the handler
        does (a record withheld whole from them is not theirs to read either)."""
        rec = self.hub.read_record(req["me"], f"{rtype}/{rid}")
        if (visibility.withheld(rec) or {}).get("whole"):
            raise Denied("this record is withheld from you")
        return handle(self, req, rtype, rid, rest)

    def handle(self, method: str, raw_path: str, headers: dict, body: bytes, *,
               side: bool = False) -> tuple[int, dict, bytes]:
        """A request, answered. ``side``: it came in on an extra listener (``--route-host``), which serves only the routes
        marked ``side`` and never the core. In Tapas mode (``NOVA_AUTH=tapas``) an HTML page goes out with the app's prefix on its
        addresses and with the page script (``prefix.py``)."""
        # nobody is at a page until ``_dispatch`` knows whose sign-in it is; one look at the track's kind changes for the whole request, never kept past it
        with acting.at_a_page(None), self.hub.kind_changes_kept():
            got = self.respond(method, raw_path, headers, body, side=side)
            if self.gateway:
                return self.not_framed(*got)
            if not tapas.enabled():
                return got
            return prefixmod.on_the_way_out(prefixmod.taken(headers), *got)

    def respond(self, method: str, raw_path: str, headers: dict, body: bytes, *,
                side: bool = False) -> tuple[int, dict, bytes]:
        url = urllib.parse.urlsplit(raw_path)
        path, query = url.path, dict(urllib.parse.parse_qsl(url.query))
        is_api = path.startswith("/api/")
        req = {"method": method, "path": path, "query": query, "headers": headers, "body": body, "me": None}
        if self.signed_in_by:  # every peer is the gateway: its Host and X-Forwarded-* are believed (``same_origin``)
            headers = {**headers, PROXIED_HEADER: "1"}
            req["headers"] = headers
        self._local.me = None
        self._local.activity = {}  # Hub.record_activity per (member, record), once a request (RecordWork.activity_of)
        self._local.reach = None  # what the reader may reach under scopes, built once a request (RecordsPages.reach_of)
        self._local.memos = {}  # what a list of work asks again of each row, asked once a request (``_memo``)
        SIGNED_IN_THROUGH.set(None)  # how a signer signed in is said by this request alone (``confirm_tapas_signer``)
        began, upgrades = time.monotonic(), None
        try:
            ours = path in self.STATIC or path.startswith(("/static/fonts/", "/static/vendor/"))   # served whatever goes on
            if not ours:
                self.hub.sync_modules()  # what the command line changed: a module (loaded, or taken out), a definition in force
                upgrades = self.hub.upgrades_seen()
            own = hooks.own_route(self.hub.pack, path)  # an address a module answers with an access of its own (nova/hooks.py)
            if side and not (own and own.get("side")):  # asked again here: a module may have gone since the listener looked
                return 404, {}, b""
            if own:
                return own["handle"](self, method, raw_path, headers, body)
            if path.startswith("/mcp/"):  # MCP servers, with a member's token (mcp_pages, mcp.py)
                with self.hub.definitions_read_once(request=True):
                    return self.handle_mcp(method, raw_path, headers, body)
            if path == oidc_mcp.METADATA_PATH:  # who signs people in to them: asked before there is a token
                return self.mcp_metadata(method)
            if path.startswith("/api/portal/"):  # the portal's own process, with its portal-scoped token
                from . import portal_api
                with self.hub.definitions_kept():
                    return portal_api.handle(self, method, path, headers, body)
            with self.hub.definitions_read_once(request=True), (self.hub.db.reads_once() if method in ("GET", "HEAD")
                                                    else contextlib.nullcontext()):
                # the same few definition rows are read once a request, not once a record; a page that only reads asks the
                # database once for each run, member, role and record it names, however often it names it
                got = self._dispatch(method, path, query, is_api, req, headers)
            if method == "GET" and not ours and time.monotonic() - began > storemod.WAIT_SECONDS:
                self.hub.db.write_counters()   # refused where everyone was locked out meanwhile: what it read may be of two versions
                self.hub.sync_modules()
                if self.hub.upgrades_seen() != upgrades:
                    raise Shut()
            return got
        except Shut as exc:
            return self.being_upgraded(req, exc, is_api)
        except TooLong as exc:   # not done in the time one transaction is given: said in words, for nobody can mend it by waiting
            msg = str(exc)[:1].upper() + str(exc)[1:] + "."
            if is_api:
                return 422, {"Content-Type": "application/json"}, _json({"error": msg})
            return 422, {"Content-Type": "text/html; charset=utf-8"}, self.problem_page(req, "Too much for one go", msg, "Nothing you did was saved.").encode()
        except Transient:  # the database stayed busy past every retry: nothing of this transaction was saved
            msg = "Nova is busy with other work; try again in a moment."
            h = {"Retry-After": "2"}
            if is_api:
                return 503, {**h, "Content-Type": "application/json"}, _json({"error": msg})
            return 503, {**h, "Content-Type": "text/html; charset=utf-8"}, self.problem_page(
                req, "Nova is busy", msg, "Nothing you did was saved: reload the page to try again.").encode()
        except Exception:  # a bug is a 500 with no detail to the client; the traceback goes to stderr
            import traceback
            traceback.print_exc()
            if is_api:
                return 500, {"Content-Type": "application/json"}, _json({"error": "internal error"})
            return 500, {"Content-Type": "text/html; charset=utf-8"}, self.problem_page(
                req, "Something went wrong", "Something went wrong on our side, and it has been logged.",
                "Go back and try again; if it happens again, tell whoever looks after Nova.").encode()
        finally:
            SIGNED_IN_THROUGH.set(None)

    def being_upgraded(self, req, exc: Shut, is_api: bool) -> tuple[int, dict, bytes]:
        """The answer to everyone while Nova is upgraded, or a great deal is moved, with everyone locked out: a page that opens again by itself, and for a
        program the same words. Nothing of the database is read for it."""
        h, said = {"Retry-After": "5", "Cache-Control": "no-store"}, f"{exc}."
        if req["path"].startswith("/mcp/"):
            try:
                mid = json.loads(req["body"] or b"{}").get("id")
            except (ValueError, AttributeError):
                mid = None
            return 503, {**h, "Content-Type": "application/json"}, _json({"jsonrpc": "2.0", "id": mid, "error": {
                "code": -32000, "message": f"{said} Try again in a while."}})
        if is_api:
            return 503, {**h, "Content-Type": "application/json"}, _json({"error": said})
        reads = req["method"] in ("GET", "HEAD")
        next_step = ("This page opens by itself when that is done." if reads else
                     "What you sent was not saved. Send it again when that is done.")
        back = "" if reads else f'<p><a href="{e(self._back_link(req))}">Back to the page you were on</a></p>'
        return 503, {**h, "Content-Type": "text/html; charset=utf-8"}, (
            f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{e(exc.doing)}</title>'
            f'{"<meta http-equiv=refresh content=5>" if reads else ""}<meta name="viewport" content="width=device-width">'
            f'<link rel="stylesheet" href="/static/app.css"></head><body><main style="max-width:560px;margin:15vh auto;padding:0 20px">'
            f'<h1>{e(exc.doing)}</h1><div class="error" role="alert"><p>{e(said)}</p><p>{e(next_step)}</p></div>{back}'
            f'</main></body></html>').encode()

    STATIC = {"/static/app.css": ("text/css; charset=utf-8", CSS), "/static/app.js": ("text/javascript; charset=utf-8", JS),
              "/static/nova.svg": ("image/svg+xml", ICON_SVG),
              viewport.SCRIPT_PATH: ("text/javascript; charset=utf-8", viewport.page_script()),
              lesson_player.SCRIPT_PATH: ("text/javascript; charset=utf-8", lesson_player.page_script())}

    def _dispatch(self, method, path, query, is_api, req, headers):
        if method == "GET" and path in self.STATIC:
            ctype, text = self.STATIC[path]
            return 200, {"Content-Type": ctype, "Cache-Control": "no-cache"}, text.encode()
        if method == "GET" and path == viewport.FRAME_PATH:  # the sealed frame's document: no data, and a policy of its own
            return 200, *viewport.frame()
        if method == "GET" and path == lesson_player.frame_path():  # the same for a lesson's (nova/learn.py)
            return 200, *lesson_player.frame()
        if method == "GET" and path.startswith("/static/vendor/"):  # the vendored scripts (nova/web/vendor), by digest
            script = vendor_scripts().get(path.rpartition("/")[2])
            if script is not None:
                return 200, {"Content-Type": "text/javascript; charset=utf-8",
                             "Cache-Control": "public, max-age=31536000, immutable"}, script
        if method == "GET" and (face := font_file(path)) is not None:  # the bundled fonts (nova/web/fonts, SIL OFL)
            return 200, {"Content-Type": "font/woff2", "Cache-Control": "public, max-age=604800"}, face
        req["path"] = path = self.path_now(path)
        if not is_api:
            # a part is addressed under its owner (/clients/7f3a/line-items/b147): routed by its own address, and
            # shown by the nested one; its own address, asked for in a browser, goes to the nested one
            flat = self.flat_path(path)
            if flat != path:
                req["shown"], req["path"], path = path, flat, flat
            elif method == "GET":
                m = re.fullmatch(r"/records/([A-Za-z]\w*)/([\w.-]+)()/?", path)  # its page; its files and dialogs serve here too
                if m and m.group(2) not in ("new", "export") and (self.hub.record_type(m.group(1)) or
                                                                   _NoType).part_of:
                    nested = self.record_href(f"{m.group(1)}/{m.group(2)}")
                    if not nested.startswith("/records/"):
                        q = urllib.parse.urlencode(query)
                        return 303, {"Location": nested + m.group(3) + (f"?{q}" if q else "")}, b""
        # the core's own routes, then a module's record routes (nova/hooks.py), each looked up for this request
        routes = [*self.routes, *self.subject_routes(), *((m, _Any, functools.partial(self._record_route, spec["handle"], *got), True)
                                                          for m, spec, got in hooks.record_routes(self.hub.pack, path))]
        for m, rx, fn, auth in routes:
            match = rx.match(path)
            if not match or m != method:
                continue
            kept: list[str] = []
            try:
                if auth:
                    req["me"] = self.authenticate(headers, query)
                    self._local.me = req["me"]
                    self.hub.read_as(req["me"])  # the titles this page names are for them (``Hub.reader_may_name``)
                    req["cookie_session"] = not self._bearer(headers)
                    if req["cookie_session"] and method not in self.SAFE_METHODS and not self.same_origin(headers):
                        raise Denied("this request did not come from this site: it was refused")
                    if (method not in ("GET", "HEAD") and self.hub.is_answer_only(req["me"])
                            and not self.hub.web_route_ok(req["me"], method, path)):
                        # its token reads: an agent that only answers writes nothing over the API; an agent with
                        # internet access may take, answer and give back a step it holds (``Hub.web_route_ok``; the
                        # hub decides each call) (nova/web_access.py)
                        self.hub.track.append(req["me"], "access.denied", path, data={
                            "relation": "web_agent", "what": f"{method} {path}"})
                        raise Denied(web_access.barred_words(req["me"], "write over the API",
                                                             self.hub.answer_only_why(req["me"])))
                got = match.groupdict()
                with self._on_a_page(req), self._there(req, method, is_api), visibility.saver_told() as kept:
                    if "iid" in got:   # an item's address: for whoever it is not, as an id that never was (``Engine.item_for``)
                        self.hub.engine.item_for(req["me"], got["iid"], handing=got.get("verb") == "take-over",
                                                 at=None if is_api or method == "GET" else self.form(req).get("_step"))
                    if got.get("rtype") and got.get("rid"):   # whatever is asked of a record: its page, its files, a post, the API
                        self.hub.require_there(req["me"], f"{got['rtype']}/{got['rid']}")
                    result = fn(req, **got)
                if isinstance(result, Download):  # a file, as it is
                    return 200, result[0], result[1]
                if is_api:
                    return 200, {"Content-Type": "application/json"}, _json(self._api_told(req, path, result, kept))
                if isinstance(result, tuple):  # (headers, body): a download
                    return 200, result[0], result[1]
                return 200, {"Content-Type": "text/html; charset=utf-8"}, result.encode()
            except Redirect as r:
                if kept:   # the page they go to says what was kept that they can't see (``_kept_note``)
                    r.to = f"{(at := r.to.partition('#'))[0]}{'&' if '?' in at[0] else '?'}{urllib.parse.urlencode({'kept': ','.join(kept)})}{at[1]}{at[2]}"
                h = {"Location": r.to}
                if r.cookie:
                    h["Set-Cookie"] = r.cookie
                if method == "POST" and headers.get("x-modal") == "1":
                    # a dialog's own post (``assets.py``, the modal's send): told where to go, not sent there. A fetch
                    # follows a 303 and so draws the whole page for nothing, only for the browser to ask for it again.
                    return 204, {"X-Redirect": r.to, **({"Set-Cookie": r.cookie} if r.cookie else {})}, b""
                return 303, h, b""
            except Rendered as r:
                h = {"Content-Type": "text/html; charset=utf-8"}
                if r.cookie:
                    h["Set-Cookie"] = r.cookie
                return r.code, {**h, **r.headers}, r.page.encode()
            except NotAdmitted as exc:  # signed in by the gateway, and no member here (yet)
                if is_api:
                    return 403, {"Content-Type": "application/json"}, _json({"error": str(exc)})
                return 403, {"Content-Type": "text/html; charset=utf-8"}, self.page_not_admitted(req, exc).encode()
            except Unauthenticated as exc:
                if is_api:
                    return 401, {"Content-Type": "application/json"}, _json({"error": str(exc)})
                if self.signed_in_by:  # no /login to send anyone to: a 401 page
                    page = self.page_unauthenticated(req) if self.tapas else self.page_no_gateway_sign_in(req, exc)
                    return 401, {"Content-Type": "text/html; charset=utf-8"}, page.encode()
                return 303, {"Location": "/login"}, b""
            except HubError as exc:  # a refusal: always a 4xx (never a 500, never a page that says 200)
                code = 403 if isinstance(exc, Denied) else 404 if isinstance(exc, NotFound) else 409 if isinstance(exc, MoveAsks) else 422
                specifications.tell(self.hub, exc, req.get("me"))
                problems = getattr(exc, "problems", None) or []
                if is_api:
                    return code, {"Content-Type": "application/json"}, _json({
                        "error": str(exc), "problems": problems, **({"once": True} if getattr(exc, "once", False) else {}),
                        **({"ask": exc.ask} if isinstance(exc, MoveAsks) else {})})
                with self._on_a_page(req):
                    return code, {"Content-Type": "text/html; charset=utf-8"}, self.error_page(req, exc, problems).encode()
        code = 404 if not any(rx.match(path) for _, rx, _, _ in routes) else 405
        if is_api:
            return code, {"Content-Type": "application/json"}, _json({"error": "no such endpoint"})
        try:  # whoever is signed in sees the page inside their own layout
            req["me"] = self.authenticate(headers, query)
            self._local.me = req["me"]
            self.hub.read_as(req["me"])
            req["cookie_session"] = not self._bearer(headers)
        except Exception:  # noqa: BLE001 - nobody, or a sign-in that does not hold: the plain card
            req["me"] = None
        said = ("There is nothing at this address. The link may be old, or the page may have moved." if code == 404 else
                "This address does not take that kind of request.")
        with self._on_a_page(req):
            return code, {"Content-Type": "text/html; charset=utf-8"}, self.problem_page(
                req, "We could not find that page" if code == 404 else "That did not work", said,
                "Search for what you were after, or go back to your work.", search=code == 404).encode()

    def _on_a_page(self, req):
        """The block in which this request is what its reader does, or looks at, on a page: their own sign-in, never a token, theirs too."""
        return acting.at_a_page(req["me"] if req.get("cookie_session") else None, looking=req["method"] in self.SAFE_METHODS)

    @contextlib.contextmanager
    def _there(self, req, method: str, is_api: bool):
        """While what someone did on a page is carried out: a screen an automation shows because of it opens on the page they are
        sent to (``_opens_now``). A call of the API, or a model acting for someone, is nobody looking at a page."""
        me = req.get("me")
        if is_api or method != "POST" or not me or me.get("kind") != "person" or acting.is_model(me):
            yield
            return
        moving: list = []
        with self.hub.engine.someone_there(me, moving) as opens:
            try:
                yield
            finally:
                if opens:   # one act opens one: the others wait in Your work
                    self._opens[me["id"]] = (opens[0], time.monotonic())
                if moving:
                    self._moving[me["id"]] = (*moving[0], time.monotonic())

    OPENS_FOR = 60   # seconds a screen shown because of what someone did waits for the page they are sent to

    def _opens_now(self, me: dict) -> str:
        """The screen an automation has just shown because of what ``me`` did, as a line at the top of the page that opens it: the
        page's script opens it at once (``data-open-now``). "" when there is none, once it was opened, and after a minute."""
        iid, at = self._opens.get(me["id"]) or (None, 0)
        if iid is None:
            return ""
        item = self.hub.db.items.get(iid) if time.monotonic() - at <= self.OPENS_FOR else None
        if not item or item["status"] not in ("open", "claimed") or item.get("assignee") != me["id"]:
            self._opens.pop(me["id"], None)
            return ""
        return (f'<p class="flash open-now" role="status"><a href="/items/{e(iid)}/answer" data-modal data-open-now>{e(item["title"])}</a>'
                f' <span class="muted">It is in Your work until you have.</span></p>')

    def _moving_now(self, me: dict) -> str:
        """What came of the task ``me`` has just finished whose record moves once the way's automations have run
        (``Step.held``), as a line at the top of the page they are sent to: where the record is now, or which automation it
        moves after. "" when there is none, once said, after a minute, and where the task is open again or an automation
        failed (the record's page says why)."""
        run_id, sid, at = self._moving.pop(me["id"], (None, None, 0))
        if run_id is None or time.monotonic() - at > self.OPENS_FOR:
            return ""
        said = self.hub.after_move(me, run_id, sid)
        if said is None:
            return ""
        return f'<div class="flash info" role="status"><p>{e(" ".join(x for x in (f"{said[0]}: done.", said[1]) if x))}</p></div>'

    SAFE_METHODS = ("GET", "HEAD", "OPTIONS")

    @staticmethod
    def not_framed(status: int, headers: dict, payload: bytes) -> tuple[int, dict, bytes]:
        """A page behind a cluster's gateway, told to be framed by Nova's own pages only. Nova's session cookie is never
        sent to a page in another site's frame (``SameSite=Strict``); the gateway's cookies may be."""
        sent = {k.lower(): v for k, v in headers.items()}
        if str(sent.get("content-type", "")).startswith("text/html") and "content-security-policy" not in sent:
            headers = {**headers, "X-Frame-Options": "SAMEORIGIN"}
        return status, headers, payload

    def _bearer(self, headers: dict) -> bool:
        """Whether the request carries a bearer token of its caller's own (an agent, an API client): not a session cookie,
        which a browser sends by itself on a request another site makes, and not the token a cluster's gateway puts on
        every request of a browser it signed in, that one included (``gateway.py``)."""
        auth = str(headers.get("authorization", ""))
        return auth.lower().startswith("bearer ") and not (self.gateway and gateway.token(auth))

    @staticmethod
    def same_origin(headers: dict) -> bool:
        """Whether a state-changing request made on a session cookie came from this server's own pages: the browser
        says so (``Sec-Fetch-Site: same-origin``), else its ``Origin`` (its ``Referer`` when it sends no Origin) is
        this server's own address: the ``Host`` it was reached by, in the scheme this server speaks (http; behind a
        proxy on this machine or a private network, the first of its ``X-Forwarded-Host`` and the scheme of its
        ``X-Forwarded-Proto``, either when it sends none: only such a peer is believed about them, ``PROXIED_HEADER``).
        One with none of them is not a browser's, and is refused: a cookie alone never makes a change (the same-site
        cookie is no defence against another port on this host, or a sibling subdomain). Requests with a bearer token
        are not asked this."""
        if str(headers.get("sec-fetch-site", "")).lower() == "same-origin":
            return True
        proxied = bool(headers.get(PROXIED_HEADER))
        first = lambda name: str(headers.get(name, "")).split(",")[0].strip().lower()  # noqa: E731
        mine = {first("host")} | ({first("x-forwarded-host")} if proxied else set())
        schemes = {"http"}
        if proxied:
            schemes = {first("x-forwarded-proto")} if first("x-forwarded-proto") else {"http", "https"}
        said = str(headers.get("origin") or headers.get("referer") or "").strip()
        if not said or said == "null":
            return False
        url = urllib.parse.urlsplit(said)
        return bool(url.netloc) and url.netloc.lower() in mine - {""} and url.scheme.lower() in schemes

    def authenticate(self, headers: dict, query: dict) -> dict:
        if self._bearer(headers):
            tok = headers["authorization"][7:].strip()
            m = self.hub.authenticate(tok)
            if not m and self.oidc and not tok.startswith("nova_"):
                m = self.oidc.authenticate(self.hub, tok)
            if not m:
                raise Unauthenticated("the token is not valid, or its member is not active")
            return m
        if self.tapas:  # Tapas's headers name the person; Nova's own cookies mean nothing here
            return self.tapas_authenticate(headers)
        if self.gateway:  # the gateway's token does, and nothing else: no cookie, no other header
            return self.gateway_authenticate(headers)
        jar = cookies.SimpleCookie(headers.get("cookie", ""))
        if "nova_session" in jar:  # a person signed in with their passphrase
            m = self.hub.session_member(jar["nova_session"].value)
            if m:
                return m
        if self.dev and "nova_as" in jar:
            try:
                m = self.hub.member(jar["nova_as"].value)
            except NotFound:
                m = None
            if m and m["status"] == "active":
                return m
        raise Unauthenticated("sign in first")

    # ------------------------------------------------------------------------------------------ helpers
    @staticmethod
    def body_json(req) -> dict:
        media = str((req.get("headers") or {}).get("content-type", "")).split(";")[0].strip().lower()
        if req.get("cookie_session") and req["body"] and not (media == "application/json" or media.endswith("+json")):
            raise Invalid("the request body is sent as application/json")  # a page's own call; a form is not JSON
        try:
            data = json.loads(req["body"] or b"{}")
        except ValueError:
            raise Invalid("the request body is not JSON") from None
        if not isinstance(data, dict):
            raise Invalid("the request body is a JSON object")
        return data

    @staticmethod
    def form(req) -> dict:
        """Form fields; a repeated field becomes a list."""
        out: dict = {}
        for k, v in urllib.parse.parse_qsl((req["body"] or b"").decode(), keep_blank_values=True):
            out[k] = v if k not in out else (out[k] if isinstance(out[k], list) else [out[k]]) + [v]
        return out

    def _item_for(self, me, iid):
        """An item and its run, for a member who may see it: a notice only by whom (or whose role) it is for; a step
        only by who may see that step on its run's page; neither past a person's directive. Others are told what an id that
        never was is answered (``Engine.item_for``, which its address has asked already). An agent is given it as its step's view
        is (``Engine.item_given``): without another step's answer, draft or Note."""
        item = self.hub.engine.item(iid)
        run = self.hub.engine.run(item["run_id"])
        if not (self.may_see_item(me, item, run) or holds.waits_for(self.hub, me, item, run)):
            self.hub.track.append(me, "access.denied", f"item:{iid}", data={"relation": "reader", "what": "an item"})
            raise NotFound(self.hub.engine.NO_ITEM)
        return self.hub.engine.item_given(me, item), run

    def _run_for(self, me, rid):
        """A run, for a member who may see it (``visibility.may_see_run``). Others are told only that there is no such
        work (a notice's title can name a person and why)."""
        from ..visibility import may_see_run
        run = self.hub.engine.run(rid)
        if run.get("record"):
            self.hub.require_reach(me, run["record"])  # a run about a record out of reach is refused as the record is
        if not may_see_run(self.hub, me, run):
            self.hub.track.append(me, "access.denied", f"run:{rid}", data={"relation": "reader", "what": "a piece of work"})
            raise NotFound("this work is not yours to open")
        return run

    def page_item_or_its_record(self, req, iid):
        """An item's own address: open work on a record goes to the record's page, where it is done; anything else
        has the item's page."""
        home = self._item_home(req["me"], *self._item_for(req["me"], iid))
        if home:
            raise Redirect(home)
        return self.page_item(req, iid)

    def _item_home(self, me, item: dict, run: dict, tail: str = "") -> str | None:
        """Where work on a record is done and told: the record's own page, on its Work tab, at that work, expanded
        (``#work-<the work's item>``). ``tail`` ("take-over") goes to the form of that name instead
        (``page_hand_on``), which comes back to the record. None when the item keeps a page of its own: a notice or an approval, work about no
        record or about a record the member may not open, work that is over, work about a file a directive keeps from
        them (the item's page says so), and work about a subject or a member itself, whose pages list their work and
        do not carry it."""
        from ..visibility import Viewer
        ref = run.get("record")
        if (item["kind"] not in ("task", "gate", "wait") or item["status"] not in ("open", "claimed", "waiting")
                or not ref or "/" not in str(ref)):
            return None  # (work that is over keeps its own page: its result, its steps so far)
        rtype = ref.split("/", 1)[0]
        if self.is_subject_type(rtype) or rtype in self.hub.member_types() or not self._may_read(me, rtype):
            return None
        held = self._memo("withheld")
        key = (me["id"], run.get("id") or run.get("_id"))
        if not key[1]:
            if Viewer(self.hub, me).run_withheld(run):
                return None
        else:
            if key not in held:
                held[key] = bool(Viewer(self.hub, me).run_withheld(run))
            if held[key]:
                return None
        if tail:
            return f"/items/{item['id']}/{tail}?_back={urllib.parse.quote(self.record_href(ref), safe='')}"
        return f"{self.record_href(ref)}?tab=work#work-{run.get('item') or item['id']}"

    def _memo(self, kind: str) -> dict:
        """A dict kept for this request alone (per thread), for what many rows of a page ask of the same run."""
        memos = getattr(self._local, "memos", None)
        if memos is None:
            memos = self._local.memos = {}
        return memos.setdefault(kind, {})

    def item_href(self, item, run: dict | None = None, *, tail: str = "") -> str:
        """The address of a piece of work for the member reading now: its record's Work tab, at that work
        (``_item_home``), else its own page (``/items/<id>``). ``item``: the item, or its id."""
        row = item if isinstance(item, dict) else self.hub.db.items.get(item)
        if not row:
            return f"/items/{item}"
        iid = row.get("id") or row.get("_id")
        me = self.reader()
        if not run:
            runs = self._memo("runs")  # (a page of work asks of the same run for each of its rows)
            rid = row.get("run_id") or ""
            run = runs[rid] if rid in runs else runs.setdefault(rid, self.hub.db.runs.get(rid))
        home = self._item_home(me, {**row, "id": iid}, {**run, "id": run.get("id") or run.get("_id")}, tail) \
            if me and run else None
        return home or f"/items/{iid}" + (f"/{tail}" if tail else "")

    def _key_href(self, found: dict) -> str:
        return self.record_href(found["ref"]) if "ref" in found else f"/items/{found['item']}"

    def page_key(self, req, key):
        """A key's own address (/ENG-12): the record or the work it names, for whoever may see it. What follows the
        address (/ENG-12?tab=history, ?edit=1) goes with it to the page."""
        found = self.hub.find_key(req["me"], key)
        if not found:
            raise NotFound(f"nothing you may open has the key {key.upper()}")
        more = urllib.parse.urlencode(req.get("query") or {})
        raise Redirect(self._key_href(found) + (f"?{more}" if more else ""))

    def api_key(self, req, key):
        """``GET /api/keys/ENG-12``: what the key names (``ref`` or ``item``), and its page."""
        found = self.hub.find_key(req["me"], key)
        if not found:
            raise NotFound(f"nothing you may open has the key {key.upper()}")
        return {**found, "href": self._key_href(found)}

    def may_see_item(self, me, item: dict, run: dict, reach=None) -> bool:
        from ..visibility import may_see_item
        return may_see_item(self.hub, me, item, run, reach)

    # ================================================================================================ API
    # what the track tells of a record, ``Viewer.event`` says; a text open for editing is the one that all its editors hold (``nova/live.py``)
    TOLD_APART = ("/api/events", "/api/live/")

    def _api_told(self, req, path: str, result, kept: list[str]):
        """What the API answers, whatever the route: without what names a record that the caller may not open (``visibility.told``), and, where they
        saved something that kept what they can't see, with that said (``meta.kept_unseen``)."""
        if (me := req.get("me")) and not path.startswith(self.TOLD_APART):
            result = visibility.told(self.hub, me, result)
        if (said := visibility.kept_said(self.hub, kept)) and isinstance(result, dict):
            result = {**result, "meta": {**(result.get("meta") or {}), "kept_unseen": said}}
        return result

    def api_selfcheck(self, req):
        """What the self-check, a separate process on this machine, cannot see for itself: the prefix the gateway has sent,
        what is not running (modules and connectors whose files differ from what was
        reviewed). It exists only as a Tapas app, and answers only a request that carries this start's token (made by
        ``nova serve``, in a 0600 file in the state folder that only Nova's own processes read) from this machine. Any
        other request, a connection through the gateway or from a sidecar included, finds no such endpoint."""
        sent = str(req["headers"].get(tapas.SELFCHECK_HEADER, ""))
        if (not self.selfcheck_token or not hmac.compare_digest(sent.encode(), self.selfcheck_token.encode())
                or not prefixmod.is_loopback(req["headers"].get(prefixmod.PEER_HEADER, ""))):
            raise NotFound("no such endpoint")
        hub = self.hub
        hub.sync_modules()
        return {"tapas": self.tapas, "prefix": prefixmod.prefix_status() if self.tapas else None,
                # what runs, by what was loaded: ``nova selfcheck`` runs a module's SELFCHECKS only from the same files
                "modules": {m.id: {"digest": m.digest, "sha256": m.module_sha256, "folder": str(m.dir)}
                            for m in getattr(hub.pack, "modules", None) or [] if m.id not in hub.module_problems},
                "modules_not_running": dict(hub.module_problems),
                "modules_waiting": hub.modules_waiting(),
                "connectors_not_running": dict(hub.connector_problems),
                "organization_not_running": hub.pack_problem or ""}

    def api_me(self, req):
        me = req["me"]
        return {**me, "organization": self.hub.organization.get("name"), "pack": self.hub.pack.id if self.hub.pack else None,
                "hosted_models": self.hub.hosted_models(me["id"]),
                **({"web_agent": True} if self.hub.is_web_agent(me) else {})}

    def api_me_alive(self, req):
        """The heartbeat of an agent's own worker away from this server (``nova agents run --url``): for the member whose token
        it is, and for no other, whatever the body names."""
        me = req["me"]
        if me["kind"] != "agent":
            raise Denied("only an agent has a worker to speak for")
        self.hub.note_worker(me["id"], APART, self.body_json(req).get("interval"))
        return {"ok": True}

    def api_inbox(self, req):
        return {"items": self.hub.engine.inbox(req["me"], include_ineligible=req["query"].get("all") == "1")}

    def api_queue(self, req):
        """The open work that is the caller's to open or to take: what no address would open for them is not listed."""
        return {"items": self.hub.engine.queue(req["me"], theirs=True)}

    def api_context(self, req, iid):
        """What the item shows, and ``seen``: the hash a decision on it signs (send it back with the decision)."""
        ctx = self.hub.engine.context(req["me"], iid)
        return {**ctx, "seen": self.hub.engine.shown_digest(req["me"], iid)}

    def api_item_verb(self, req, iid, verb):
        return self.hub.engine.item_given(req["me"], self._item_verb(req, iid, verb))   # the item as whoever did it may see it

    def _item_verb(self, req, iid, verb):
        me, eng, b = req["me"], self.hub.engine, self.body_json(req)
        if verb == "claim":
            return eng.claim(me, iid)
        if verb == "complete":  # an agent that reads outside words names no one for what follows: the workflow does
            return eng.complete(me, iid, b.get("output") or {},
                                assign=None if self.hub.is_web_agent(me) else b.get("assign") or None, version=b.get("record_version") or None)
        if verb == "decide":
            if eng.decision_signs(iid, b.get("outcome", "")):  # a decline is not signed: no credential asked for it
                self._confirm_signer(req, b)
            return eng.decide(me, iid, b.get("outcome", ""), b.get("comment", ""), seen=b.get("seen") or "-",
                              assign=b.get("assign") or None, record=b.get("record"), version=b.get("record_version") or None)
        if verb == "release":
            return eng.release(me, iid, b.get("note", ""), escalate=bool(b.get("escalate")), failed=b.get("failed") is True,
                               draft=b.get("draft") if isinstance(b.get("draft"), dict) else None)
        if verb == "ask-again":
            return eng.ask_agent_again(me, iid, b.get("note", ""))
        if verb == "take-over":
            return eng.take_over(me, iid, b.get("note", ""), to=b.get("to") or None)
        return eng.acknowledge(me, iid)

    def api_item_thinking(self, req, iid):
        """The agent's model's thinking on the item it holds, so far (Engine.think)."""
        b = self.body_json(req)
        return self.hub.engine.think(req["me"], iid, b.get("attempt"), b.get("text"), b.get("end"), b.get("model"))

    def api_item_internet(self, req, iid):
        """One call of the step's internet tools, made by the hub for the agent holding it (Engine.internet)."""
        b = self.body_json(req)
        return self.hub.engine.internet(req["me"], iid, str(b.get("name") or ""), b.get("args"))

    def api_item_sources(self, req, iid):
        """One call of the step's sources tools, made by the hub for the agent holding it (Engine.sources)."""
        b = self.body_json(req)
        return self.hub.engine.sources(req["me"], iid, str(b.get("name") or ""), b.get("args"))

    def api_item_scratch(self, req, iid):
        """One call of the step's scratchpad tools, made by the hub for the agent holding it (Engine.scratch)."""
        b = self.body_json(req)
        return self.hub.engine.scratch(req["me"], iid, str(b.get("name") or ""), b.get("args"))

    def api_item_parts(self, req, iid):
        """What the runner says of an agent working a step through its list in parts (Engine.parts)."""
        return self.hub.engine.parts(req["me"], iid, self.body_json(req))

    def api_item_scratchpad(self, req, iid):
        """What the item's scratchpad holds, read only, framed as content for whoever may see the item (Engine.scratchpad)."""
        return self.hub.engine.scratchpad(req["me"], iid, framed=True)

    def api_item_model(self, req, iid):
        """What the agent's model off the premises was sent for the item it holds (Engine.model_used)."""
        return {"seq": self.hub.engine.model_used(req["me"], iid, self.body_json(req))}

    def api_runs(self, req):
        q = req["query"]
        runs, viewer = self.hub.engine.runs(record=q.get("record"), status=q.get("status"), member=req["me"]), Viewer(self.hub, req["me"])
        return {"runs": [self._run_view(req["me"], r, viewer) for r in self.hub.engine.runs_ahead(runs)]}

    def _run_view(self, me, run, viewer=None):
        """A run as the member may see it: step outputs only for steps whose data the member may read, and its record only where it may be
        told them (``Hub.ref_told``). ``viewer``: theirs, for a list of runs."""
        viewer, reach = viewer or Viewer(self.hub, me), self.reach_of(me)
        wf = viewer.workflow_of_run(run["id"])
        steps = viewer.run_steps(wf, run)  # a step they may not see: not even which ran
        return {**{k: run[k] for k in ("id", "workflow_id", "version", "status", "started_by", "created_at", "updated_at")},
                "record": self.hub.ref_told(me, run["record"], reach), "steps": steps, "title": self.hub.run_title(me, run, reach),
                "href": self.run_href(run)}  # where it is worked on: its record's page, else its own

    def _note_run_view(self, me, run) -> None:
        """A run's page shows its record's name, the run's input and its steps' results: what a member sees there
        goes in the access report (PHIA) like opening the record itself."""
        if run.get("record"):
            self.hub.note_view(me, run["record"], how=f"run {run['id']}")

    def api_run(self, req, rid):
        run = self._run_for(req["me"], rid)
        if run.get("record"):
            self.hub.require_reach(req["me"], run["record"])  # refused as opening the record is (no view is noted)
        self._note_run_view(req["me"], run)
        viewer = Viewer(self.hub, req["me"])
        return {**self._run_view(req["me"], run), "events": viewer.events(viewer.found(self.hub.track.list(run_id=rid, limit=500)))}

    def api_start(self, req):
        b = self.body_json(req)
        run = self.hub.engine.start(req["me"], b.get("workflow", ""), record=b.get("record"), inputs=b.get("input"),
                                    allow_duplicate=b.get("allow_duplicate") is True)
        return self._run_view(req["me"], run)

    def api_cancel(self, req, rid):
        self.hub.engine.cancel(req["me"], rid, self.body_json(req).get("reason", ""))
        return {"ok": True}

    def api_emit(self, req):
        b = self.body_json(req)
        runs = self.hub.engine.emit(req["me"], b.get("type", ""), record=b.get("record"), data=b.get("data") or {})
        return {"started": [r["id"] for r in runs], "handled": bool(runs)}  # not handled: the escalation role is told

    def api_track(self, req):
        q = req["query"]
        viewer = Viewer(self.hub, req["me"])
        return {"events": viewer.events(viewer.latest(max(1, min(int(q.get("limit", 200)), 2000)), run_id=q.get("run"), actor=q.get("actor")))}

    def api_chain(self, req, seq):
        return {"chain": Viewer(self.hub, req["me"]).events(self._chain_of(req["me"], seq))}

    def _chain_of(self, me, seq) -> list[dict]:
        """An event and its causes, first cause first, as they are kept (``Viewer.chain``): for whoever may read the track (a policy owner), and for
        anybody else only one that something they may open shows them, with the causes that such a thing shows them. There is no such event
        (NotFound) otherwise."""
        chain = Viewer(self.hub, me).chain(int(seq))
        if not chain:
            raise NotFound(f"there is no event {seq}")
        return chain

    def api_verify(self, req):
        """The track's verify, for a policy owner only: it reads every event. It checks the events since the last
        verify and adds them to that kept result; ``?full=1`` checks the whole track again."""
        if not self.hub.is_policy_owner(req["me"]):
            raise Denied("the track is verified by a policy owner")
        return self.hub.verify(full=(req.get("query") or {}).get("full") in ("1", "true", "yes"))

    def api_record(self, req, rtype, rid):
        """A record as the hub keeps it; ``?format=`` json, odt or print exports it (a read with how=export)."""
        fmt = (req["query"].get("format") or "").lower()
        if fmt:
            x = exportmod.record(self.hub, req["me"], f"{rtype}/{rid}", fmt)
            return Download((x.headers(), x.body))
        from .. import keep  # an agent that reads the record over the API is given an agent's kept words framed
        return keep.framed_for(self.hub, req["me"], self.hub.read_record(req["me"], f"{rtype}/{rid}"))

    def api_everything(self, req, rtype, rid):
        """A subject's whole file: JSON of what the caller may read; that some records were left out is said by the
        X-Left-Out header (1, else 0). ``?format=`` json (the default), odt or print."""
        x = exportmod.subject_file(self.hub, req["me"], f"{rtype}/{rid}", (req["query"].get("format") or "json").lower())
        return Download((x.headers(), x.body))

    def api_export_list(self, req, rtype):
        """A type's records: ``?format=`` csv (the default) or ods; ``_text``
        searches; ``all=1`` is every record, a bulk export a policy owner may make."""
        q = req["query"]
        fmt = (q.get("format") or q.get("_outputFormat") or "csv").lower()
        fmt = {"text/csv": "csv"}.get(fmt, fmt)
        x = exportmod.records_list(self.hub, req["me"], rtype, fmt, text=q.get("_text") or None, limit=SHOWN,
                                   every=q.get("all") in ("1", "true", "yes"))
        return Download((x.headers(), x.body))

    def api_update_record(self, req, rtype, rid):
        """Change a record. The ``If-Match`` header (or ``_version`` in the body) names the version the caller read;
        it is required, so one client never overwrites another's change unseen. ``_comment``: why, kept with the version. One that
        keeps the record in another space is asked first: a 409 with the question (``ask``), whose ``mark`` agrees to it as ``_agreed``;
        where it says states to choose (``ask.states``), ``_states`` gives the state for each key."""
        b = self.body_json(req)
        ver = (req.get("headers") or {}).get("if-match") or b.pop("_version", None)
        if not ver:
            raise Invalid("say which version you changed: the If-Match header, or _version in the body")
        comment, agreed, listed = b.pop("_comment", None), b.pop("_agreed", None), b.pop("_keep_listed", None)
        states = b.pop("_states", None)
        if states is not None and not (isinstance(states, dict) and all(isinstance(v, str) for v in states.values())):
            raise Invalid("_states names the state for each key of the question")
        return self.hub.update_record(req["me"], f"{rtype}/{rid}", b, expected_version=str(ver).strip('"W/'),
                                      comment=str(comment) if comment else None, agreed=str(agreed) if agreed else None,
                                      keep_listed=listed is True, states=states)

    def api_delete_record(self, req, rtype, rid):
        """Delete a record (``Hub.delete_record``: put aside, never erased): ``{"reason": why}``, and the version the caller read
        (``If-Match``, or ``_version`` in the body), as for a change. The record as it is now, marked, is the answer."""
        b = self.body_json(req)
        ver = (req.get("headers") or {}).get("if-match") or b.get("_version")
        if not ver:
            raise Invalid("say which version you delete: the If-Match header, or _version in the body")
        return self.hub.delete_record(req["me"], f"{rtype}/{rid}", str(b.get("reason") or ""),
                                      expected_version=str(ver).strip('"W/'))

    def api_restore_record(self, req, rtype, rid):
        """Restore a deleted record (``Hub.restore_record``), for an organization owner or a policy owner: ``{"reason": why}``, which
        may be left out."""
        return self.hub.restore_record(req["me"], f"{rtype}/{rid}", str(self.body_json(req).get("reason") or ""))

    def api_hand_links(self, req, rtype, rid):
        """The links a record's type allows by hand (``[[link]]``), and what each links to now."""
        rt = self.hub.record_type(rtype)
        if not rt:
            raise Invalid(f"there is no record type {rtype}")
        self.hub.read_record(req["me"], f"{rtype}/{rid}")
        have = self.hub.hand_links(req["me"], f"{rtype}/{rid}")
        return [{**{k: x[k] for k in ("rel", "label", "to", "many")}, "linked": have.get(x["rel"], [])}
                for x in rt.links]

    def api_link(self, req, rtype, rid, verb):
        """Link a record to another by a link its type allows (``{"rel": ..., "to": "Type/id"}``), or unlink it."""
        b = self.body_json(req)
        fn = self.hub.link if verb == "link" else self.hub.unlink
        return fn(req["me"], f"{rtype}/{rid}", str(b.get("rel") or ""), str(b.get("to") or ""))

    def api_create_record(self, req, rtype):
        return self.hub.create_record(req["me"], rtype, self.body_json(req))

    def api_file(self, req, rtype, rid):
        ref = f"{rtype}/{rid}"
        return {"record": self.hub.read_record(req["me"], ref), **self.hub.file_of(req["me"], ref)}

    def api_workflows(self, req):
        return {"workflows": [{"id": w["workflow"].id, "title": w["workflow"].title, "version": w["row"]["version"],
                               "summary": w["workflow"].summary, "starters": self.hub.start_groups(w["workflow"].id),
                               "event": w["workflow"].event, "proposed": w["proposed"]} for w in self.hub.workflows()]}

    def api_propose(self, req):
        b = self.body_json(req)
        return self.hub.propose_workflow(req["me"], b.get("source", ""), b.get("note", ""))

    def api_approve(self, req, wid, ver):
        b = self.body_json(req)
        return self.hub.approve_workflow(req["me"], wid, int(ver), b.get("meaning", ""), self._alone_reason(req, b), b.get("comment", ""))

    def api_blocks(self, req):
        return {"blocks": [{"id": b["block"].id, "title": b["block"].title, "runtime": b["block"].runtime,
                            "version": b["row"]["version"], "proposed": b["proposed"],
                            "inputs": b["block"].inputs, "outputs": b["block"].outputs} for b in self.hub.blocks()]}

    def api_propose_block(self, req):
        b = self.body_json(req)
        return self.hub.propose_block(req["me"], b.get("source", ""), b.get("note", ""))

    def api_approve_block(self, req, bid, ver):
        b = self.body_json(req)
        return self.hub.approve_block(req["me"], bid, int(ver), b.get("meaning", ""), self._alone_reason(req, b), b.get("comment", ""))

    def api_members(self, req):
        warn = self.hub.member_admin_warning()
        return {"members": [{k: m[k] for k in ("id", "kind", "name", "title", "sponsor", "status", "roles", "profile")}
                            for m in self.hub.members()], "warnings": [warn] if warn else []}

    def api_member_status(self, req, mid):
        """Switch a member on or off. Switching off a person who sponsors agents or services names what becomes of
        each: ``hand_over`` {agent: new sponsor} and ``stop`` [agent, ...] (or "all"); GET .../dependents lists them.
        ``work`` {item: person or "queue"} says who takes each piece of their work (what it does not name goes back to
        the queue); GET .../dependents lists it."""
        b = self.body_json(req)
        return self.hub.set_status(req["me"], mid, b.get("status", ""), b.get("reason", ""),
                                   hand_over=b.get("hand_over"), stop=b.get("stop"), work=b.get("work"))

    def api_member_dependents(self, req, mid):
        return {"dependents": self.hub.dependents(mid), "switch_off_request": self.hub.off_request(mid),
                "work": [{"id": w["id"], "title": w["title"], "about": w["about"], "role": w["role"],
                          "may_name": w["may_name"], "people": [m["id"] for m in w["people"]] if w["may_name"] else []}
                         for w in self.hub.switch_off_work(mid, req["me"])]}

    def api_member_profiles(self, req, mid):
        return {"versions": [{k: v for k, v in r.items() if k != "_id"} for r in self.hub.agent_profile_versions(mid)]}

    def api_frames(self, req):
        """The Frames every agent is given and each agent's own, and what the last look at the registry found."""
        hub = self.hub
        if not hub.may_read_frames(req["me"]):
            raise Denied("Frames are read by whoever may propose or approve one")
        return {"everyone": hub.frames_for_all(), "registry": hub.frames_seen(),
                "agents": {m["id"]: m["profile"]["frames"] for m in hub.members("agent") if (m["profile"] or {}).get("frames")}}

    def api_frame(self, req, sha):
        """The text of a Frame Nova keeps, by its digest: what an approver reads, and names in ``frames_read``."""
        return self.hub.frame_text(req["me"], sha)

    def api_member_token(self, req, mid):
        return {"token": self.hub.issue_token(req["me"], mid, self.body_json(req).get("label", ""))}

    def api_member_add(self, req):
        return self.hub.add_member(req["me"], self.body_json(req))

    def api_member_change(self, req, mid, verb):
        b, me, hub = self.body_json(req), req["me"], self.hub
        if verb == "roles":
            return hub.set_roles(me, mid, list(b.get("roles", [])))
        if verb == "approve-roles":
            return hub.approve_roles(me, mid, self._alone_reason(req, b))
        if verb == "withdraw-roles":
            hub.withdraw_roles(me, mid)
            return {"withdrawn": True}
        if verb == "sponsor":
            return hub.set_sponsor(me, mid, str(b.get("sponsor", "")))
        if verb == "profile":  # proposed: in force once a second policy owner approves it
            return hub.propose_agent_profile(me, mid, {k: v for k, v in b.items() if k != "note"},
                                             str(b.get("note", "")))
        if verb == "approve-profile":
            return hub.approve_agent_profile(me, mid, int(b.get("version", 0)), str(b.get("meaning", "")),
                                             self._alone_reason(req, b), b.get("frames_read") or ())
        if verb == "withdraw-profile":
            hub.withdraw_agent_profile(me, mid, int(b.get("version", 0)), str(b.get("reason", "")))
            return {"withdrawn": True}
        if verb == "switch-off-request":
            return hub.request_switch_off(me, mid, str(b.get("reason", "")), hand_over=b.get("hand_over"),
                                          stop=b.get("stop"), work=b.get("work"))
        if verb == "approve-switch-off":
            return hub.approve_switch_off(me, mid, self._alone_reason(req, b))
        if verb == "withdraw-switch-off":
            hub.withdraw_switch_off(me, mid)
            return {"withdrawn": True}
        hub.revoke_token(me, mid, str(b.get("credential", "")))
        return {"revoked": True}

    # ================================================================================================ pages
    def _kept_note(self, req) -> str:
        """What somebody is told on the page a save leads to: that something they can't see was kept (``visibility.kept_said``)."""
        fields = [x for x in (req.get("query") or {}).get("kept", "").split(",") if x and req.get("me") and self._may_read(req["me"], x.partition(".")[0])]
        said = visibility.kept_said(self.hub, fields)
        return f'<div class="flash info" role="status">{"".join(f"<p>{e(x)}</p>" for x in said)}</div>' if said else ""

    def layout(self, req, title: str, body: str, *, crumbs=(), actions: str = "", subnav: str = "",
               heading: bool = True, above: str = "", status: str = "", bleed: bool = False,
               wide: bool = False, room: bool | str = False, scripts: tuple = (), frame: str = "") -> str:
        """A page. ``frame``: a record's page has a top of its own (``record_frame``), in place of the crumbs, ``above`` and the
        heading, and its styles (``main.record``). ``status``: what sits beside its title (a record's state, who holds it, when it is due).
        ``bleed``: the page fills the window under the top bar, with no heading row and no padding. A page for
        no one signed in is a card on a quiet page (``AUTH_CSS``): Nova's mark, the organization, the heading, the
        body; ``wide``: a wider card. ``room``: the page draws in the room it has (the second column starts folded on more windows); "closed": on every one, for an editor on the canvas.
        ``scripts``: vendored scripts (``assets.VENDOR_SCRIPTS``) this page loads after Nova's own: a page that doesn't ask loads none."""
        if req.get("bare"):   # the page's own words alone, for a chat (``nova/web/page_text.py``)
            return f"<h1>{keep_dates(title)}</h1>{status}{above}{frame}{body}"
        me = req.get("me")
        p = self.hub.organization
        name = p.get("name", "Nova")
        prefs = self.hub.preferences(me["id"]) if me else {}
        theme = f' data-theme="{e(prefs["theme"])}"' if prefs.get("theme") in ("light", "dark") else ""
        mode = f' data-editor="{e(prefs["editor"])}"' if prefs.get("editor") else ""
        # what is in Setup is beside the work, and has the others of its kind in the second column
        listed, noun = self.setup_column(req, me) if me and not subnav else ("", "")
        place = ' data-cols="settings"' if listed else ""   # these columns keep widths of their own
        head = (f'<!doctype html><html lang="en"{theme}{mode}{place}{f' data-room="{room}"' if isinstance(room, str) else " data-room" if room else ""}><head><meta charset="utf-8">'
                f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{e(title)} · {e(name)}</title>'
                f'<link rel="icon" type="image/svg+xml" href="/static/nova.svg">'
                f'<link rel="stylesheet" href="/static/app.css"><script src="/static/app.js" defer></script>'
                + "".join(f'<script src="{e(vendor_url(s))}" defer></script>' for s in scripts) + '</head><body>')
        crumb = ""
        if crumbs and (self.of_setup(me, req.get("path") or "/") or crumbs[0][0] == "/define/views" and self.of_setup(me, f"/records/{self.hub.view_type()}")):
            crumbs = self.setup_crumbs(crumbs)
        # "Learn this" goes at the end of the line of the crumbs, where it takes no room from what is pressed. A dialog takes the
        # form alone (``[data-modal-body]``, which the form's page ends with), so there it is under the form.
        learn = self.learn_this(req) if me else ""
        if learn and req["headers"].get("x-modal") and body.startswith("<div data-modal-body>"):
            body, learn = f'{body.removesuffix("</div>")}<div class="learn-under">{learn}</div></div>', ""
        if crumbs or learn:
            crumb = ("<div class=\"crumbs\">" + '<span class="sep">/</span>'.join(
                f'<a href="{e(h)}">{e(t)}</a>' if h else e(t) for h, t in crumbs) + f"{learn}</div>")
        body = self._kept_note(req) + self.asks_box(req) + body
        page = body if bleed else frame + body if frame else (f'{crumb}{above}<div class="pagehead"><h1{"" if heading else " class=visually-hidden"}>{keep_dates(title)}</h1>'
                f'{status}{f"<div class=actions>{actions}</div>" if actions else ""}</div>{body}')
        mark = self._mark()
        if not me:
            return (head.replace("<body>", '<body class="auth">') +
                    f'<main class="auth-main"><div class="auth-card{" wide" if wide else ""}">'
                    f'<header class="auth-brand"><img class="auth-mark" src="/static/nova.svg" alt="" width="40" height="40">'
                    f'<span class="auth-org">{e(name)}</span></header>'
                    f'<h1>{keep_dates(title)}</h1>{body}</div></main></body></html>')
        side = self._sidebar(req, me)
        top = (f'<a class="skip" href="#main">Skip to content</a><header class="top">'
               f'<button type="button" class="menu-toggle" aria-label="Menu" aria-expanded="false" aria-controls="side">'
               f'<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" '
               f'stroke-width="2"><path d="M4 6h16M4 12h16M4 18h16"/></svg></button>'
               + self._organization_menu(me, mark) +
               f'<form class="search" action="/search" method="get" role="search"><input name="q" type="search" '
               f'placeholder="Search people, records and work" aria-label="Search people, records and work, or open a key" '
               f'autocomplete="off">'
               f'<svg class="search-icon" viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="6.5"/>'
               f'<path d="M16 16l4.5 4.5"/></svg></form>'
               f'<span class="spacer"></span>'
               + "".join(f'<a class="btn quick" href="/start/{e(wf.id)}" data-modal>{e(wf.title)}</a>'
                         for wf in self.quick_starts(me)[:3])
               + ('<a class="btn create" href="/start" data-modal accesskey="c" aria-keyshortcuts="Alt+C">Start work</a>'
                  if self.has_start(req) else "")
               + self._me_menu(me) + '</header>')
        pane, said, own = "Navigator", "navigator", ""   # what the second column is called on its button
        if listed:
            subnav, pane, said = listed, noun[0].upper() + noun[1:], f"list of {noun}"
            own = f' data-name="{e(said)}"'
        shell = "shell has-subnav" if subnav else "shell"
        grips = ('<div class="col-resizer" data-col="side" role="separator" aria-orientation="vertical" '
                 'aria-label="Resize the sidebar" aria-valuenow="280" aria-valuemin="56" aria-valuemax="480" tabindex="0"></div>'
                 + ('<div class="col-resizer" data-col="nav" role="separator" aria-orientation="vertical" '
                    f'aria-label="Resize the {e(said)}" aria-valuenow="340" aria-valuemin="160" aria-valuemax="640" tabindex="0"></div>'
                    if subnav else ""))
        chev = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M15 6l-6 6 6 6"/></svg>'
        tabs = ('<div class="pane-tab" data-col="side"><button type="button" class="pane-toggle" data-col="side" '
                'aria-label="Collapse the sidebar" title="Collapse the sidebar ([)" aria-expanded="true" aria-controls="side" '
                f'aria-keyshortcuts="[">{chev}</button></div>'
                + ('<div class="pane-tab" data-col="nav"><button type="button" class="pane-toggle" data-col="nav" '
                   f'aria-label="Hide the {e(said)}" title="Hide the {e(said)}" aria-expanded="true" aria-controls="subnav"{own}>'
                   f'{chev}<span class="pane-name" aria-hidden="true">{e(pane)}</span></button></div>' if subnav else ""))
        if subnav.startswith("<nav "):   # the navigator's id, at the end of its tag: what the button controls
            subnav = subnav.replace(">", ' id="subnav">', 1)
        legal = self._legal_html()   # the sidebar's, again at the page's foot: shown when the sidebar is a rail or hidden
        foot = f'<p class="legal main-legal">{legal}</p>' if legal else ""
        boot = "<script>" + COLS_BOOT.replace("@HASNAV@", "true" if subnav else "false") + "</script>"
        return (f'{head}{top}{boot}<div class="{shell}">{side}{subnav}{grips}{tabs}'
                f'<main id="main" tabindex="-1"{" class=bleed" if bleed else " class=record" if frame else ""}>{self._opens_now(me)}{self._moving_now(me)}{page}{foot}</main></div></body></html>')

    def _in_setup(self, path: str) -> bool:
        """Whether a page is of Setup or of what is found in it: a settings page, for how the organization works is not among its work."""
        if sd := next((s for s in self.subjects if path == f'/{s["path"]}' or path.startswith(f'/{s["path"]}/')), None):
            path = f'/records/{sd["type"]}'   # (a type with an address of its own is found by that one too)
        m = re.match(r"/records/([A-Za-z][A-Za-z0-9_]*)(?:/|$)", path)
        return bool(m) and (self.hub.ruled_by_setup(f"{m.group(1)}/") or self.hub.found_in_setup(f"{m.group(1)}/"))

    def _mark(self) -> str:
        """The organization's mark, top left: its logo when a policy owner has set one, else its short code."""
        logo = self.hub.organization.get("logo")
        if logo:
            return (f'<span class="mark logo-img"><img src="/organization/logo?v={e(logo["sha256"][:12])}" alt="" '
                    f'width="24" height="24"></span>')
        return f'<span class="mark">{e(self._code())}</span>'

    def _organization_menu(self, me, mark: str) -> str:
        """Top left: the organization, which leads home. Its settings are in the menu under the reader's name."""
        name = self.hub.organization.get("name", "Nova")
        return f'<a class="logo" href="/" aria-label="{e(name)}: home">{mark}<span>{e(name)}</span></a>'

    def _about_card(self) -> str:
        """What the organization is built from, read-only: the base, each module with its version and the overlay with its.
        None of it changes on a page: each changes when it is upgraded."""
        pack = self.hub.pack
        if pack is None:
            return ""
        try:
            base = f"version {packmod.base_version()}"
        except (OSError, ValueError):
            base = "version not known"
        rows = [("Base", base)]
        reasons = self.module_reasons()
        for mid in self.hub.installed_modules():
            name = reasons.get(mid, (mid, ""))[0]
            v = self.hub.module_version(mid)
            rows.append((f"Module: {name}", f"version {v}" if v else "version not known"))
        rows.append((f"Overlay: {pack.name}", f"version {pack.version}"))
        table = "".join(f"<tr><th scope=\"row\">{e(k)}</th><td>{e(v)}</td></tr>" for k, v in rows)
        return ('<section class="admin-group about-organization"><h2>About this organization</h2><p class="muted">What it is '
                'built from. None of this changes on a page: the base, each module and the overlay change when they are '
                f'upgraded.</p><table class="kv">{table}</table></section>')

    # posted by script and saved as a file (``assets.py``, ``data-download``); with no script, the form's own post
    EXPORT_CARD = (
        '<section class="card settings stack organization-export" style="max-width:760px"><h2>{label}</h2>'
        '<p class="muted">{help} Loaded into a new, empty Nova, work carries on there. It holds everything people '
        'wrote, so keep it as you would the organization itself. Passphrases, tokens, sign-in codes and sessions are not '
        'in it: they are issued anew where it is loaded.</p>'
        '<form method="post" action="/settings/organization/export" class="filters" data-download>'
        '<button class="primary" id="{id}">{label}</button>'
        '<span class="muted" role="status" data-download-status></span></form></section>')

    def _organization_settings(self, me) -> dict[str, settings_fields.Setting]:
        return settings_fields.organization_settings(self.hub, me, self.signed_in_by)

    def _editor_name(self, part: str) -> str:
        return settings_fields.editor_name(self.hub, part)

    def _editor_field(self, s: "settings_fields.Setting | None") -> str:
        """The choice of who edits office files, where two of what is installed can (nothing, where only one does)."""
        if s is None:
            return ""
        chosen = str(self.hub.organization.get("file_editor") or "")
        got = "".join(f'<option value="{e(p)}"{" selected" if p == chosen else ""}>{e(self._editor_name(p))}</option>'
                      for p in dict.fromkeys(hooks.part_of(k) for k, _ in hooks.editors(self.hub.pack)))
        return (f'<div class="field"><label>{e(s.label)}<select name="file_editor" id="{s.id}" aria-describedby="h-editor">'
                f'<option value="">Not chosen</option>{got}</select></label><small class="help" id="h-editor">{e(s.help)}</small>'
                '</div><input type="hidden" name="_file_editor" value="1">')

    def page_practice_moved(self, req):
        raise Redirect("/settings/organization")

    def page_organization(self, req, error: str = "", done: bool | str = False, kept: dict | None = None):
        """The organization among the settings: its name and
        contact details, who hears when work is stuck, and its shortcuts. A policy owner has them in a
        form, with the logo and the export; everyone else reads them. Who the organization is (its law, where data stays)
        and what it is built from are shown, fixed."""
        p = {**self.hub.organization, **(kept or {})}
        fixed = [("Kind", (p.get("kind") or "").replace("-", " ")), *self._pack_facts(),
                 ("Jurisdiction", p.get("jurisdiction")), ("Privacy law", p.get("privacy_law")),
                 *self._residency_facts(p)]
        rows = "".join(f"<tr><th>{e(k)}</th><td>{e(v)}</td></tr>" for k, v in fixed if v)
        mods = "".join(f'<tr><th scope="row">{e(name)} <span class="muted">({e(mid)})</span></th><td>{e(why)}</td></tr>'
                       for mid, (name, why) in self.module_reasons().items())
        has = self._organization_settings(req["me"])
        body = ((self._organization_form(has, p, kept, error, done) if self.hub.is_policy_owner(req["me"])
                 else self._organization_facts(has, p)) +
                f'<section class="admin-group"><h2>Who the organization is</h2><p class="muted">From its overlay: these change '
                f'only when a policy owner reviews an upgrade of it and another puts it into force.</p>'
                f'<table class="kv">{rows}</table>'
                + (f'<h3>Its modules, and why each is here</h3><table class="kv" id="organization-modules">{mods}</table>'
                   if mods else "") + '</section>' + self.org_key_section(req["me"]) + self._about_card())
        return self.layout(req, "Organization", body, crumbs=[("/settings", "Settings"), (None, "Organization")])

    def _organization_facts(self, has: dict, p: dict) -> str:
        """What the form holds, as it is read by whoever may not change it."""
        said = settings_fields.organization_said(self.hub, has, p)
        value = lambda s: e(said[s.key]) or '<span class="muted">not set</span>'
        rows = "".join(f'<tr id="{s.id}"><th scope="row">{e(s.label)}</th><td>{value(s)}</td></tr>' for s in has.values())
        return ('<section class="admin-group"><h2>The organization</h2><p class="muted">A policy owner changes these: you may '
                'read them.</p>'
                f'<table class="kv" id="organization-facts">{rows}</table></section>')

    def _organization_form(self, has: dict, p: dict, kept: dict | None, error: str, done: bool | str) -> str:
        """The organization's settings in a form, and beside it the logo and the export: for its policy owners."""
        err = f'<div class="error" role="alert" tabindex="-1">{e(error)}</div>' if error else ""
        ok = (f'<div class="ok" role="status">{e(done) if isinstance(done, str) else "The organization&#x27;s settings are saved."}'
              f'</div>' if done else "")
        inputs = []
        for s in (s for s in has.values() if s.kind):
            k, label, kind, help_ = s.key, s.label, s.kind, s.help
            hid = f' id="{s.id}"' + (f' aria-describedby="h-{k}"' if help_ else "")
            hint = f'<small class="help" id="h-{k}">{e(help_)}</small>' if help_ else ""
            v = p.get(k) or ""
            ctl = (f'<textarea name="{k}" rows="3"{hid}>{e(v)}</textarea>' if kind == "textarea" else
                   f'<input name="{k}" type="{kind}" value="{e(v)}"{hid}'
                   + (' required maxlength="120"' if k == "name" else "")
                   + (f' placeholder="{e(self._initials(p.get("name", "")))}" pattern="[A-Z][A-Z0-9]{{1,5}}"'
                      if k == "code" else "") + (' list="tz-list"' if k == "timezone" else "") + ">")
            inputs.append(f'<div class="field"><label>{e(label)}'
                          f'{" <span class=req aria-hidden=true>*</span>" if k == "name" else ""}{ctl}</label>{hint}</div>')
        import zoneinfo
        tzs = "".join(f'<option value="{e(z)}">' for z in sorted(zoneinfo.available_timezones()) if "/" in z)
        roles = "".join(f'<option value="{e(r["id"])}"{" selected" if r["id"] == p.get("escalation_role") else ""}>'
                        f'{e(r["name"])}</option>' for r in self.hub.roles() if r["id"] != "everyone")
        members = set(self.hub.member_types())
        types = sorted((t for t in self.hub.record_types().values() if not t.part_of and t.id not in members),
                       key=lambda t: t.plural.lower())
        fmts = "".join(f'<option value="{e(k)}"{" selected" if k == self.hub.office_format() else ""}>{e(v)}</option>'
                       for k, v in self.hub.OFFICE_FORMATS.items())
        ticked = self.hub.blank_kinds()
        blanks = "".join(f'<label class="radio multi"><input type="checkbox" class="opt-input" name="blank_kinds" value="{e(k)}"'
                         f'{" checked" if k in ticked else ""}> <span>{e(lbl)} (.{e(k)})</span></label>'
                         for k, (lbl, _) in hooks.blank_kinds(self.hub.pack).items())
        s = has.get("blank_kinds")
        blanks = (f'<fieldset class="choices options" id="{s.id}"><legend>{e(s.label)}</legend>{blanks}</fieldset>'
                  f'<small class="help">{e(s.help)}</small><input type="hidden" name="_blank_kinds" value="1">') if s else ""
        chosen = p.get("shortcuts") or []
        chip = lambda v, words: (f'<label class="radio multi"><input type="checkbox" class="opt-input" name="shortcuts" '
                                 f'value="{e(v)}"{" checked" if v in chosen else ""}> <span>{e(words)}</span></label>')
        chips = "".join(chip(t.id, t.plural) for t in types)
        starts = "".join(chip("start:" + w.id, w.title or w.id) for w in (x["workflow"] for x in self.hub.workflows()))
        logo = p.get("logo")
        logo_card = (
            f'<section class="card settings stack organization-logo" style="max-width:760px"><h2>{e(has["logo"].part)}</h2>'
            f'<p class="muted">{e(has["logo"].help)}</p>'
            + (f'<div class="logo-current"><span class="mark logo-img"><img src="/organization/logo?v='
               f'{e(logo["sha256"][:12])}" alt="The organization\'s logo" width="24" height="24"></span>'
               f'<span class="muted">Set by {e(self.member_name(logo.get("set_by")))}, {e(str(logo.get("set_at", ""))[:10])}'
               f'</span></div>' if logo else "")
            + '<form method="post" action="/settings/organization/logo" enctype="multipart/form-data" class="stack">'
              f'<div class="field"><label>{e(has["logo"].label)}<input type="file" name="logo" id="{has["logo"].id}" required '
              f'data-max-bytes="{self.hub.MAX_FILE}" '
              'accept="image/png,image/jpeg,image/webp,image/svg+xml"></label></div>'
              f'<div class="filters"><button class="primary">{"Replace the logo" if logo else "Upload the logo"}</button>'
              '</div></form>'
            + ('<form method="post" action="/settings/organization/logo" class="filters">'
               '<input type="hidden" name="remove" value="1"><button>Remove the logo</button></form>' if logo else "")
            + '</section>')
        esc, fmt, search, short, export = (has[k] for k in ("escalation_role", "office_format", "search_seconds", "shortcuts", "export"))
        return (f'{ok}{err}<form method="post" action="/settings/organization" class="card settings stack" style="max-width:760px">'
                f'<h2>The organization</h2>{"".join(inputs)}<datalist id="tz-list">{tzs}</datalist>'
                f'<h2>{e(esc.part)}</h2><div class="field"><label>{e(esc.label)}<select name="escalation_role" id="{esc.id}" '
                f'aria-describedby="h-esc">{roles}</select></label><small class="help" id="h-esc">{e(esc.help)}</small></div>'
                + self._joining_field(has.get("ask_to_join"), (kept or p).get("ask_to_join")) +
                f'<h2>{e(fmt.part)}</h2><div class="field"><label>{e(fmt.label)}<select name="office_format" id="{fmt.id}" '
                f'aria-describedby="h-office">{fmts}</select></label><small class="help" id="h-office">{e(fmt.help)}</small>'
                f'</div>{blanks}' + self._editor_field(has.get("file_editor")) +
                f'<h2>{e(search.part)}</h2><div class="field"><label>{e(search.label)}<input id="{search.id}" '
                f'type="number" name="search_seconds" min="1" max="{self.hub.SEARCH_SECONDS_MAX}" '
                f'value="{e(str((kept or {}).get("search_seconds") or self.hub.search_ms() // 1000))}" '
                f'aria-describedby="h-search"></label><small class="help" id="h-search">{e(search.help)}. Empty: '
                f'{self.hub.SEARCH_SECONDS} seconds</small></div>'
                f'<h2>{e(short.label)}</h2><p class="muted">{e(short.help)}</p>'
                f'<fieldset class="choices options" id="{short.id}"><legend>{e(short.also[0])}</legend>{chips}'
                f'</fieldset>' + (f'<fieldset class="choices options"><legend>{e(short.also[1])}</legend>{starts}</fieldset>'
                                  if starts else "")
                + '<input type="hidden" name="_shortcuts" value="1"><div class="filters"><button class="primary">'
                f'Save the organization\'s settings</button><a class="btn" href="/settings">Cancel</a></div></form>'
                + logo_card + self.EXPORT_CARD.format(label=e(export.label), help=e(export.help), id=export.id))

    @staticmethod
    def _joining_field(s: settings_fields.Setting | None, asks) -> str:
        """Whether someone new waits for an admin (nothing, where it is not asked)."""
        if s is None:
            return ""
        return (f'<h2>{e(s.part)}</h2><div class="field"><label class="radio multi"><input type="checkbox" class="opt-input" '
                f'name="ask_to_join" id="{s.id}" value="1" aria-describedby="h-join"{" checked" if asks else ""}> '
                f'<span>{e(s.label)}</span></label><small class="help" id="h-join">{e(s.help)}</small></div>'
                '<input type="hidden" name="_ask_to_join" value="1">')

    def post_organization(self, req):
        f = self.form(req)
        changes = {s.key: f.get(s.key, "") for s in settings_fields.ORGANIZATION if s.kind}
        changes["escalation_role"] = f.get("escalation_role", "")
        if f.get("office_format"):
            changes["office_format"] = f["office_format"]
        if "search_seconds" in f:
            changes["search_seconds"] = f["search_seconds"]
        if self.signed_in_by and f.get("_ask_to_join"):
            changes["ask_to_join"] = f.get("ask_to_join") == "1"
        if f.get("_file_editor"):
            changes["file_editor"] = f.get("file_editor", "")
        if f.get("_blank_kinds"):
            got = f.get("blank_kinds", [])
            changes["blank_kinds"] = got if isinstance(got, list) else [got]
        if f.get("_shortcuts"):
            got = f.get("shortcuts", [])
            changes["shortcuts"] = got if isinstance(got, list) else [got]
        try:
            self.hub.set_organization(req["me"], changes)
        except Invalid as exc:
            raise Rendered(422, self.page_organization(req, error=str(exc), kept=changes)) from None
        return self.page_organization(req, done=True)

    def post_organization_export(self, req):
        """The whole state as one HDF5 seed, downloaded (``seed.export``). For a person in the browser only: never a
        token (an agent, a service, an API or MCP client)."""
        from .. import seed
        me = req["me"]
        if not req.get("cookie_session"):
            why = "everything is exported from the page, by a person signed in, never with a token"
            self.hub.track.append(me, "access.denied", req["path"],
                                  data={"relation": "policy_owner", "what": "export everything"})
            raise Denied(why)
        try:
            data, name = seed.export(self.hub, me)
        except Invalid as exc:
            raise Rendered(422, self.page_organization(req, error=str(exc))) from None
        return Download(({"Content-Type": "application/x-hdf5",
                          "Content-Disposition": f'attachment; filename="{name}"'}, data))

    def post_organization_logo(self, req):
        """Set or remove the organization's logo. Upload: multipart/form-data with the file in the field ``logo``.
        Remove: a plain form with ``remove=1``."""
        self.hub.require(req["me"], "policy_owner", "organization:main", "change the organization's logo")
        sent = (req.get("headers") or {}).get("content-type", "").lower().startswith("multipart/form-data")
        try:
            if sent:
                got = multipart(req).get("logo")
                if not isinstance(got, tuple) or not got[2]:
                    raise Invalid("choose a picture to use as the logo")
                self.hub.set_organization_logo(req["me"], got[2], got[0] or "")
                words = "The logo is set."
            else:
                if not self.form(req).get("remove"):
                    raise Invalid("choose a picture to use as the logo")
                self.hub.set_organization_logo(req["me"], None)
                words = "The logo is removed."
        except Invalid as exc:
            raise Rendered(422, self.page_organization(req, error=str(exc))) from None
        return self.page_organization(req, done=words)

    def get_organization_logo(self, req):
        """The logo, for any signed-in member. A picture opened directly can run nothing (its policy sandboxes it)."""
        got = self.hub.organization_logo()
        if got is None:
            raise NotFound("this organization has no logo")
        data, meta = got
        h = {"Content-Type": meta["content_type"], "X-Content-Type-Options": "nosniff", "ETag": f'"{meta["sha256"]}"',
             "Cache-Control": "no-cache",
             "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox"}
        if (req.get("headers") or {}).get("if-none-match", "") == h["ETag"]:
            raise Rendered(304, "", headers={k: v for k, v in h.items() if k != "Content-Type"})
        return Download((h, data))

    def _me_menu(self, me) -> str:
        """The signed-in member's menu, top right: their profile, their settings, signing out."""
        rnames = {r["id"]: r["name"] for r in self.hub.roles()}
        roles = ", ".join(rnames.get(r, r) for r in self.hub.roles_of(me["id"])) or me["kind"]
        item = lambda href, words: f'<a role="menuitem" href="{e(href)}">{e(words)}</a>'
        return (f'<div class="me avatar-menu"><button type="button" aria-haspopup="menu" aria-expanded="false" '
                f'aria-controls="me-menu" aria-label="{e(me["name"])}: your profile and settings">{self._av(me)}'
                f'<span class="name">{e(me["name"])}</span><svg class="chev" width="12" height="12" viewBox="0 0 24 24" '
                f'aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M6 9l6 6 6-6"/></svg>'
                f'</button><div role="menu" id="me-menu" aria-label="Your profile and settings" hidden>'
                f'<div class="menu-head"><b>{e(me["name"])}</b><span>{e(roles)}</span></div>'
                + item(self.member_href(me), "Your profile") + item("/me/settings", "Your settings") + item("/settings", "Organization settings")
                + item("/learn", "Learn Nova")
                + ('<div role="separator"></div>' + item(gateway.sign_out() if self.gateway else "/logout", "Sign out")
                   if not self.tapas else "")
                + '</div></div>')

    def _whole_path(self, req, me) -> str:
        """The page the left panel marks a line for: a part's page (an allergy, a visit's note) is marked as its owner's,
        up to the first owner that is not itself a part."""
        path = req["path"]
        for _ in range(4):  # a part of a part of a part, at most
            path = self.flat_path(path)
            m = re.fullmatch(r"/records/([A-Za-z][A-Za-z0-9_]*)/(new|[A-Za-z0-9_.-]+)(/.*)?", path)
            rt = self.hub.record_type(m.group(1)) if m else None
            if not (rt and rt.part_of and me and self._may_read(me, rt.id)):
                break
            if m.group(2) == "new":  # adding a part from its owner's page: the owner is in the query
                of = self._owner_field(rt)
                owner = str(req["query"].get(of["name"]) or req["query"].get(of["path"]) or "") if of else ""
            else:
                rec = self.hub.records.read(rt.id, m.group(2))
                owner = self.hub.owner_of(rec) if rec else None
            if not owner or not schema.REF_TEXT.fullmatch(owner):
                break
            path = self.record_href(owner)
        return path

    def _legal_html(self) -> str:
        """The law line and the data-residency notice the sidebar and (in its rail) the page's foot carry, as HTML."""
        p = self.hub.organization
        legal = " · ".join(x for x in (p.get("privacy_law"), self._residency_line(p)) if x)
        notice = self._residency_notice()
        if notice:  # a whole sentence that links to where it is explained
            legal = f'{e(legal)}. ' if legal else ""   # two sentences: the line, then the notice
            return f'{legal}{e(notice)} <a href="/settings/data-location">See Settings.</a>'
        return e(legal)

    @staticmethod
    def _side_link(href: str, label: str, icon: str, on: bool = False, count: str = "", tip: str = "") -> str:
        """One link of the sidebar, ``count`` (HTML) at its end, ``tip`` in its tooltip. Between the zero bytes: the rail's mark
        for a link whose icon another link shares, which ``_monograms`` settles once they are all drawn."""
        cur = (' aria-current="page"' if on else "") + (f' title="{e(tip)}"' if tip else "")
        return (f'<a class="nav{" on" if on else ""}" href="{e(href)}"{cur}><svg viewBox="0 0 24 24" aria-hidden="true">'
                f'{ICONS[icon]}</svg><span class="nav-t">{e(label)}</span>'
                f'\x00{icon}\x00{e(label)}\x00{count}</a>')

    def _side_column(self, name: str, parts: list[str]) -> str:
        """The first column of every page: its links (``name`` is said to a screen reader), then the law line."""
        legal = self._legal_html()
        return (f'<aside class="side" id="side"><nav aria-label="{e(name)}">{"".join(parts)}</nav>'
                + (f'<p class="legal">{legal}</p>' if legal else "") + "</aside>" + SIDE_TOP)

    def _has_own(self) -> bool:
        """Whether the organization has something of its own to show: it was set up from an overlay that brings modules or definitions, or
        somebody has made a record or started work. Until then it is Setup, and the pages that would be empty have no link."""
        hub, pack = self.hub, self.hub.pack
        if pack is None or pack.requires_by or pack.type_sources or pack.workflow_sources:
            return True
        novas = [GROUP_TYPE, *hub.member_types(), *hub.types_not_automated(), *hub.fixed_types()]
        return bool(hub.db.records.find({"type": {"$nin": novas}, "data.meta.deleted": None}, fields=["_id"], limit=1) or hub.db.runs.count({}))

    def _sidebar(self, req, me) -> str:
        if not me:
            return self._side_column("Main", [])
        inbox = self.hub.engine.inbox(me, titles=False)   # counted and weighed here, never named
        given = self.given_work(me, inbox)
        n = sum(i["kind"] != "notice" for i in inbox) + len(given)
        red = len(self._urgent(me, inbox, named=False, whose="mine")) + sum(g["late"] for g in given)
        count = f'<span class="count">{n}</span>' if n else ""
        if red:  # urgent work first, in red, said in words to a screen reader
            count = (f'<span class="count urgent" title="{red} urgent">{red}<span class="vh"> urgent</span></span>'
                     + count.replace('class="count"', 'class="count also"'))
        home, path = next(iter(self.work_tabs(me))), self.flat_path(req["path"])
        on = path == home or any(path == h or path.startswith(h + "/") for h in ACROSS)   # one of its tabs
        parts = [self._side_link(home, "Your work", "inbox", on, count), self.panel_html(req, me)]
        return self._monograms(self._side_column("Main", parts))

    @staticmethod
    def _monograms(markup: str) -> str:
        """In the rail a link is its icon alone, and links that share an icon (the record types, the views, the saved
        filters) would be identical squares: each of those gets a short monogram of its label, one or two letters, and no
        two in the sidebar have the same one, whatever their icons (a type and a view of one name are two links). A word
        that two or more links of an icon share ("Boat orders", "Boat parts") does not tell them apart, so it is left out
        before the letters are picked, unless the label has no other. A link whose icon is its own gets none."""
        mark = re.compile(r"\x00([\w-]+)\x00(.*?)\x00")
        links = [(icon, re.findall(r"[^\W_]+", html.unescape(label).upper()) or ["?"]) for icon, label in mark.findall(markup)]
        size = Counter(icon for icon, _ in links)
        holders = Counter((icon, w) for icon, words in links for w in set(words))   # how many of an icon's links say a word
        taken: set[str] = set()
        chosen = []   # one for each link, in order: two links of one name and icon are still told apart
        for icon, words in links:
            tag = ""
            if size[icon] > 1:
                own = [w for w in words if holders[icon, w] == 1] or words
                tag = next(t for t in App._monogram_tries(own) if t not in taken)
                taken.add(tag)
            chosen.append(tag)
        tags = iter(chosen)
        return mark.sub(lambda _: f'<span class="mono" aria-hidden="true">{e(t)}</span>' if (t := next(tags)) else "", markup)

    @staticmethod
    def _monogram_tries(words: list[str]):
        """The monograms a label's words can have, the best first: the first letter, the initials of the first two words,
        the first letter with each later one, then the first letter with a number, which never runs out."""
        first = words[0][0]
        yield first
        if len(words) > 1:
            yield first + words[1][0]
        for letter in "".join(words)[1:]:
            yield first + letter
        for n in itertools.count(2):
            yield f"{first}{n}"

    def _off_premises(self) -> dict[str, list[str]]:
        """Who works on organization data off the premises, and for which agents, by what the organization has listed (its
        pack's ``[[models.hosted]]``, and what a second policy owner approved on an agent's profile: reviewed
        settings): ``{"Anthropic, outside Canada": [agent ids]}``, once each. A record's values go there, never a
        file. The hub's own policy is read, never a guess: it is the one place that knows both lists. Nothing while the
        server does not allow hosted models (``NOVA_ALLOW_EXTERNAL_MODELS``): the list is what the organization decided,
        and the switch decides whether any of it happens."""
        rows = self.hub.hosted_policy() if self.hub.pack else []
        out: dict[str, list[str]] = {}
        if not getattr(getattr(self.hub, "models", None), "allow_external", True):
            return out   # hosted models are switched off on this server (the switch the runner reads): nothing goes there
        for r in rows:
            if r.get("agents"):
                who = out.setdefault(f"{r['provider']}, {r['region']}", [])
                who += [a for a in r["agents"] if a not in who]
        return out

    def _read_off_premises(self) -> list[str]:
        """"Anthropic, outside Canada", once each, for the sidebar's line."""
        return list(self._off_premises())

    def _agent_name(self, mid: str) -> str:
        try:
            return self.hub.member(mid).get("name") or mid
        except HubError:
            return mid

    def _pack_facts(self) -> list[tuple[str, str]]:
        """The overlay the organization runs, on the base organization."""
        pack = self.hub.pack
        if pack is None:
            return []
        return [("Overlay", f"{pack.name} (version {pack.version})")]

    MODULE_REASONS = {"requires": "the {} overlay requires it", "overlay": "the {} overlay adds it",
                      "module": "{} builds on it"}

    def module_reasons(self) -> dict[str, tuple[str, str]]:
        """Each installed module, in install order, and why it is here in words (``pack.module_reasons``): what the
        pack builds on, what a custom overlay adds, what another module needs; else a policy owner installed it."""
        pack = self.hub.pack
        if pack is None:
            return {}
        names = {m.id: m.organization.get("name", m.id) for m in pack.modules}
        return {mid: (names.get(mid, mid),
                      "; ".join(self.MODULE_REASONS[w].format(names.get(who, who) if w == "module" else who)
                                for w, who in why) or "a policy owner installed it here")
                for mid, why in packmod.module_reasons(pack, self.hub.installed_modules()).items()}

    def _hosted_sentences(self) -> list[str]:
        """One sentence for each place data goes off the premises, built from the organization's ``models.hosted`` entries:
        the agents (named as agents), the provider and where it is, and, from ``files``, whether the documents they read go
        too. Agents the entries let read files are named apart from those that are not."""
        rows = self.hub.hosted_policy()
        where: dict[str, dict[bool, list[str]]] = {}
        for r in rows:
            for a in r.get("agents") or []:
                got = where.setdefault(f"{r['provider']}, {r['region']}", {True: [], False: []})[bool(r.get("files"))]
                if a not in got:
                    got.append(a)
        out = []
        for w, kinds in where.items():
            for files in (True, False):
                ids = [a for a in kinds[files] if files or a not in kinds[True]]  # one that may read files is said once
                if not ids:
                    continue
                names = _and([f"the {schema.mid_sentence(self._agent_name(a))}" for a in ids])   # "the review agent"
                many = len(ids) > 1
                if files:
                    what = f"record text and the documents {'they' if many else 'it'} read{'' if many else 's'}"
                else:
                    what = "record text only, never a document"
                out.append(f"{names[:1].upper()}{names[1:]} {'send' if many else 'sends'} {what}, to {w}.")
        return out

    def _residency_facts(self, p: dict) -> list[tuple[str, str]]:
        """The settings rows on where the data is: where it stays, and (only when a model off the premises is listed)
        which agents send what to whom, naming nothing the organization has not said: no row for what it did not state."""
        where = p.get("data_residency")
        sent = " ".join(self._hosted_sentences())
        if not sent:
            return [("Data stays in", where)] if where else []
        return [*([("Data is kept in", where)] if where else []), ("Sent off the premises", sent)]

    def _residency_line(self, p: dict) -> str:
        """The sidebar's small line on where the data is. An organization whose pack names no ``data_residency`` makes no
        claim about it."""
        where = p.get("data_residency")
        if not where:
            return ""
        return f"data is kept in {where}" if self._off_premises() else f"data stays in {where}"

    def _residency_notice(self) -> str:
        """The sidebar's whole sentence when a model off the premises is listed: "Some data goes to Anthropic, outside
        Canada." (the sidebar adds the link to Settings), else nothing."""
        away = self._read_off_premises()
        return f"Some data goes to {'; '.join(away)}." if away else ""

    def _may_read(self, me, rtype) -> bool:
        try:
            return bool(self.hub.may_read(me, rtype))
        except HubError:
            return False

    def _code(self) -> str:
        """The organization's short code (``Hub.organization_code``)."""
        return self.hub.organization_code()

    @staticmethod
    def _initials(name: str) -> str:
        from ..hub import initials
        return initials(name)

    # Nebari's blue, green, red, magenta, yellow, teal, neutral and zinc steps, each 4.5:1 under the white initials
    AV_COLORS = ("#2e63ed", "#006e2e", "#d2161c", "#9547c0", "#725600", "#2c817a", "#617388", "#5a5a61")

    def _av(self, m) -> str:
        """An avatar: round for people, square for agents and services."""
        if m is None:
            return ('<span class="av empty" role="img" title="Nobody has taken this yet" '
                    'aria-label="Nobody has taken this yet">?</span>')
        if isinstance(m, str):
            if m.startswith(("workflow:", "pack:", "type:", "trigger:")):
                return '<span class="av automation" title="automation">⚙</span>'
            try:
                m = self.hub.member(m)
            except NotFound:
                return ('<span class="av" style="background:#617388" role="img" title="Someone no longer in the '
                        'team" aria-label="Someone no longer in the team">?</span>')
        color = self.AV_COLORS[sum(map(ord, m["id"])) % len(self.AV_COLORS)]
        return (f'<span class="av {e(m["kind"])}" style="background:{color}" title="{e(m["name"])} ({e(m["kind"])})">'
                f'{e(self._initials(m["name"])[:2])}</span>')

    def _key(self, iid: str) -> str:
        """A work item's key for the member reading now: its record's (ENG-12), or the organization's code and its number (``Hub.item_key``)."""
        me = self.reader()
        return self.hub.item_key(iid, me, self.reach_of(me) if me else None)

    ITEM_STATUS = {"open": ("To do", ""), "claimed": ("In progress", "prog"), "held": ("Waiting for the owner", "wait"),
                   "done": ("Done", "done"), "cancelled": ("Cancelled", ""), "waiting": ("Waiting", "wait")}
    STEP_STATE = {"pending": ("To come", ""), "active": ("Now", "prog"), "done": ("Done", "done"),
                  "skipped": ("Not needed", ""), "failed": ("Stopped", "bad"), "waiting": ("Now", "wait"),
                  "queued": ("In the queue", "wait"), "running": ("Under way", "prog"),
                  "if-needed": ("If needed", "")}
    RUN_STATUS = {"running": ("In progress", "prog"), "completed": ("Done", "done"), "cancelled": ("Cancelled", ""),
                  "failed": ("Failed", "")}

    @staticmethod
    def _loz(table: dict, status: str) -> str:
        label, cls = table.get(status, (status, ""))
        return f'<span class="loz {cls}">{e(label)}</span>'

    def _item_loz(self, item) -> str:
        if item["kind"] == "hold" and item["status"] == "open":
            return '<span class="loz wait">Awaiting approval</span>'
        return self._loz(self.ITEM_STATUS, item["status"])

    KI = {"task": ("T", "Task: something to do and fill in"), "gate": ("D", "Decision: a person decides and signs"),
          "hold": ("H", "Approval: a person checks an agent's high-risk work"),
          "notice": ("!", "Notice: something to read and acknowledge"),
          "automation": ("A", "Automation: the system does this step"),
          "wait": ("W", "Waiting: for a time or for something to happen")}

    @classmethod
    def _ki(cls, kind: str) -> str:
        letter, label = cls.KI.get(kind, ("?", "Other work"))
        return f'<span class="ki {e(kind)}" role="img" title="{e(label)}" aria-label="{e(label)}">{letter}</span>'

    def _board_legend(self) -> str:
        """What the marks on a card mean: the kind letters, the avatars and how far an agent is."""
        kinds = "".join(f'<li><span class="ki {k}" aria-hidden="true">{letter}</span> {e(label)}</li>'
                        for k, (letter, label) in self.KI.items())
        agents = "".join(f"<li>{agent_work_mark(state, words=said)}</li>" for state, said in (
            ("queued", "In an agent's queue, or the agent is working on it"), ("no-worker", "It waits: no agent worker is running"),
            ("passed", "An agent passed it to people"), ("failed", "An agent could not do it")))
        return (f'<details class="board-legend"><summary>What the marks on a card mean</summary>'
                f'<ul class="plain">{kinds}<li><span class="av empty" aria-hidden="true">?</span> Nobody has taken '
                f'it yet: anyone it is for may</li><li><span class="badge person">a person must do this</span> No '
                f'agent may take it</li><li><span class="badge urgent">Urgent</span> Do it first</li>{agents}</ul></details>')

    def member_name(self, mid):
        if not mid:
            return ""
        if str(mid).startswith(("workflow:", "trigger:")):
            return "automation"
        try:
            return self.hub.member(mid)["name"]
        except NotFound:
            return self.hub.actor_words(mid) or mid

    def _type_label(self, rtype: str) -> str:
        """A record type as people call it (its label), never its id."""
        rt = self.hub.record_type(rtype) if rtype else None
        return rt.label if rt is not None else self.human(rtype)

    def _group_links(self, gids, names: dict | None = None) -> str:
        """Groups for people to read: each its name, linked to the group's page. ``names``: of every group, for a page that asks of many."""
        names = {r["id"]: r["name"] for r in self.hub.roles()} if names is None else names
        return ", ".join(f'<a href="/records/UserGroup/{e(g)}">{e(names.get(g, g))}</a>' for g in gids)

    def _member_groups(self, m: dict, told: bool = False) -> str:
        """The groups a member is in, on their page: each linked to the group's own page, where who else is in it is read.
        ``told``: with which came with their sign-in, and from which group there."""
        links = self._group_links(m["roles"])
        came = self.hub.sign_in_from(m) if told else {}
        said = "; ".join(f'{self._role_words(r)} ({", ".join(gs) if gs else "kept: the organization needs someone in it"})'
                         for r, gs in came.items())
        note = f'<p class="muted">From their sign-in: {e(said)}.</p>' if said else ""
        return (f'<h2 id="groups">Groups</h2><p>{links}</p>{note}' if links else
                '<h2 id="groups">Groups</h2><p class="muted">Not in any group yet.</p>')

    def _role_words(self, roles) -> str:
        """Role names for people to read, never their ids: one role, or a list joined with commas."""
        if not roles:
            return ""
        if isinstance(roles, str):
            roles = [roles]
        return ", ".join((self.hub.db.roles.get(r) or {}).get("name") or r for r in roles)

    def who(self, mid) -> str:
        if not mid:
            return '<span class="muted">Unassigned</span>'
        if str(mid).startswith(("workflow:", "pack:", "type:", "trigger:")):
            return f'<span class="who">{self._av(mid)}<span class="badge automation">automation</span></span>'
        try:
            m = self.hub.member(mid)
        except NotFound:
            words = self.hub.actor_words(mid)
            if words:
                return (f'<span class="who"><span class="av automation" title="automation">⚙</span>{e(words)} '
                        f'<span class="badge automation">automation</span></span>')
            return e(mid)
        return self.who_html(m)

    def who_html(self, m: dict) -> str:
        """A member, drawn: their avatar, their name linked to their page, and what they are when not a person."""
        return f'<span class="who">{self._av(m)}<a href="{e(self.member_href(m))}">{e(m["name"])}</a>{self._kind_tag(m)}</span>'

    @staticmethod
    def _kind_tag(m: dict) -> str:
        """The badge after a member's name saying what it is (an agent, a service): none for a person, nor when the
        name says it already ("Relationship agent", never read as "Relationship agent agent"). The avatar is square
        for either."""
        kind = str(m.get("kind") or "")
        if kind == "person" or re.search(rf"\b{re.escape(kind)}\b", str(m.get("name") or ""), re.IGNORECASE):
            return ""
        return f' <span class="badge {e(kind)}">{e(kind)}</span>'

    def member_at(self, mem: dict, plain: bool = False) -> str:
        """A member named by ``@id`` in a text: avatar, name (a link to their page) and the agent badge; only the name
        (``plain``) where a link or a button already holds it."""
        if plain:
            return e(mem["name"])
        return (f'<span class="at who" data-member="{e(mem["id"])}">{self._av(mem)}'
                f'<a href="{e(self.member_href(mem))}">{e(mem["name"])}</a>{self._kind_tag(mem)}</span>')

    # what is drawn in a comment's escaped words: a line break, a member named by ``@id``, and a document named as an
    # agent's search named it to it (``Document DOC-12#file:<sha>``, the kind before it or not)
    _IN_COMMENT = re.compile(r"\n|(?<![\w@/&#;])@(?P<who>[a-z0-9][a-z0-9_.-]*[a-z0-9])"
                             r"|(?<![\w/&#.-])(?P<word>[A-Z][A-Za-z0-9_]* )?"
                             r"(?P<cited>[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)?)#file:[0-9a-f]{8,64}\b")

    def mention_text(self, text: str) -> str:
        """Text someone wrote (a comment, a reply), escaped, with each ``@id`` of a member shown as that member: avatar,
        name (a link to their page) and the agent badge. The stored text keeps the id; an ``@`` of nobody stays as written.
        A document named with its file (``DOC-12#file:<sha>``) is a link to its record (:meth:`_cited`)."""
        cache: dict = {}

        def one(m):
            if m["cited"]:
                return self._cited(m)
            mid = m["who"]
            if mid is None:
                return "<br>"
            if mid not in cache:
                try:
                    cache[mid] = self.hub.member(mid)
                except NotFound:
                    cache[mid] = None
            mem = cache[mid]
            return m.group(0) if mem is None else self.member_at(mem)
        return self._IN_COMMENT.sub(one, e(text or ""))

    def _cited(self, m) -> str:
        """A document an agent names as its search named it (``Type/id#file:<sha>`` or ``KEY#file:<sha>``), as ``record_link``
        shows its record, for a reader who may open it; the kind written before it goes, any other word stays. One that
        is no record, or not theirs to open, is as written: nothing is said of it."""
        ref = self.hub.mention_ref(None, m["cited"])   # who may open it is asked below, as ``linked_words`` asks
        rt = self.hub.record_type(ref.partition("/")[0]) if ref else None
        if rt is None or self._record_closed(self.reader(), ref):
            return m.group(0)
        word = m["word"] or ""
        return ("" if word.strip().casefold() in (rt.id.casefold(), rt.label.casefold()) else word) + self.record_link(ref)

    def _at(self, ts: str) -> str:
        """A time as pages show it: in the organization's time zone (``clock.shown``; the track keeps instants in UTC)."""
        from .. import clock
        return e(clock.shown(ts, self.hub.engine.zone()))

    def _urgency(self, it) -> str:
        """Urgent and overdue marks, and when it is due: shown wherever a piece of work is listed. The time left is
        to the nearest minute, hour or day (``_time_left``), by the hub's clock, so work given two days reads "Due in
        2d" as it opens; on hover, when it is due, in the organization's time (``_at``), not the track's UTC."""
        out = ""
        if it.get("priority") == "urgent" and it.get("kind") != "notice":
            out += ' <span class="badge urgent">Urgent</span>'
        due = it.get("due_at")
        if due and it.get("status") in ("open", "claimed", "held"):
            try:
                left = (datetime.fromisoformat(due.replace("Z", "+00:00"))
                        - self.hub.engine.instant()).total_seconds()
            except (ValueError, TypeError):
                return out
            text = self._time_left(abs(left))
            out += (f' <span class="badge overdue" title="due {self._at(due)}">Overdue {text}</span>' if left < 0 else
                    f' <span class="badge due" title="due {self._at(due)}">Due in {text}</span>')
        return out

    @staticmethod
    def _time_left(span: float) -> str:
        """``span`` seconds in the largest unit it makes at least one of, rounded to the nearest ("45m", "5h", "2d"),
        not cut down: two days less the moment a page takes reads "2d", not "1d", and 23 h 40 min reads "1d"."""
        minutes = int(span / 60 + 0.5)
        if minutes < 60:
            return f"{max(1, minutes)}m"
        hours = int(span / 3600 + 0.5)
        if hours < 24:
            return f"{hours}h"
        return f"{int(span / 86400 + 0.5)}d"

    # ------------------------------------------------------------------------------------------ sign in
    def page_login(self, req):
        q = req["query"]
        if self.dev and q.get("as"):
            nxt = str(q.get("next") or "/")
            nxt = nxt if re.fullmatch(r"/(?![/\\])[^\s\\]*", nxt) else "/"  # a page here, never another site
            raise Redirect(nxt, f"nova_as={urllib.parse.quote(q['as'])}; Path=/; HttpOnly; SameSite=Strict")
        dev = ""
        if self.dev:
            rows = "".join(f'<a class="pick-card" href="/login?as={e(m["id"])}">{self._av(m)}<span class="pick-text">'
                           f'<span class="pick-name"><span class="pick-nm">{e(m["name"])}</span> <span class="badge {m["kind"]}">{m["kind"]}</span></span>'
                           f'<span class="pick-role" title="{e(self._role_words(m["roles"]))}">'
                           f'{e(self._role_words(m["roles"]))}</span></span></a>'
                           for m in self.hub.members() if m["status"] == "active" and m["kind"] == "person")
            dev = (f'<section class="auth-dev"><h2>Dev mode: sign in as</h2><p class="muted">Signing asks for the signer\'s '
                   f'passphrase, as it does in use. Here only, someone who has set none leaves it empty; set one under '
                   f'Your passphrase (from your name at the top of the page) to sign with it.</p>'
                   f'<div class="pick-grid roomy">{rows}</div></section>')
        return self.layout(req, "Sign in", self._login_form() + dev, wide=bool(dev))

    def _login_form(self, member: str = "", error: str = "") -> str:
        err = f'<div class="error" role="alert">{e(error)}</div>' if error else ""
        return (f'{err}<form method="post" action="/login" class="card">'
                f'<label>Your member id<input name="member" value="{e(member)}" autocomplete="username" required '
                f'autocapitalize="none" spellcheck="false"></label>'
                f'<label>Your passphrase<input name="passphrase" type="password" autocomplete="current-password" '
                f'required></label><button class="primary auth-submit">Sign in</button></form>'
                f'<p class="muted auth-note">No passphrase yet, or forgotten it? {self._admins_who_help()} gives you a '
                f'one-time setup code: <a href="/setup">set your passphrase</a>. Agents, services and API clients use '
                f'access tokens.</p>')

    def _admins_who_help(self) -> str:
        """Who gives a setup code, by display name ('A member admin (Rana Haddad or Jo Tremblay)'), escaped."""
        names = [m["name"] for m in self.hub.member_admins()]
        if not names:
            return "A member admin"
        joined = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]
        return f"A member admin ({e(joined)})"

    # ------------------------------------------------------------------------------------------ your work
    def _about_state(self, me, item, reach=None):
        """``(record type, state)`` of the record a piece of work is about, when it has a lifecycle and ``me`` may read
        it (work about a record they may not open says nothing of it), else None."""
        ref = item.get("record")
        rt = self.hub.record_type(ref.partition("/")[0]) if ref else None
        if rt is None or not rt.lifecycle or not self.hub.may(me, "view", ref, reach=reach):
            return None
        rec = self.hub.records.read(*ref.split("/", 1))
        state = schema.first(rec, rt.lifecycle["path"]) if rec else None
        return (self.hub.type_for(rt, rec), state) if state else None

    def _under_way_with(self, me, item, reach=None) -> bool:
        """Whether a piece of work is "in progress with" ``me``: they took it, or it is theirs (given to them, not yet
        taken) and the work on the record it is about has begun and isn't finished (``RecordType.progress``, whatever its state's
        colour). A task is the record's step: a person given the work on a story that is in progress is working on that story,
        taken or not."""
        if item["kind"] in ("notice", "hold"):
            return False
        if item.get("claimed_by") == me["id"]:
            return True
        if holder(item)["member"] != me["id"]:
            return False
        about = self._about_state(me, item, reach)
        return about is not None and about[0].progress(about[1]) == "doing"

    def _item_status(self, me, item, reach=None) -> str:
        """The Status of a row of work: the state of the record it is about (the lifecycle's own words and tone, as the
        record's page shows it), since it is the record that is "to do" or "in progress" and the person reads the row
        for it; work about no record, or one that is kept from ``me``, says the work's own status."""
        about = self._about_state(me, item, reach) if item["kind"] != "hold" else None
        if about is None:
            return self._item_loz(item)
        stop = self._run_stop_loz(item, about[0], about[1])
        return stop or self._state_loz(about[1], about[0])

    def _run_stop_loz(self, item, rt, st=None) -> str | None:
        """The stop its record's own workflow keeps, when the work's run is at one (``stop_loz``): the same words the
        record's page gives the record, not the state of its field, which a stop of the run's does not change."""
        run = self.hub.db.runs.get(item["run_id"]) if item.get("run_id") else None
        if not run or not run.get("at"):
            return None
        try:
            wf = self.hub.workflow_of(run)[0]
        except Exception:  # noqa: BLE001 - a workflow that cannot be read says no stop
            return None
        return self.stop_loz(run, wf, rt, st)

    def _item_rows(self, items, show_reason=False, me=None, given=()):
        """Rows of work: Work says what to do (``Engine.what``: the step it is at, else its own title, a notice's
        words), never the workflow's name, which reads the same at every step; About says what the work is about
        (``Hub.run_title``); Status the state of the record it is about, when it has one (given ``me``). ``given``: records
        ``me`` is the assignee of, listed after the work (``given_rows``)."""
        if not items and not given:
            return '<div class="empty-state">Nothing here yet. Work shows up here as it is given to you or to a group you are in.</div>'
        rows = []
        reach = self.hub.reach(me) if me else None
        for it in items:
            note = f'<div class="note">{e(it["note"])}</div>' if it.get("note") else ""
            reason = f'<div class="note">Not for you: {e(it["reason"])}</div>' if show_reason and it.get("reason") else ""
            flag = (' <span class="badge person" title="No agent may take this">a person must do this</span>'
                    if it["persons_only"] and it["kind"] != "notice" else "")
            rows.append(f'<tr><td style="white-space:nowrap">{self._ki(it["kind"])} <span class="key">{self._key(it["id"])}'
                        f'</span></td><td><a href="{e(self.item_href(it))}">{e(self.hub.engine.what(it))}</a>{self._urgency(it)}{flag}{note}{reason}</td>'
                        f'<td><a href="{e(self.run_href(it["run_id"]))}">{e(it.get("run_title", ""))}</a></td>'
                        f'<td>{e(self._role_words(it["role"]))}</td><td>{self.holder_html(it, mark=True) if it["kind"] != "notice" else ""}</td>'
                        f'<td>{self._item_status(me, it, reach) if me else self._item_loz(it)}</td>'
                        f'<td class="muted" style="white-space:nowrap">{self._at(handed_at(it))}</td></tr>')
        rows += self.given_rows(me, given)
        return ('<table class="list"><tr><th>Key</th><th>Work</th><th>About</th><th>Group</th><th>Assignee</th>'
                f'<th>Status</th><th>Created</th></tr>{"".join(rows)}</table>')

    def _modules_stopped_band(self, me) -> str:
        """A module installed here whose code does not run (changed after it was reviewed, or its files are gone): said on the
        home page, since its work and actions stop. A policy owner is told why and where to put it right."""
        stopped = self.hub.modules_not_running()
        if not stopped:
            return ""
        owner = me.get("kind") == "person" and self.hub.is_policy_owner(me)
        lines = "".join(
            f'<li><b>{e(mid.replace("-", " "))}</b> is not running: its work and actions have stopped'
            + (f' ({e(why["why"])}). <a href="/modules/{e(mid)}">Put it right: {e(why["next"])}</a>' if owner
               else ". A policy owner puts it right.") + "</li>" for mid, why in sorted(stopped.items()))
        return f'<div class="flash error" role="alert"><p><b>A module has stopped.</b></p><ul>{lines}</ul></div>'

    def _approvals_section(self, me, waiting: list | None = None) -> str:
        """Changes that wait for a second policy owner and that this member may approve: a role change, what an
        agent may do, a reviewed module. Empty for anyone who approves none."""
        hub = self.hub
        waiting = hub.waiting_approvals(me) if waiting is None else waiting
        parts = []

        def table(rows_, last=lambda w: ""):
            return "".join(f'<tr><td><a href="{e(w["href"])}">{e(w["what"])}</a></td><td>{e(self.member_name(w["by"]))}</td>'
                           f'<td class="muted" style="white-space:nowrap">{self._at(w["at"])}</td>{last(w)}</tr>' for w in rows_)
        if waiting:
            whose = "your approval" if any(w["by"] == me["id"] for w in waiting) else "a second policy owner"
            parts.append(f'<section class="waiting-approvals"><h2>Waiting for {whose} ({len(waiting)})</h2>'
                         f'<p class="muted">Someone asked for these; you may approve or decline each one on its page.</p>'
                         f'<table class="list"><tr><th>Change</th><th>Asked by</th><th>Asked</th></tr>'
                         f'{table(waiting)}</table></section>')
        mine = hub.waiting_approvals(me, alone=True)
        if mine:
            theirs = {(w["href"], w["what"]) for o in hub.policy_owners() if o["id"] != me["id"] for w in hub.waiting_approvals(o)}
            parts.append(f'<section class="waiting-alone"><h2>You may approve these alone, as the organization\'s owner '
                         f'({len(mine)})</h2><p class="muted">You asked for, wrote or reviewed these yourself. Each waits for '
                         f'you alone where nobody else could approve it, else for a second policy owner. Approving alone needs a reason, is signed, and is marked on the track.</p>'
                         f'<table class="list"><tr><th>Change</th><th>Asked by</th><th>Asked</th><th>Waits for</th></tr>'
                         f'{table(mine, lambda w: "<td>" + ("You, or a second person" if (w["href"], w["what"]) in theirs else "You alone") + "</td>")}'
                         f'</table></section>')
        if hub.is_policy_owner(me) and me.get("kind") == "person":
            done = hub.approved_alone()
            if done:
                viewer = Viewer(hub, me)
                said = [(d, (Viewer.HAPPENED, Viewer.LIMITED, "") if viewer.limited(d) else   # (as the track tells it: a record may be signed into force so)
                         (d["action"], self._subject_words(d["subject"], d["version"]), d["reason"])) for d in done]
                rows_ = "".join(f'<tr><td><a href="/track/{d["seq"]}">{e(self._action_name(action))}</a></td>'
                                f'<td>{e(what)}</td><td>{e(why)}</td>'
                                f'<td class="muted" style="white-space:nowrap">{self._at(d["at"])}</td></tr>' for d, (action, what, why) in said)
                parts.append(f'<section class="approved-alone"><h2>Approved alone by the owner</h2>'
                             f'<table class="list"><tr><th>Approval</th><th>What</th><th>Reason</th><th>When</th></tr>{rows_}'
                             f'</table></section>')
        return "".join(parts)

    def _subject_words(self, subject: str, version: int | None = None) -> str:
        """What an approval was about, in words: a member by name, a definition by its title (with its ``version``), a change
        to a setting or a list by what it did, a module or a connector by its name. What nothing here has any more keeps the
        name the track gives it."""
        hub, (kind, _, rest) = self.hub, str(subject).partition(":")
        if kind == "member":
            return (hub.db.members.get(rest) or {}).get("name") or rest
        if kind in hub.KINDS or kind == "view":   # (a view's approval is from before views were records)
            table, col = hub.KINDS.get(kind, ("view_versions", "view_id"))
            row = hub.db[table].find_one({col: rest}, sort=[("version", -1)], fields=["source"])
            name = hub._definition_name(kind, rest, row["source"]) if row else rest
            return (f"The {name.removeprefix('The ')} {'record type' if kind == 'type' else kind}"
                    + (f", version {version}" if version else ""))
        if kind == "policy":
            of, _, key = rest.partition(":")
            row = hub.db.policy_changes.get(f"{of}|{key}@{version}")
            try:
                return str(hub.policy_words(row)["title"])
            except (HubError, KeyError, TypeError):   # what it changed is gone since: the kind of change it was
                return f"A change to the {policy.KINDS.get(of, of)}"
        if kind == "mcp":
            return f"Who may connect to the {next((s['name'] for s in mcp.servers(hub) if s['id'] == rest), rest)} MCP server"
        if kind in ("module", "connector"):
            return f"The {rest.replace('-', ' ')} {kind}"
        if (rt := hub.record_type(kind.partition("/")[0])) is not None and "/" in kind:   # a record a power signed into force: by its key, whoever reads this
            key = ((hub.records.read(*kind.split("/", 1)) or {}).get("meta") or {}).get("key")
            return f"The {schema.mid_sentence(rt.label)} {key or ''}".rstrip() + (f", version {version}" if version else "")
        return "The organization's overlay" if kind in ("organization", "practice") else str(subject)

    def _approved_by(self, v: dict, alone: dict[int, str]) -> str:
        """Who approved a version, for a table of versions; ``alone``: those the organization's owner, or whoever held its key, approved
        alone (``Hub.versions_approved_alone``), which say so."""
        if not v.get("approved_by"):
            return ""
        return self.who(v["approved_by"]) + (f" {self.ALONE_BADGES[alone[v["version"]]]}" if v["version"] in alone else "")

    # ------------------------------------------------------------------------------------------ urgent work
    def _overdue(self, it) -> bool:
        """Work still to do past its time, by the hub's clock (as its badge reads it)."""
        due = it.get("due_at")
        if not due or it.get("status") not in ("open", "claimed", "held"):
            return False
        try:
            return datetime.fromisoformat(due.replace("Z", "+00:00")) < self.hub.engine.instant()
        except (ValueError, TypeError):
            return False

    def _is_urgent(self, it) -> bool:
        """Urgent work still to do, or work past its time: what goes first, above everything else."""
        return (it.get("kind") not in ("notice", "hold") and it.get("status") in ("open", "claimed")
                and (it.get("priority") == "urgent" or self._overdue(it)))

    def _urgent(self, me, items: list | None = None, *, named: bool = True, whose: str = "") -> list[dict]:
        """Urgent work among ``items`` (by default this member's inbox), one group per record (else per run): urgent
        or overdue work, and the escalation notices sent to them about work still not done. A notice sent again and
        again about the same work counts up on its row; it is not a row of its own each time. ``whose``: ``"mine"``,
        only work this member may take or has (Your work's Urgent band and the sidebar's count, which so agree);
        ``"others"``, only late work that is not theirs to take (the line under the band); empty, all of it (a record's
        page, which shows the record's urgent work whoever has it). ``named=False``: the rows are not titled (a caller
        that counts them)."""
        eng = self.hub.engine
        reach = self.reach_of(me) if whose else None

        def wanted(w) -> bool:
            if not whose:
                return True
            mine = w["eligible"] if "eligible" in w else eng.eligibility(me, w, reach)[0]
            return mine if whose == "mine" else not mine and (self._overdue(w) or bool(w.get("escalated")))
        items = eng.inbox(me, include_ineligible=True) if items is None else items
        groups: dict = {}
        runs: dict = {}

        def run_of(rid):
            if rid not in runs:
                runs[rid] = eng.run(rid)
            return runs[rid]

        def group(it):
            run = run_of(it["run_id"])
            key = run.get("record") or run["id"]
            if key not in groups:
                groups[key] = {"key": key, "run": run, "title": self.hub.run_title(me, run) if named else "", "work": {},
                               "notices": []}
            return groups[key]

        for it in items:
            if self._is_urgent(it) and wanted(it):
                group(it)["work"][it["id"]] = it
        # the late work of every escalation notice, found in one query for them all (not one for each notice)
        asked = [n for n in items if n["kind"] == "notice" and n["status"] in ("open", "claimed") and n.get("step_id")
                 and not n.get("escalates")]
        pool: dict[tuple, list[dict]] = {}
        if asked:
            for r in self.hub.db.items.find({"run_id": {"$in": list({n["run_id"] for n in asked})},
                                             "kind": {"$in": ["task", "gate"]}, "status": {"$in": ["open", "claimed"]},
                                             "escalated": {"$gt": 0}}):
                pool.setdefault((r["run_id"], r["step_id"]), []).append(eng._item_row(r))
        for n in items:
            if n["kind"] != "notice" or n["status"] not in ("open", "claimed") or not n.get("step_id"):
                continue
            late = [w for w in self._late_work_of(me, n, pool) if wanted(w)]
            if not late:
                continue  # a notice about work since done, not about late work, or not asked for: an ordinary notice
            g = group(n)
            g["notices"].append(n)
            for w in late:
                g["work"].setdefault(w["id"], w)
        out = list(groups.values())
        for g in out:
            g["work"] = sorted(g["work"].values(), key=lambda w: (not self._overdue(w), w.get("due_at") or "~"))
        return sorted(out, key=lambda g: (not any(self._overdue(w) for w in g["work"]),
                                          min((w.get("due_at") or "~") for w in g["work"]) if g["work"] else "~"))

    def _record_urgent(self, me, ref: str, runs: list[dict]) -> list[dict]:
        """The urgent band of one record's page: urgent or overdue work about it that this member may see, whoever
        holds it, and the escalation notices about it sent to this member."""
        eng = self.hub.engine
        open_runs = {r["id"]: r for r in runs if r["status"] == "running"}
        if not open_runs:
            return []
        work = [eng.item(r["_id"]) for r in self.hub.db.items.find(
            {"run_id": {"$in": list(open_runs)}, "status": {"$in": ["open", "claimed"]},
             "kind": {"$in": ["task", "gate"]}}, fields=["_id"])]
        reach = self.hub.reach(me)  # one for the list
        work = [w for w in work if self._is_urgent(w) and self.may_see_item(me, w, open_runs[w["run_id"]], reach)]
        notices = [n for n in eng.inbox(me) if n["kind"] == "notice" and n["run_id"] in open_runs]
        return self._urgent(me, work + notices)

    def _late_work_of(self, me, notice, pool: dict | None = None) -> list[dict]:
        """The late work an escalation notice is about (open, at the notice's step of its run), that this member
        may see; none for any other notice. ``pool``: the late work of many notices already read, by (run, step)."""
        if notice["kind"] != "notice" or not (notice.get("step_id") or notice.get("escalates")):
            return []
        eng = self.hub.engine
        if pool is not None and not notice.get("escalates"):
            late = pool.get((notice["run_id"], notice["step_id"]))
            if not late:
                return []   # nothing late at its step: an ordinary notice (the run is not read for it)
            run = eng.run(notice["run_id"])
            return [w for w in late if self.may_see_item(me, w, run)]
        run = eng.run(notice["run_id"])
        if notice.get("escalates"):  # the notice names the late work
            w = self.hub.db.items.get(notice["escalates"])
            late = [eng.item(notice["escalates"])] if w and w["status"] in ("open", "claimed") else []
            return [w for w in late if self.may_see_item(me, w, run)]
        late = [eng.item(r["_id"]) for r in self.hub.db.items.find(
            {"run_id": notice["run_id"], "step_id": notice["step_id"], "kind": {"$in": ["task", "gate"]},
             "status": {"$in": ["open", "claimed"]}, "escalated": {"$gt": 0}}, fields=["_id"])]
        return [w for w in late if self.may_see_item(me, w, run)]

    def _urgent_value(self, me, run, *, own: bool = True) -> str:
        """What the work is about besides its record: the records its start named (a result, a referral), each
        named the way this member may see it. ``own``: and the record the work walks, when its title does not name
        it already."""
        vals = Viewer(self.hub, me).input_told(run)[0]
        subject = run.get("subject") or run.get("record")
        named = ([run["record"]] if own and run.get("record") and run["record"] != subject else []) + [
            v for v in vals.values() if isinstance(v, str) and v not in (subject, run.get("record"))]
        reach = self.reach_of(me)
        refs = [self._ref_html(me, v) for v in named if self.hub.ref_told(me, v, reach)]  # one that is not theirs is not named, nor its kind
        return " · ".join(r for r in refs if r)

    def _urgent_band(self, me, groups: list[dict], *, here: str = "/", records=(), given=(), about: str | None = None) -> str:
        """The Urgent band: a row per record, with what it is about, how late, who holds it, and the way in; then
        the overdue records ``me`` is the assignee of (``given``: ``given_work``) and records left
        waiting with no work on them (``records``: type, record, state words). On the page of the record ``about`` names, a
        row says the work alone, not that record's name again."""
        if not groups and not records and not given:
            return ""

        def of_record(rt, r, badge):
            href = e(self.record_href(f"{rt.id}/{r['id']}"))
            return (f'<li class="u-row"><div class="u-head"><b>{e(rt.label)}</b> {badge} <span class="u-value"><a href="{href}">'
                    f'{e(self.hub.title(r))}</a></span><span class="u-go"><a class="btn primary" href="{href}">Open</a></span>'
                    f'</div></li>')
        rows = self._urgent_rows(me, groups, here=here, about=about)
        rows += [of_record(g["rt"], g["rec"], self._urgency(g["work"])) for g in given]
        busy = {g["run"].get("record") for g in groups} | {v for g in groups for v in ((g["run"].get("ctx") or {}).get("input") or {}).values() if isinstance(v, str)}
        for rt, r, state in records:
            ref = f"{rt.id}/{r['id']}"
            if ref in busy:
                continue
            rows.append(of_record(rt, r, f'<span class="badge overdue">{e(state)}</span>'))
        return (f'<section class="urgent-band" aria-labelledby="urgent-h"><h2 id="urgent-h">Urgent '
                f'<span class="badge urgent">{len(rows)}</span></h2><ul class="plain">{"".join(rows)}</ul></section>')

    def _late_line(self, me, groups: list[dict]) -> str:
        """One plain line under the Urgent band: how much late work this member may see is with others, and with whom.
        It opens to the same rows as the band's, so whoever may take it over still does so there."""
        work = {w["id"]: w for g in groups for w in g["work"]}
        if not work:
            return ""
        held = [holder(w) for w in work.values()]
        names = list(dict.fromkeys(n for h in held if (n := self.member_name(h["member"]) or self._agent_of_role(h["role"])
                                                       or self._holder_role(h["role"]))))
        more = f" and {len(names) - 3} more" if len(names) > 3 else ""
        with_ = f', with {", ".join(names[:3])}{more}' if names else ""
        return (f'<details class="section late-line"><summary>Late in your groups: {len(work)}{e(with_)}</summary>'
                f'<ul class="plain">{"".join(self._urgent_rows(me, groups))}</ul></details>')

    def _urgent_rows(self, me, groups: list[dict], *, here: str = "/", about: str | None = None) -> list[str]:
        """The rows of ``_urgent``'s groups, as the band and the line under it list them."""
        eng = self.hub.engine
        rows = []
        for g in groups:
            run = g["run"]
            on_its_page = bool(about) and about in (run.get("subject"), run.get("record"))
            own = run.get("record") or ""
            # the row's title names the record the work walks (``Hub.run_title``): it opens that record, and the row
            # does not name it again beside it
            named = "/" in own and not on_its_page
            value = self._urgent_value(me, run, own=not named and own != about)
            # overdue work in someone else's hands this member may take from the escalation notice: one click, as on
            # the notice's own page (the work opens, theirs)
            from_notice = {}
            for n in g["notices"]:
                x = eng.escalated_item(me, n)
                if x and eng.holder(x):
                    from_notice.setdefault(x["id"], n["id"])
            asks = []
            for w in g["work"]:
                if w["id"] in from_notice:
                    go = (f'<form method="post" action="/items/{e(from_notice[w["id"]])}/take-over" class="inline">'
                          f'<button class="danger">Take it over</button></form>')
                elif eng.may_take_over(me, w):
                    go = f'<a class="btn danger" href="{e(self.item_href(w, run, tail="take-over"))}">Take it over</a>'
                elif w["status"] == "open" and eng.eligibility(me, w)[0]:
                    go = f'<a class="btn primary" href="{e(self.item_href(w, run))}">Do it now</a>'
                else:
                    go = f'<a class="btn secondary" href="{e(self.item_href(w, run))}">Open</a>'
                asks.append(f'<div class="u-work"><span class="key">{self._key(w["id"])}</span> '
                            f'<a href="{e(self.item_href(w, run))}">{e(w.get("step_title") or w["title"])}</a>'
                            f'{self._urgency(w)} <span class="muted">·</span> {self.holder_html(w, avatar=False, mark=not about)}'
                            f'<span class="u-go">{go}</span></div>')
            count = sum(int(n.get("repeats") or 1) for n in g["notices"])  # one notice counts its repeats
            told = (f' <span class="badge overdue" title="Escalation notices sent to you about this">Escalated '
                    f'{count}×</span>' if count else "")
            ack = ""
            if g["notices"]:
                ids = "".join(f'<input type="hidden" name="id" value="{e(n["id"])}">' for n in g["notices"])
                ack = (f'<form method="post" action="/notices/ack" class="inline">{ids}<input type="hidden" '
                       f'name="_back" value="{e(here)}"><button class="subtle">Dismiss '
                       f'{"notice" if len(g["notices"]) == 1 else "the notices"}</button></form>')
            title = (str(run.get("title") or "").split(": ", 1)[0] or g["title"]) if on_its_page else g["title"]
            head = f'<a href="{e(self.record_href(own))}">{e(title)}</a>' if named else e(title)
            rows.append(f'<li class="u-row"><div class="u-head"><b>{head}</b>{told}'
                        f'{f" <span class=u-value>{value}</span>" if value else ""}{ack}</div>{"".join(asks)}</li>')
        return rows

    def post_notices_ack(self, req):
        """Dismiss several notices at once (an Urgent row's escalations): each one this member may acknowledge."""
        me, eng = req["me"], self.hub.engine
        f = self.form(req)
        ids = f.get("id") or []
        for nid in [ids] if isinstance(ids, str) else ids:
            try:
                eng.acknowledge(me, str(nid))
            except (Denied, Invalid, NotFound):
                continue  # acknowledged already, or not this member's: the others still go
        raise Redirect(self.safe_back(f.get("_back")) or "/")

    def inbox_html(self, me, items: list[dict] | None = None) -> str:
        """The lists of Your work: what is urgent, waits for an approval, is in progress, ready or only told, and what the member
        may not take. They keep themselves current while an agent or an automation has work in them (``page_inbox_now``).
        ``items``: their work (``Engine.inbox``), when the page has read it already."""
        items = self.hub.engine.inbox(me, include_ineligible=True) if items is None else items
        mine = [i for i in items if i["eligible"]]
        notices = [i for i in mine if i["kind"] == "notice"]
        holds = [i for i in mine if i["kind"] == "hold"]
        reach = self.hub.reach(me)
        self.hub.prefetch_run_versions(self.hub.records.read_many([i["record"] for i in items if i.get("record")]).values())   # for each row's status
        doing = [i for i in mine if self._under_way_with(me, i, reach)]
        ready = [i for i in mine if i["kind"] not in ("notice", "hold") and i["id"] not in {d["id"] for d in doing}]
        other = [i for i in items if not i["eligible"]]
        given = self.given_work(me, mine)   # the records that are with them and no work above is about
        given_doing = [g for g in given if g["under_way"]]
        given_ready = [g for g in given if not g["under_way"]]
        urgent = self._urgent(me, items, whose="mine")
        folded = {n["id"] for g in urgent for n in g["notices"]}
        notices = [n for n in notices if n["id"] not in folded]
        waiting = self.hub.waiting_approvals(me)
        if waiting:   # a change waiting for approval is in its own section: the notice that said so is not listed again
            notices = [n for n in notices if not (n.get("output") or {}).get("waits") or n["output"].get("member") == me["id"]]
        offer = "" if mine or given or waiting or urgent else self.lesson_offer(me)
        parts = [offer, self._urgent_band(me, urgent, given=[g for g in given if g["late"]]),
                 self._late_line(me, self._urgent(me, items, whose="others"))]
        if holds:
            parts.append(f'<h2>Waiting for your approval ({len(holds)})</h2>'
                         f'<p class="muted">High-risk work by agents you own. Nothing happens until you decide.</p>'
                         + self._item_rows(holds, me=me))
        parts.append(self._approvals_section(me, waiting))
        parts.append(self.asks_of_mine(me))
        parts.append(f'<h2>In progress with you ({len(doing) + len(given_doing)})</h2>'
                     f'{self._item_rows(doing, me=me, given=given_doing)}')
        parts.append(f'<h2>Ready for you ({len(ready) + len(given_ready)})</h2>'
                     f'{self._item_rows(ready, me=me, given=given_ready)}')
        parts.append(f'<h2>Notices ({len(notices)})</h2>{self._item_rows(notices, me=me)}')
        if other:
            parts.append(f'<details class="section"><summary><b>Work for your groups that you cannot take ({len(other)})</b>'
                         f'</summary>{self._item_rows(other, True, me)}</details>')
        lists = "".join(parts)
        return f'<section id="your-work" aria-label="Your work"{live_attrs(lists, "/your-work/now")}>{lists}</section>'

    def page_first(self, req):
        """The first page: Your work, or Setup for whoever sets the organization up while there is nothing else in it and no
        change waits for their approval (what the owner may approve alone among them)."""
        if self.hub.setup_type() is not None and self._sets_up(req["me"]) and not self._has_own() and not self._approves_something(req["me"]):
            raise Redirect(f"/records/{SETUP_REF}")
        return self.page_inbox(req)

    def _approves_something(self, me) -> bool:
        return bool(self.hub.waiting_approvals(me) or self.hub.waiting_approvals(me, alone=True))

    def page_inbox(self, req):
        me = req["me"]
        items = self.hub.engine.inbox(me, include_ineligible=True)
        given = self.given_work(me, [i for i in items if i["eligible"]])
        parts = [self._modules_stopped_band(me), self._get_set_up(me), self.inbox_html(me, items),
                 self._home_records(me, listed=[r for g in given for r in (g["ref"], *(x for x, _ in g["parts"]))])]
        sponsored = [m for m in self.hub.members() if m["sponsor"] == me["id"]]
        if sponsored:
            rows = "".join(f'<tr><td>{self.who(m["id"])}</td><td>{e(self._role_words(m["roles"]))}</td>'
                           f'<td>max risk {e(m["profile"].get("max_risk", "low"))}</td>'
                           f'<td><span class="loz {"done" if m["status"] == "active" else "bad"}">{e(m["status"])}</span></td>'
                           f'</tr>' for m in sponsored)
            parts.append(f'<h2>Agents you own</h2><p class="muted">You answer for what they do, and you can switch '
                         f'them off from their page.</p><table class="list">{rows}</table>')
        return self.layout(req, "Your work", "".join(parts), above=self.work_row(me),
                           actions='<a class="btn secondary" href="/board?who=mine">Your board</a>' if self._has_own() else "")

    HOME_RECORDS = 12  # the records Home lists as the member's own, and 8 more it lists as recent
    HOME_SCAN = 200    # the records of one type it looks through to find them (parts are folded into what they are in first)

    @staticmethod
    def _naming(me: dict, rt, paths: list[str], flows) -> dict:
        """A database condition (``Hub.search_records``'s ``match``): the record names ``me`` in one of the member fields at
        ``paths`` (alone, or among a list), and is not in a final state."""
        who = {"$literal": [me["id"], f"member:{me['id']}"]}
        named = []
        for path in paths:
            named.append({"$let": {"vars": {"v": vq._walk("$data", path, index=False)}, "in": {"$cond": [
                {"$isArray": "$$v"}, {"$gt": [{"$size": {"$setIntersection": ["$$v", who]}}, 0]},
                {"$in": ["$$v", who]}]}}})
        cond = {"$or": named}
        finals = [k for k, _, own, st in flows.options([rt]) if own.is_final(st)] if rt.lifecycle else []
        if finals:
            cond = {"$and": [cond, {"$not": [{"$in": [flows.expression(vq._walk("$data", rt.lifecycle["path"], index=False)),
                                                       {"$literal": finals}]}]}]}
        return cond

    def _where_loz(self, me, ref: str, rec: dict, rt, st) -> str:
        """Where a record is, as Home's rows say it: the stop its own work keeps or ended at, after its status
        (``stop_lozenges``, as its page says it), else its status."""
        got = self.stop_lozenges(me, [{**rec, "resourceType": ref.split("/", 1)[0], "id": ref.split("/", 1)[1]}]).get(ref)
        return got or (self._state_loz(st, rt) if st is not None else "")

    def _home_records(self, me, listed=()) -> str:
        """The records the member leads (named in the type's keeper field, or one its ``followers`` name them in) or
        follows (asked to, or by commenting), whatever state they wait in, and the ones they opened lately, each with
        where it stands: where a person starts who has no work of their own to do today. Only what they may read, and none of ``listed`` (the
        references of the records the page lists above as theirs to do).

        A record that is part of one the member leads (owned by it, however many records between) is not listed on its
        own: the line of the one it is part of says so, "You lead it, and 15 documents in it", so a package a person
        leads is not lost among the parts of it that they also lead. A part of something they do not lead is listed as
        before, and so is any record they lead that is part of nothing."""
        hub = self.hub
        mine, seen = [], set(listed)
        followed = {r["ref"] for r in hub.db.follows.find({"member": me["id"]}) if r.get("how") != "off"}
        off = {r["ref"] for r in hub.db.follows.find({"member": me["id"], "how": "off"})}

        def row(ref, rt, rec, how, redacted=False):  # (``rec`` is read once: it names the link too)
            rt = hub.record_type(rec.get("resourceType") or "") or rt  # the record's own type, not the base it is found by
            st = schema.first(rec, rt.lifecycle["path"]) if rt.lifecycle else None
            if ref in seen:
                return
            seen.add(ref)
            mine.append({"ref": ref, "rt": rt, "rec": rec, "how": how, "st": st, "redacted": redacted})

        for tid, rt in sorted(hub.record_types().items()):
            keeper = rt.base_field("keeper")
            paths = ([keeper["path"]] if keeper and keeper["type"] == "member" else []) + list(rt.followers or [])
            if not paths or not self._may_read(me, tid):
                continue
            try:  # the records that name them, asked of the database: a type with many records cannot hide theirs
                recs = hub.search_records(me, tid, limit=self.HOME_SCAN, match=self._naming(me, rt, paths, state_keys.of(hub, me, rt))) \
                    if not any("*" in x for x in paths) else hub.search_records(me, tid, limit=200)
            except HubError:
                continue
            for rec in recs:
                ref = f"{rec.get('resourceType') or tid}/{rec['id']}"
                if rt.lifecycle and rt.is_final(schema.first(rec, rt.lifecycle["path"])):
                    continue
                def named(path):  # the members a field of the record names
                    return {str(v).removeprefix("member:") for got in schema.get(rec, path)
                            for v in (got if isinstance(got, list) else [got]) if isinstance(v, str)}
                if keeper and keeper["type"] == "member" and me["id"] in named(keeper["path"]):
                    row(ref, rt, rec, "You lead it", redacted=True)
                elif ref in followed or (ref not in off and any(me["id"] in named(x) for x in rt.followers or [])):
                    row(ref, rt, rec, "You follow it", redacted=True)
        for ref in sorted(followed - seen):  # followed by asking (or by commenting), in a type that names no follower
            rtype, _, rid = ref.partition("/")
            rt = hub.record_type(rtype)
            if len(mine) >= self.HOME_SCAN or rt is None or not self._may_read(me, rtype) \
                    or self.reach_of(me).keeps_from(ref):
                continue
            rec = hub.records.read(rtype, rid)
            if rec and not (rt.lifecycle and rt.is_final(schema.first(rec, rt.lifecycle["path"]))):
                row(ref, rt, rec, "You follow it")
        led = "".join(self._home_lines(me, mine))
        recent, tried = [], 0
        for ev in hub.db.events.find({"actor": me["id"], "action": "record.viewed"}, sort=[("seq", -1)], limit=80):
            ref = ev.get("subject") or ""
            tried += 1
            if ref in seen or "/" not in ref or len(recent) >= 8:
                continue
            rtype, _, rid = ref.partition("/")
            rt = hub.record_type(rtype)
            if rt is None or not self._may_read(me, rtype) or rtype in hub.member_types():
                continue
            rec = hub.records.read(rtype, rid)
            link = self._ref_html(me, ref, rec) if rec and not self.reach_of(me).keeps_from(ref) else None
            if not link:
                continue
            seen.add(ref)
            st = schema.first(rec, rt.lifecycle["path"]) if rt.lifecycle else None
            recent.append(f'<tr><td>{link}</td><td>{e(rt.label)}</td><td>{self._where_loz(me, ref, rec, rt, st)}'
                          f'</td><td class="muted">{self._at(ev["at"])}</td></tr>')
        out = ""
        if led:
            out += (f'<section class="home-records" aria-labelledby="home-led"><h2 id="home-led">Records you lead or follow'
                    f'</h2><table class="list"><tr><th>Record</th><th>Type</th><th>Where it is</th><th></th></tr>{led}'
                    f'</table></section>')
        if recent:
            out += (f'<section class="home-recent" aria-labelledby="home-recent"><h2 id="home-recent">Recent</h2>'
                    f'<table class="list"><tr><th>Record</th><th>Type</th><th>Where it is</th><th>Opened</th></tr>'
                    f'{"".join(recent)}</table></section>')
        return out

    def _home_lines(self, me, mine: list[dict]) -> list[str]:
        """The table rows of Home's records the member leads or follows (``mine``: each ref, type, record, how and
        state), the parts of a record they lead folded into its line, and no more than ``HOME_RECORDS`` of them."""
        hub = self.hub
        led = {c["ref"] for c in mine if c["how"] == "You lead it"}
        above: dict[str, str | None] = {}   # a record's owner, read once for all the parts of it

        def into(c):  # the nearest record they lead that this one is part of, else None
            owner, seen = hub.direct_owner(c["rec"], c["rt"]), set()
            while owner and owner not in seen and len(seen) < MAX_OWNER_DEPTH:
                if owner in led:
                    return owner
                seen.add(owner)
                if owner not in above:
                    kind, _, rid = owner.partition("/")
                    above[owner] = hub.direct_owner(hub.records.read(kind, rid))
                owner = above[owner]
            return None

        parts: dict[str, list[dict]] = {}
        shown = []
        for c in mine:
            whole = into(c)
            (parts.setdefault(whole, []) if whole else shown).append(c)
        rows = []
        for c in shown:
            if len(rows) >= self.HOME_RECORDS:
                break
            link = self._ref_html(me, c["ref"], c["rec"], redacted=c["redacted"])
            if not link:
                continue
            how, rt = c["how"], c["rt"]
            if c["ref"] in parts:
                how += f", and {parts_words([x['rt'] for x in parts[c['ref']]])} in it"
            rows.append(f'<tr><td>{link}</td><td>{e(rt.label)}</td><td>{self._where_loz(me, c["ref"], c["rec"], rt, c["st"])}'
                        f'</td><td class="muted">{how}</td></tr>')
        return rows

    def _sets_up(self, me) -> bool:
        """Whether the member may set the organization up: a policy owner, or whoever manages its members."""
        return bool(me) and (self.hub.is_policy_owner(me) or self.hub.can(me, "member_admin", "organization:main"))

    def _modules_added(self) -> bool:
        """Whether a module is installed beside those every organization has."""
        return bool(set(self.hub.installed_modules()) - set(packmod.base_requires()))

    def next_steps(self, me) -> str:
        """What to do next, on Setup's page, for whoever sets up an organization that started with nothing: a module, people, a first space.
        A step goes once it is done, and the card with the last one."""
        hub = self.hub
        if not self._sets_up(me) or hub.pack is None or hub.pack.requires_by:
            return ""
        spaces = hub.space_types()
        steps = []
        if not self._modules_added():
            steps.append('<li><a href="/modules">Add a module</a>: what the organization works with, such as tasks or documents.</li>')
        if len([m for m in hub.members("person") if m["status"] == "active"]) < 2:
            steps.append(f'<li><a href="{"/team" if self.signed_in_by else "/team/new?kind=person"}">Add people</a>'
                         f'{": whoever signs in is added, and you say here which groups they are in" if self.signed_in_by else " and say which groups they are in"}.</li>')
        makes = next((t for t in spaces if self._may_create(me, t)), None)
        if makes and not hub.db.records.find({"type": {"$in": spaces}, "data.meta.deleted": None}, fields=["_id"], limit=1):
            steps.append(f'<li><a href="/records/{e(makes)}/new">Make a first {e(self._lower(hub.record_type(makes).label))}</a>: '
                         f'{e(schema.mid_sentence(hub.record_type(makes).summary))}</li>')
        return ('<section class="card get-set-up" aria-labelledby="next-h"><h2 id="next-h">What to do next</h2>'
                f'<ul class="plain">{"".join(steps)}</ul></section>') if steps else ""

    def _get_set_up(self, me) -> str:
        """A card for a new organization (one person, no records, no work): where to start. Shown to whoever may set the
        organization up, and gone once anyone has made a record or started work."""
        hub = self.hub
        if not self._sets_up(me) or not self._has_own():   # (while it is Setup alone, Setup says what to do next)
            return ""
        novas = "|".join([GROUP_TYPE, *hub.member_types(), *hub.types_ruled_by_setup()])   # setting it up is not using it, nor is what Nova itself made there
        if (len([m for m in hub.members("person") if m["status"] == "active"]) > 1 or hub.db.runs.count({})
                or hub.db.events.count({"action": "record.created", "actor": {"$ne": "hub"}, "subject": {"$not": {"$regex": f"^({novas})/"}}})):
            return ""
        return ('<section class="card get-set-up" aria-labelledby="set-up-h"><h2 id="set-up-h">Get set up</h2>'
                '<p>This organization is new. Start here:</p><ul class="plain">'
                '<li><a href="/team/new?kind=person">Add your people</a> and put each in the groups they work in.</li>'
                '<li><a href="/settings/organization">Check the organization\'s settings</a>: its name, time zone and who may approve changes.</li>'
                '<li><a href="/workflows">Look at the workflows it runs</a>, or <a href="/start">start some work</a>.</li>'
                '</ul></section>')

    # ------------------------------------------------------------------------------------------ board
    def _chip(self, query: dict, key: str, value: str, label: str) -> str:
        q = {**query, key: value}
        q = {k: v for k, v in q.items() if v}
        on = (query.get(key) or "") == value
        return f'<a class="chip{" on" if on else ""}" href="?{e(urllib.parse.urlencode(q))}">{e(label)}</a>'

    def board_html(self, req) -> str:
        """The board's lanes and columns, filtered as the address asks, which keep themselves current while an agent or an
        automation has work on them (``page_board_now``)."""
        me, eng, q = req["me"], self.hub.engine, req["query"]
        who, group = q.get("who", ""), q.get("group", "")
        viewer = Viewer(self.hub, me)
        reach = viewer.reach()  # one for the board: each scope is read once, not once per card
        items = [i for i in eng.queue(req["me"]) if i["kind"] != "notice"]
        wid = q.get("workflow", "") if group == "step" else ""
        flt = {"run_id": {"$in": [r["_id"] for r in self.hub.db.runs.find({"workflow_id": wid}, fields=["_id"],
                                                                           sort=RUNS_NEWEST, limit=500)]}} \
            if wid else {}
        if wid:
            items = [i for i in items if i["run_id"] in flt["run_id"]["$in"]]
        done_rows = self.hub.db.items.find({**flt, "status": "done", "kind": {"$in": ["task", "gate"]}},
                                           sort=[("updated_at", -1), ("n", -1)], limit=12, fields=["id"])
        # a run's item between people's steps (an automation running, a wait waiting): seen, in no one's to-do
        done_rows += self.hub.db.items.find({**flt, "status": "waiting", "resting": {"$ne": True}},
                                            sort=[("updated_at", -1), ("n", -1)], limit=24,
                                            fields=["id"])
        runs: dict = {}

        def run_of(rid):
            if rid not in runs:
                runs[rid] = eng.run(rid)
            return runs[rid]

        eng.notes_ahead([x for x in self.hub.db.items.prefetch(r["id"] for r in done_rows) or () if x])
        for r in done_rows:
            it = eng.item_given(me, eng.item(r["id"]), reach, viewer)
            run = run_of(it["run_id"])
            if reach.keeps_from(run.get("record")) or of_kind_unread(self.hub, me, it, run, reach):
                continue  # work about a record out of reach is not here, and not in the count of what is kept back
            it.update(run_title=self.hub.run_title(req["me"], run, reach), record=self.hub.ref_told(me, run["record"], reach))
            items.append(it)
        # a card links to its item: show only those this member may open, and say how many others there are
        shown = [i for i in items if self.may_see_item(me, i, run_of(i["run_id"]), reach)]
        kept_back, items = len(items) - len(shown), shown
        agents = [m for m in self.hub.members("agent") if m["status"] == "active"]
        agent_ok: dict = {}

        def agent_work(it):
            if it["claimed_by"]:
                try:
                    return self.hub.member(it["claimed_by"])["kind"] == "agent"
                except NotFound:
                    return False
            if it["id"] not in agent_ok:
                agent_ok[it["id"]] = it["kind"] != "hold" and it["status"] != "waiting" and any(eng.eligibility(a, it)[0] for a in agents)
            return agent_ok[it["id"]]

        if who == "mine":
            items = [i for i in items if i["claimed_by"] == me["id"] or (i["status"] == "open" and eng.eligibility(me, i, reach)[0])]
        elif who == "agents":
            items = [i for i in items if agent_work(i)]
        elif who == "people":
            items = [i for i in items if not agent_work(i)]

        def column(it):
            if it["kind"] == "hold" or it["status"] == "waiting":
                return "wait"
            return {"open": "todo", "claimed": "prog", "done": "done"}.get(it["status"], "todo")

        cols = self.BOARD_COLS
        swf = None
        if wid:  # one workflow, a column per step: where each run's item is now
            try:
                swf = self.hub.workflow(wid)[0]
            except (NotFound, KeyError):
                swf = None
        states = ((swf.shape or {}).get("states") or []) if swf is not None else []
        stages = [st for st in states if st.get("work")]
        if stages:  # a workflow of states and edges: a column for each stage with work, named as the strip names it
            at_of = {}  # the stage each item is at: the one its run is at, else the one its step is in
            known, worked = {x["id"] for x in states}, {x["id"] for x in stages}

            def stage_of(it):
                if it["id"] not in at_of:
                    here = run_of(it["run_id"]).get("at")
                    step = swf.step(it["step_id"]) if it.get("step_id") else None
                    own = getattr(step, "at_state", None)
                    own = own if own in known else None
                    at_of[it["id"]] = here if here in worked else own or (here if here in known else None)
                return at_of[it["id"]]
            # an item at a state with no work of its own (a run waiting there) has that state's column, not the first
            held = {stage_of(i) for i in items if i["status"] != "done"}
            stages = [st for st in states if st.get("work") or st["id"] in held]
            cols = [(f"stage-{st['id']}", st.get("label") or st["id"], "") for st in stages] + \
                   [("done", "Done recently", "done")]

            def column(it):  # noqa: F811 - the stage board's columns
                if it["status"] == "done":
                    return "done"
                return f"stage-{stage_of(it)}" if stage_of(it) else f"stage-{stages[0]['id']}"
        elif swf is not None:
            sids = [st.id for st in swf.steps if st.kind in ("task", "gate", "wait")]
            cols = [(f"step-{sid}", swf.step(sid).title, "") for sid in sids] + [("done", "Done recently", "done")]

            def column(it):  # noqa: F811 - the step board's columns
                if it["status"] == "done":
                    return "done"
                return f"step-{it['step_id']}" if it.get("step_id") in sids else f"step-{sids[0]}" if sids else ""
        asked = urllib.parse.urlencode({k: v for k, v in q.items() if k in ("who", "group", "workflow")})
        asked = f"?{asked}" if asked else ""
        back = f"/board{asked}"

        def lane_of(it):
            if self._is_urgent(it):
                return "\x00urgent"  # the first lane
            if group == "workflow":
                return run_of(it["run_id"])["workflow_id"]
            if group == "role":
                return self._role_words(it["role"]) if it["role"] else "(no group)"
            return ""

        lanes: dict = {}
        for it in items:
            lanes.setdefault(lane_of(it), []).append(it)
        titles = {w["workflow"].id: w["workflow"].title for w in self.hub.workflows()} if group == "workflow" else {}
        out = []
        for lane in sorted(lanes, key=lambda k: (k != "\x00urgent", k)):
            its = lanes[lane]
            if lane == "\x00urgent":
                out.append(f'<div class="lane urgent">Urgent <span class="badge urgent">{len(its)}</span>'
                           f'<span class="muted">urgent, or past its time</span></div>')
            elif lane or "\x00urgent" in lanes:
                out.append(f'<div class="lane">{e(titles.get(lane, lane) or "Everything else")} '
                           f'<span class="badge">{len(its)}</span></div>')
            colhtml = []
            for cid, label, cls in cols:
                tiles = [self._tile(i, self._item_moves(me, i), back) for i in its if column(i) == cid]
                colhtml.append(f'<section class="col" data-col="{cid}" aria-label="{e(label)}"><header><span class="col-name">{e(label)}'
                               f'</span><span class="n">{len(tiles)}</span></header>{"".join(tiles)}</section>')
            out.append(f'<div class="board">{"".join(colhtml)}</div>')
        if not items:
            out.append('<div class="empty-state">No work matches these filters. Clear a filter to see more.</div>')
        if kept_back:
            out.append(f'<p class="muted">{kept_back} item{"s" if kept_back != 1 else ""} you may not open '
                       f'{"are" if kept_back != 1 else "is"} not shown.</p>')
        board = "".join(out)
        return f'<section id="board" aria-label="The work"{live_attrs(board, f"/board/now{asked}")}>{board}</section>'

    def page_board(self, req):
        q = req["query"]
        group, wid = q.get("group", ""), q.get("workflow", "")
        wid = wid if group == "step" else ""
        filters = ('<div class="filters"><span class="lbl">Show</span>'
                   + self._chip(q, "who", "", "Everyone") + self._chip(q, "who", "mine", "Only my work")
                   + self._chip(q, "who", "agents", "Agents") + self._chip(q, "who", "people", "People")
                   + '<span class="gap"></span><span class="lbl">Group by</span>'
                   + self._chip(q, "group", "", "None") + self._chip(q, "group", "workflow", "Workflow")
                   + self._chip(q, "group", "role", "Group") + "</div>")
        flows = [w["workflow"] for w in self.hub.workflows()]
        if flows:  # one workflow on a column per stage
            opts = "".join(f'<option value="{e(w.id)}"{" selected" if w.id == wid else ""}>{e(w.title)}</option>'
                           for w in flows)
            filters += (f'<form method="get" action="/board" class="filters"><input type="hidden" name="group" '
                        f'value="step"><label>One workflow, by stage <select name="workflow">{opts}</select></label>'
                        f'<button class="secondary">Show</button></form>')
        row = self.work_row(req["me"], "/board")
        return self.layout(req, "Board", filters + self._board_legend() + self.board_html(req), above=row,
                           crumbs=[] if row else [("/", "Organization"), ("", "Board")])

    BOARD_COLS = [("todo", "To do", ""), ("prog", "In progress", "prog"), ("wait", "Waiting", "wait"),
                  ("done", "Done recently", "done")]

    OPEN_MARKS = ("queued", "running", "no-worker", "passed", "failed")   # where its status says already that it is done

    def _tile(self, it, moves: dict | None = None, back: str = "/board") -> str:
        flag = ('<span class="badge person" title="No agent may take this">a person must do this</span>'
                if it["persons_only"] else "")
        note = f'<div class="why">{e(it["note"])}</div>' if it.get("note") and it["status"] != "done" else ""
        urgent = " urgent" if it.get("priority") == "urgent" else ""
        now = it.get("waiting") if it["status"] == "waiting" else it.get("step_title")
        about = it.get("run_title", "") if it.get("run_title", "") != it["title"] else ""
        inner = (f'<div class="t">{e(it["title"])}{self._urgency(it)}</div>'
                 f'<div class="about">{e(" · ".join(x for x in (now, about) if x))}</div>{note}<div class="foot">{self._ki(it["kind"])}'
                 f'<span class="key">{self._key(it["id"])}</span>{flag}{self.work_mark(it, compact=True, only=self.OPEN_MARKS)}{self.holder_avatar(it)}</div>')
        return self.board_card(inner, self.item_href(it), urgent, it["id"], it["title"], moves or {},
                               "/board/move", {"item": it["id"], "_back": back})

    def _item_moves(self, me, it) -> dict:
        """Where a work item's card may go on the board, by the item page's own buttons: Assign to me (to In
        progress), Give it back (to To do), and its form (to Done, which asks for what the step needs)."""
        if it["kind"] not in ("task", "gate") or it["status"] not in ("open", "claimed"):
            return {}
        if it["status"] == "claimed" and it["claimed_by"] != me["id"]:
            return {}
        if not self.hub.engine.eligibility(me, it)[0]:
            return {}
        screen = {"how": "screen", "href": f"/items/{it['id']}", "label": "Done…"}
        if it["status"] == "open":
            return {"prog": {"how": "post", "label": "In progress"}, "done": screen}
        return {"todo": {"how": "post", "label": "To do"}, "done": screen}

    @staticmethod
    def here(req) -> str:
        q = urllib.parse.urlencode(req["query"])
        return req.get("shown", req["path"]) + (f"?{q}" if q else "")

    @staticmethod
    def safe_back(v) -> str:
        """Where a board's form returns to: a path on this hub, never another site."""
        v = v if isinstance(v, str) else ""
        return v if v.startswith("/") and not v.startswith("//") and not any(c in v for c in "\\\r\n") else ""

    def board_card(self, inner: str, href: str, cls: str, key: str, title: str, moves: dict, action: str,
                   hidden: dict, cols: dict | None = None) -> str:
        """A card on a board. One that may move is dragged to a column it may go to (``data-moves``: each column,
        and whether it moves at once or asks first), or moved with its Move to… list, a plain form without the
        script. The server decides: the card stays where it was until the move is accepted. ``cols``: on a board whose columns
        hold states of several types, the card's own states in each column that it may go to (``data-cols``)."""
        card = f' data-card="{e(key)}"' if key else ""
        if not moves:
            return f'<a class="tile{cls}" href="{e(href)}"{card}>{inner}</a>'
        own = f' data-cols="{e(json.dumps(cols))}"' if cols else ""
        opts = "".join(f'<option value="{e(c)}">{e(m["label"])}</option>' for c, m in moves.items())
        fields = "".join(f'<input type="hidden" name="{e(k)}" value="{e(str(v))}">' for k, v in hidden.items())
        return (f'<div class="tile movable{cls}" data-card="{e(key)}" data-moves="{e(json.dumps(moves, default=decimals.jsonable))}" '
                f'draggable="true"{own}><a class="tile-link" href="{e(href)}" draggable="false">{inner}</a>'
                f'<form method="post" action="{e(action)}" class="move-to">{fields}'
                f'<select name="to" aria-label="Move {e(title)} to" required data-plain><option value="">Move to…</option>'
                f'{opts}</select><button class="secondary">Move</button></form></div>')

    def refused_move(self, req, what: str, exc: Exception, back: str):
        """A move the server would not make: why, in the dialog over the board or the record's page (a page of its own
        without the script)."""
        code = getattr(exc, "status", None) or (403 if isinstance(exc, Denied) else 422)
        body = (f'<div data-modal-body><div class="flash error" role="alert">'
                f'{self.refusal_html(exc, f"{what} was not moved: ")}</div><p><a class="btn secondary" '
                f'href="{e(back)}" data-modal-close>Back</a></p></div>')
        return Rendered(code, self.layout(req, "Not moved", body))

    def post_board_move(self, req):
        """A card moved on the work board: the same engine call as the item page's button, or its form."""
        me, eng = req["me"], self.hub.engine
        f = self.form(req)
        back = self.safe_back(f.get("_back")) or "/board"
        iid, to = str(f.get("item") or ""), f.get("to", "")
        item = eng.item_for(me, iid)
        try:
            if to == "done":
                eng.require_in_reach(me, item)
                ok, why = eng.eligibility(me, item)
                if not ok:
                    raise Denied(why)
                if item["kind"] not in ("task", "gate") or item["status"] not in ("open", "claimed"):
                    raise Invalid("only work still to do is finished")
                raise Redirect(f"/items/{iid}")  # what the step needs is asked on its page
            if to == "prog":
                if item["kind"] == "hold" or item["status"] != "open":
                    raise Invalid("only work still to do is assigned")
                eng.claim(me, iid)
            elif to == "todo":
                eng.release(me, iid, f.get("note", ""))
            else:
                raise Invalid({"wait": "an approval waits for its owner; work is not moved there"}.get(
                    to, "pick a column it may go to"))
        except (Denied, Invalid) as exc:
            if isinstance(exc, Denied):
                exc = Denied(self.holder_refusal(me, eng.item(iid), str(exc)))
            raise self.refused_move(req, eng.item_told(me, item)["title"], exc, back) from None
        raise Redirect(back)

    # ------------------------------------------------------------------------------------------ all work (runs)
    def runs_html(self, req) -> str:
        """The list of All work, with the filters the address has: each piece's step with the mark of what an agent has of it, for a
        step the reader may see. It keeps itself current while one of them does (``page_runs_now``)."""
        q = req["query"]
        status, wid, text = q.get("status") or "running", q.get("workflow", ""), q.get("q", "").lower()
        if status not in ("running", "completed", "cancelled", "any"):
            status = "running"
        # "any" is a value of its own: an empty one is dropped from the query and would read as the default
        runs = self.hub.engine.runs_ahead(self.hub.engine.runs(status=None if status == "any" else status, limit=300, member=req["me"]))
        if wid:
            runs = [r for r in runs if r["workflow_id"] == wid]
        if text:
            runs = [r for r in runs if text in self.hub.run_title(req["me"], r).lower()]
        wfs = {w["workflow"].id: w["workflow"] for w in self.hub.workflows()}
        rows = []
        viewer = Viewer(self.hub, req["me"], self.reach_of(req["me"]))
        # where each run's record is, as its page and the strip say it (``Hub.stage_of``): the one reading
        held = self.hub.records.read_many([r["record"] for r in runs if r.get("record") and "/" in str(r["record"])])
        stage = self.hub.stage_of(req["me"], list(held.values()))
        at_work = [r["item"] for r in runs if r.get("item") and r["status"] == "running"]
        items = dict(zip(at_work, self.hub.db.items.get_many(at_work)))
        for r in runs:
            wf = viewer.workflow_of_run(r["id"])
            shown = viewer.run_steps(wf, r) if wf else {}
            now = [wf.step(sid).title for sid, st in shown.items() if st["state"] == "active"]
            if wf and any(st["state"] == "active" for st in r["steps"].values()) and not now:
                now = ["a step you may not see"]
            if not now and r.get("record") in stage:
                now = [stage[r["record"]]]  # a record's own workflow is at a stage, not at a step
            elif not now and wf and r.get("at") and self.hub.ref_told(req["me"], r.get("record"), viewer.reach()) == r.get("record"):
                here = next((x for x in (wf.shape or {}).get("states") or [] if x["id"] == r["at"]), None)
                now = [(here or {}).get("label") or r["at"]] if here else now
            item = items.get(r.get("item"))
            mark = self.work_mark(item) if item and item["status"] in ("open", "claimed") and self.may_see_item(req["me"], item, r) else ""
            wf = wf or wfs.get(r["workflow_id"])
            walks = comment_workflow().title if self._is_mention(r) else wf.title if wf else r["workflow_id"]
            # Work is done on its record's page (as in Jira): a row opens the record, not the run's steps
            href = self.run_href(r)
            rows.append(f'<tr><td><a href="{e(href)}">{e(self.hub.run_title(req["me"], r, viewer.reach()))}</a></td>'
                        f'<td>{e(walks)}</td>'
                        f'<td>{e(", ".join(now))}{mark and f"<div>{mark}</div>"}</td><td>{self._loz(self.RUN_STATUS, "failed" if r.get("failed") else r["status"])}</td>'
                        f'<td>{self.who(r["started_by"])}</td><td class="muted" style="white-space:nowrap">'
                        f'{self._at(r["updated_at"])}</td></tr>')
        said = (f'<table class="list runs-list"><tr><th>Work</th><th>Workflow</th><th>Now at</th><th>Status</th><th>Started by</th>'
                f'<th>Updated</th></tr>{"".join(rows)}</table>' if rows else
                '<div class="empty-state">No work matches. Change the status or the workflow above to see more.</div>')
        return f'<div id="runs"{live_attrs(said, "/all-work/now?" + urllib.parse.urlencode(q))}>{said}</div>'

    def page_runs(self, req):
        q = req["query"]
        wid, text, status = q.get("workflow", ""), q.get("q", "").lower(), q.get("status") or "running"
        wfs = {w["workflow"].id: w["workflow"] for w in self.hub.workflows()}
        opts = "".join(f'<option value="{e(k)}"{" selected" if k == wid else ""}>{e(w.title)}</option>' for k, w in wfs.items())
        sopts = "".join(f'<option value="{v}"{" selected" if v == status else ""}>{t}</option>'
                        for v, t in (("running", "In progress"), ("completed", "Done"), ("cancelled", "Cancelled"), ("any", "Any status")))
        filt = (f'<form class="filters" method="get" role="search" aria-label="Filter the work">'
                f'<label class="visually-hidden" for="runs-q">Search work</label>'
                f'<input id="runs-q" name="q" value="{e(text)}" placeholder="Search work" '
                f'style="width:auto;margin:0;flex:1;min-width:180px">'
                f'<label class="visually-hidden" for="runs-workflow">Workflow</label>'
                f'<select id="runs-workflow" name="workflow" style="width:auto;margin:0">'
                f'<option value="">Every workflow</option>{opts}</select>'
                f'<label class="visually-hidden" for="runs-status">Status</label>'
                f'<select id="runs-status" name="status" style="width:auto;margin:0">'
                f'{sopts}</select><button class="secondary" style="margin:0">Filter</button></form>')
        row = self.work_row(req["me"], "/runs")
        return self.layout(req, "All work", filt + self.runs_html(req), above=row, crumbs=[] if row else [("/", "Organization"), ("", "All work")],
                           actions='<a class="btn" href="/start">Start work</a>' if self.has_start(req) else "")

    def _start_workflows(self, me, *, first: bool = False) -> list:
        """The workflows the member may start from Start: those about no record, and those that make their record from
        what it is about (``[new_record]``: only while there is such a record the member may read) or from nothing (``start.makes``). Work about a record
        that exists (filling a document in, using a template) is started on that record's own page, where its name makes
        sense, so it is not listed here. ``first``: stop at the first (for whether there is any)."""
        hub, records = self.hub, {}  # per record type: whether the member may read any record, asked once

        def any_of(rtype) -> bool:
            if rtype not in records:
                rt = hub.record_type(rtype)
                records[rtype] = bool(rt and self._may_read(me, rtype) and hub.search_records(me, rtype, limit=1))
            return records[rtype]
        out = []
        for w in hub.workflows():
            wf = w["workflow"]
            if wf.record and not (wf.new_record or wf.makes):  # about a record that is there: started on its page
                continue
            if not hub.start_offered(me, wf):
                continue
            if wf.record and not wf.makes and not any(any_of(t) for t in hub.engine.start_on(wf)):
                continue
            if wf.in_spaces and not space_starts.startable(hub, me, wf):
                continue
            out.append(wf)
            if first:
                break
        return out

    def has_start(self, req) -> bool:
        """Whether Start has anything for this member: a type they may add by hand or a workflow they may start from it. The
        top bar shows Start only then. It stops at the first it finds, and is worked out once for a request."""
        me = req.get("me")
        if me is None:
            return False
        if "_has_start" not in req:
            req["_has_start"] = self._can_create_any(me) or bool(self._start_workflows(me, first=True)) or self._sets_up(me) and bool(self.setup_makes(me))
        return req["_has_start"]

    def page_start(self, req):
        me, hub = req["me"], self.hub
        q = req["query"]
        if q.get("workflow"):  # one workflow's start form (the dialog loads it; without the script it is a page)
            return self.page_start_one(req, q["workflow"])
        if q.get("in") == "setup" and (pick := self.setup_pick(me, spaces=True)):   # the "+" beside Setup
            return self.layout(req, "New in Setup", f"<div data-modal-body>{pick}</div>", crumbs=[(f"/records/{SETUP_REF}", "Setup"), ("", "New")])
        cards = [f'<li><a href="/start/{e(wf.id)}" data-modal><b>{e(wf.title)}</b>'
                 f'<span class="muted">{e(" ".join(str(wf.summary).split()))}</span></a></li>'
                 for wf in self._start_workflows(me)]
        create = self._create_pick(me)
        works = self.setup_pick(me, spaces=False) if self._sets_up(me) else ""
        body = ("<div data-modal-body>"
                + (f'<h2 class="pick-head">Create a record</h2><p class="muted">Choose what you are adding; its form '
                   f'opens here.</p>{create}' if create else "")
                + (f'<h2 class="pick-head">Or start a workflow</h2><p class="muted">Each one runs the organization\'s '
                   f'approved workflow.</p><ul class="pick">{"".join(cards)}</ul>' if cards else "")
                + (f'<details{"" if self._has_own() else " open"}><summary>In Setup: how the organization works</summary>{works}</details>' if works else "")
                + ("" if create or cards or works else '<div class="empty-state">There is nothing you may create or start.</div>')
                + "</div>")
        return self.layout(req, "Start work", body, crumbs=[("/", "Organization"), ("", "Start work")])

    def page_start_one(self, req, wid, kept: dict | None = None, error: Exception | None = None, or_attach: str = ""):
        me, hub, q = req["me"], self.hub, req["query"]
        wf = hub.workflow(wid)[0]
        if not hub.can(me, "starter", f"workflow:{wf.id}"):
            raise Denied(f"{me['name']} may not start {wf.title}")
        pick, about = "", ""
        if wf.record and not wf.makes:
            want = q.get("record", "") or (kept or {}).get("_record", "")
            on = hub.engine.start_on(wf)
            fixed = (q.get("record") or (kept or {}).get("_fixed")) and want.split("/", 1)[0] in on \
                and self._may_read(me, want.split("/", 1)[0]) and not hub.kept_from(me, want) \
                and hub.records.read(*want.split("/", 1))
            if fixed:  # opened from the record itself: it is what the work is about, shown, not asked
                about = want
                pick = (f'<input type="hidden" name="_record" value="{e(want)}"><input type="hidden" name="_fixed" '
                        f'value="1"><p class="about">About {self.record_link(want)}</p>')
            else:
                pick = self._input(self._record_field(wf), {"_record": {"reference": want}} if want else None, me)
        kept = kept or {}
        if wf.in_spaces:
            pick += self._space_pick(me, wf, q.get("space") or kept.get("_space") or "")
        here = self._seen(me, about) if about else None  # as this reader sees it: withheld shows and narrows nothing
        inputs = hub.engine.start_inputs(wf, here)  # read from the record

        def given(f):  # what was typed, on the record whose scope a ``same`` input shares (it is the record's own)
            if f.get("same") and here:
                return {**here, **({f["name"]: kept[f["name"]]} if kept.get(f["name"]) else {})}
            return {f["name"]: kept[f["name"]]} if kept.get(f["name"]) else None
        fields = "".join(self._active_ref_input(me, f, about, kept.get(f["name"]))
                         if f["type"] == "reference" and f.get("active") and about else
                         self._input({**self._ref_input(f), "_source": about}, given(f), me) if f["type"] == "reference" else
                         self._field(f, [{"value": c, "label": c} for c in f["choices"]] if f.get("choices") else None,
                                     kept.get(f["name"])) for f in inputs if not f.get("hidden"))
        err = self.duplicate_notice(me, error) if isinstance(error, Duplicate) else \
            f'<div class="flash error" role="alert">{self.refusal_html(error)}</div>' if error else ""
        anyway = ('<button class="secondary" name="_anyway" value="1">Start another anyway</button>'
                  if isinstance(error, Duplicate) and error.allowed else "")
        notes = "".join(f'<div class="flash warning" role="note"><p>{e(n["words"])}</p>'
                        + "".join(f'<p><a href="{e(a)}">{e(w)}</a></p>' for a, w in n["links"]) + "</div>"
                        for n in hub.engine.start_notes(wf, me, about or None))
        body = (f'<div data-modal-body>{err}<p class="muted">{e(self._brief(wf.summary))}</p>{notes}'
                f'<form method="post" action="/start" class="card stack"><input type="hidden" name="_workflow" '
                f'value="{e(wf.id)}">{self._req_note(pick + fields)}{pick}{fields}<div class="filters">'
                f'<button class="primary">Start</button>{anyway}'
                f'<a class="btn secondary" href="{e(self.record_href(about)) if about else "/start"}" data-modal-close>'
                f'Cancel</a>' + ("" if about else '<a class="btn subtle back" href="/start" data-modal>← Back</a>')
                + '</div></form>'
                + (f'<p><a href="{e(or_attach)}" data-modal>Or add one with a completed file</a></p>' if or_attach else "") + '</div>')
        return self.layout(req, wf.title, body, crumbs=[("/", "Organization"), ("/start", "Start work"), ("", wf.title)])

    @staticmethod
    def _brief(text: str, limit: int = 300) -> str:
        """A summary short enough to read above a form: whole sentences up to the limit, else whole words and "…"."""
        text = " ".join(text.split())
        if len(text) <= limit:
            return text
        cut = text[:limit]
        end = cut.rfind(". ")
        return cut[:end + 1] if end > limit // 3 else cut.rsplit(" ", 1)[0] + "…"

    def _record_field(self, wf) -> dict:
        on = self.hub.engine.start_on(wf)  # a workflow that makes its record is started on what it is about
        named = wf.record if wf.record and not getattr(wf, "new_record", None) and wf.record != "*" else None
        rt = self.hub.record_type(on[0] if len(on) == 1 else named or "")  # a type's kinds: the type, by its name
        return {"path": "_record", "name": "_record", "label": rt.label if rt else " or ".join(on), "type": "reference",
                "target": on, "required": True}

    def _active_ref_input(self, me, f: dict, about: str, kept) -> str:
        """A start-form input that takes an active record (``active = true``), for work about a known record: a
        choice of that record's own active ones the member may read, newest first, each by its title (a booking by
        its time and members), the one under way (a booking started and not over) chosen."""
        hub = self.hub
        targets = f.get("target") or []
        opts, now = [], hub.engine.now().isoformat(timespec="minutes")
        for t in hub.concrete([targets] if isinstance(targets, str) else targets):
            rt = hub.record_type(t)
            if not rt or not self._may_read(me, t):
                continue
            for rec in hub.records.search(t, limit=None, **hub._reach_arg(me, [t])):
                if hub.subject_of(rec) != about or not schema.is_active(rt, rec):
                    continue
                label, key, under_way = self.hub.title(hub.face_of(me, rec)), "", False
                if rt.is_a("Booking"):
                    seen = schema.project(rt, rec, hub.member_types())
                    if seen.get("cancelled"):
                        continue
                    key = str(seen.get("start") or "")
                    who = ", ".join(self.member_name(m) for m in seen.get("with") or [])
                    try:
                        when = datetime.fromisoformat(key[:16]).strftime("%a %b %d, %H:%M")
                    except ValueError:
                        when = key
                    label = " · ".join(x for x in (when, who) if x)
                    state = schema.first(rec, rt.lifecycle["path"]) if rt.lifecycle else None
                    under_way = bool(state and state != rt.lifecycle.get("initial")) or \
                        key[:16] <= now < str(seen.get("end") or "~")[:16]
                opts.append((key, f"{t}/{rec['id']}", label, under_way))
        opts.sort(key=lambda o: o[0], reverse=True)
        chosen = kept or next((o[1] for o in opts if o[3]), "")
        req = " required" if f.get("required") else ""
        none = "" if f.get("required") else '<option value="">None</option>'
        body = "".join(f'<option value="{e(o[1])}"{" selected" if o[1] == chosen else ""}>{e(o[2])}</option>'
                       for o in opts)
        helps = f'<small class="help">{e(f["help"])}</small>' if f.get("help") else ""
        return (f'<div class="field"><label>{e(f["label"])}<select name="{e(f["name"])}"{req}>{none}{body}</select>'
                f'</label>{helps}</div>')

    @staticmethod
    def _ref_input(f: dict) -> dict:
        """A start-form input naming a record, drawn with the record picker (type-ahead past 300 records)."""
        t = f.get("target") or []
        return {**f, "path": f["name"], "target": [t] if isinstance(t, str) else list(t)}

    def post_start_any(self, req):
        f = self._form_output(self.form(req))
        wid = f.get("_workflow", "")
        self.hub.workflow(wid)  # an unknown workflow is refused as it is, not as a form
        try:
            self._start_from(req, dict(f))
        except Invalid as exc:  # the start form again, saying why, with what was typed kept
            raise Rendered(409 if isinstance(exc, Duplicate) else 422,
                           self.page_start_one({**req, "query": {}}, wid, kept=f, error=exc)) from None

    def duplicate_notice(self, me, exc) -> str:
        """Why a start was refused as a duplicate (``trigger.one_open_per``): the open item by its key, with a link,
        who holds it and the step it is at (to a member who may see it), and whether another may be started."""
        run = exc.run
        wf = self.hub.workflow_of(run)[0]
        iid = run.get("item")
        item = self.hub.db.items.get(iid) if iid else None
        if item is None or not self.may_see_item(me, item, run):
            what = f"<b>{e(wf.title)} is already open for this.</b> " + (
                f"It is {e(self._key(iid))}; whoever holds it can tell you more." if item else "")
        else:
            role = item.get("role") or ""
            who = (f"held by {e(self.holder_text(item))}" if holder(item)["member"] else
                   f"waiting for {e(self.hub.role(role)['name'])}" if role and self.hub._role_known(role) else
                   "not held by anyone yet")
            at = ""
            if item.get("step_id"):
                try:
                    at = f', at “{e(wf.step(item["step_id"]).title)}”'
                except KeyError:
                    at = ""
            what = (f'<b>{e(wf.title)} is already open for this:</b> <a href="/items/{e(iid)}">'
                    f'{e(self._key(iid))}</a>, {who}{at}. Open it instead of starting another.')
        more = (" If this is a separate request, you can start another anyway." if exc.allowed else "")
        return f'<div class="flash warning" role="alert"><p>{what}{e(more)}</p></div>'

    def _opened_href(self, me, wf, run) -> str | None:
        """Where a person who started the work by hand goes next, when it made or opened a record: that record's page,
        once made and when they may read it. In this order: the record its ``[start]`` ``open`` or ``makes`` names; else, for work about
        no record, the one record the run's actions named in their output (a ``reference``, say), when they named
        exactly one. Else None: ``run_href`` takes them to the record the run is about, or to the run's page."""
        row = self.hub.db.runs.get(run["id"]) or {}
        ctx = row.get("ctx") or {}
        start = (getattr(wf, "shape", None) or {}).get("start") or {}
        sid = start.get("open") or start.get("makes")
        made = schema.ref_of((ctx.get(sid) or {}).get("reference")) if sid else None
        if not made and not (run.get("record") or row.get("record")):
            from ..engine import refs_in
            named = set()
            for step in wf.steps:
                if step.action and isinstance(ctx.get(step.id), dict):
                    named |= refs_in(ctx[step.id])
            made = next(iter(named)) if len(named) == 1 else None
        if made and "/" in made and self._may_read(me, made.split("/", 1)[0]) and self._seen(me, made):
            return self.record_href(made)
        return None

    def _own_form_href(self, me, wf, run) -> str | None:
        """Where a start that asks nothing and leads straight to a form (``Engine.start_opens_form``: the page offered it as
        one click) goes next: that form, the one piece of work it set going for the person who started it, with the record's
        page (or the run's) as where it returns. None when the work is not theirs to open, or it already went on."""
        if not self.hub.engine.start_opens_form(wf):
            return None
        eng = self.hub.engine
        mine = [it for it in self.hub.db.items.find({"run_id": run["id"], "status": {"$in": ["open", "claimed"]}})
                if it.get("kind") == "task" and eng.holder(it) == me["id"] and eng.eligibility(me, it)[0]]
        if len(mine) != 1:
            return None
        back = self.about_href(run)
        return f"/items/{mine[0]['id']}/answer?_back={urllib.parse.quote(back, safe='')}"

    def _space_pick(self, me, wf, want: str) -> str:
        """Which of the spaces that use ``wf`` it is started in: those they may make its record in."""
        offered = space_starts.startable(self.hub, me, wf)
        if not offered:
            return '<p class="about">No space that uses it is one you may start it in.</p>'
        opts = "".join(f'<option value="{e(ref)}"{" selected" if ref == want else ""}>{e(self._space_name(me, ref))}</option>' for ref in offered)
        return f'<label>In the space<select name="_space" required><option value=""></option>{opts}</select></label>'

    def _space_name(self, me, ref: str) -> str:
        return self.hub.short_title(self.hub.face_of(me, self.hub.records.read(*ref.split("/", 1))) or {}) or ref

    def clock_words(self, me, wf) -> str:
        """"Starts every Monday at 08:00 in each space that uses it: …", with the spaces the reader may open, the others as a number."""
        mine, others = space_starts.used_in(self.hub, me, wf)
        said = f"Starts {schedule_text(wf.schedule)} in each space that uses it"
        if not mine and not others:
            return f"{said}. No space uses it yet."
        names = [self._space_name(me, ref) for ref in mine]
        if others:
            more = "other " if names else ""
            names.append(f"{others} {more}space{'' if others == 1 else 's'} you may not open")
        return f"{said}: {', '.join(names)}."

    def _start_from(self, req, f: dict):
        wid, rec = f.pop("_workflow", ""), f.pop("_record", "") or None
        f.pop("_fixed", None)
        space = f.pop("_space", "") or None
        anyway = f.pop("_anyway", "") == "1"
        wf, _ = self.hub.workflow(wid)
        for i in wf.inputs:  # a name typed in a picker becomes the record it names (refused if it fits two)
            if i["type"] == "reference" and f.get(i["name"]):
                f[i["name"]] = self._resolve_ref(self._ref_input(i), f[i["name"]])
        if wf.record and rec:
            rec = self._resolve_ref(self._record_field(wf), rec)
        on = self.hub.engine.start_on(wf)
        if wf.record and not wf.makes and not (rec and rec.split("/", 1)[0] in on):
            label = self._record_field(wf)["label"]
            raise Invalid(f"choose {a_an(label.lower())} to start this about")
        run = self.hub.engine.start(req["me"], wid, record=rec, inputs=f, allow_duplicate=anyway, space=space)
        tell = self.tell_the_caller(run["id"], me=req["me"])
        booked = self.booked_confirmation(run["id"])
        if not tell and not booked:
            raise Redirect(self._opened_href(req["me"], wf, run) or self._own_form_href(req["me"], wf, run)
                           or self.run_href(run))
        # what the checks say to tell the caller is the page itself, not a link on a run page that may show nothing
        waiting = self.hub.db.items.find({"run_id": run["id"], "status": {"$in": ["open", "claimed"]}})
        roles = sorted({it.get("role") or "" for it in waiting} - {""})
        names = ", ".join(self.hub.role(r)["name"] for r in roles if self.hub._role_known(r))
        sent = (f'<div class="flash warning" role="status"><p><b>Sent on to {e(names)}.</b> Nothing is booked '
                f'yet.</p></div>' if names and not booked else "")
        body = (f'<div data-modal-body data-modal-stay>{booked}{tell}{sent}<div class="filters"><a class="btn primary" '
                f'href="{e(self.run_href(run))}">{e(self._open_words(run))}</a></div></div>')
        raise Rendered(200, self.layout(req, f"{wf.title}: started", body,
                                        crumbs=[("/start", "Start"), (None, wf.title)]))

    # ------------------------------------------------------------------------------------------ items
    def page_item(self, req, iid, kept: dict | None = None, error: Exception | None = None):
        me, eng = req["me"], self.hub.engine
        item, run = self._item_for(me, iid)
        if item["kind"] == "hold" and holds.shut(self.hub, me, run):   # that it waits, and nothing of what it holds
            held = eng.item(item["output"]["holds"])
            return self.layout(req, "Approval waiting", f'<p>{self.who(held["claimed_by"])} waits for a decision.</p>'
                               f'<div class="error">You cannot decide this: {e(holds.NOT_OPEN)}</div>', crumbs=[("/board", "Board")])
        wf, _ = self.hub.workflow_of(run)
        try:
            step = wf.step(item["step_id"])
        except KeyError:
            step = None
        crumbs = [("/board", "Board"), (self.run_href(run), self.hub.run_title(req["me"], run)), ("", self._key(iid))]
        dl = [("Status", self.item_now_html(item)), ("Assignee", self.holder_html(item)),
              ("Group", e(self._role_words(item["role"]) or "—")),
              ("Type", f'{self._ki(item["kind"])} {e({"gate": "decision", "hold": "approval"}.get(item["kind"], item["kind"]))}')]
        if step and item["kind"] in ("task", "gate"):   # (``step_title``: as they may be told it)
            risk = f'<span class="badge risk-{e(step.risk)}">{e(step.risk)}</span>'
            dl += [("Step", e(item.get("step_title") or step.title)), ("Agent risk", risk),
                   ("Agents", "an agent here may do this" if self.hub.engine.agents_could(step, wf)
                    and not item["persons_only"] else "a person must do this")]
            if step.kind == "gate":
                dl.append(("Decided by", "a person, who signs" if step.signer == "person" else
                           "a person, who signs; or an agent within criteria, whose decision is its attestation, not a signature"))
                if step.unsigned:  # declines: recorded with who decided and why, never signed
                    dl.append(("Not signed", e(", ".join(self.outcome_word(step, o) for o in step.unsigned))))
        rec = ""
        sc = self.subject_cfg(run["record"])
        if run["record"] and self.hub.ref_told(me, run["record"], self.reach_of(me)) is None:   # not even what kind of record
            dl.append(("Record", f'<span class="muted">{e(noticesmod.RECORD)}</span>'))
        elif sc:
            subj = self._may_read(me, run["record"].split("/", 1)[0]) and self.hub.records.read(*run["record"].split("/", 1))
            if subj:  # who it is and how to reach them, not an id
                self.hub.note_view(me, run["record"], how=f"work item {iid}")
                rec = self.subject_link(run["record"], self.hub.title(subj))
                dl.append((sc["label"], rec))
                reach = self.hub.project(subj).get("contact")  # the field its type says holds the Subject's contact
                if reach:
                    dl.append(("Contact", e(str(reach))))
            else:
                rec = self.subject_link(run["record"])
                dl.append((sc["label"], rec))
        elif run["record"]:
            rt = self.hub.record_type(run["record"].split("/")[0])
            rec = (self._ref_html(me, run["record"])
                   or f'<a href="{e(self.record_href(run["record"]))}">{e(run["record"])}</a>')
            dl.append((rt.label if rt else "Record", rec))
        if item["kind"] == "notice" and (where := self._mentioned_in(me, run)):
            dl.append(("Mentioned in", where))
        dl += [("Workflow", self._workflow_html(run, wf)),
               ("Work", f'<a href="{e(self.run_href(run))}">{e(self.hub.run_title(req["me"], run))}</a>'),
               ("Created", self._at(item["created_at"])), ("Updated", self._at(item["updated_at"]))]
        details = ('<aside class="details"><h3>Details</h3><dl>'
                   + "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in dl) + "</dl></aside>")
        note = (f'<div class="note card">{"" if item["note"].startswith("Note from ") else "Note: "}{e(item["note"])}</div>'
                if item.get("note") else "")  # (a move's Note says who wrote it)
        actions = ""
        passed = self._passed_up_html(me, item)
        if passed:  # the card carries the agent's note: the plain note would say it twice
            note = ""
        main = [passed, note, self._pass_strip(me, run), self._blocked_html(item)]
        if error is not None:
            main.insert(0, f'<div class="error" role="alert">{self.refusal_html(error, "That did not go through: ")}'
                           "<p>Nothing was saved. What you typed is kept below.</p></div>")
        # a notice told to this member by name says only what is theirs to know (a review of an emergency access);
        # any other work about a file a directive keeps from them shows the directive's note instead
        withheld = (None if item["kind"] == "notice" and item.get("assignee") == me.get("id")
                    else Viewer(self.hub, me).run_withheld(run))
        if withheld:
            # what the directive keeps from this member: not the request, a draft, a result or a notice's content
            main.append(f'<div class="card withheld"><p><b>{e(withheld)}</b></p><p class="muted">What this is about '
                        f'is not shown to you. In an emergency, open the file with emergency access first (the '
                        f'privacy officer reviews it); otherwise leave it to someone the directive allows.</p>'
                        + (f'<p><a href="{e(self.record_href(run["record"]))}">Open the file</a></p>'
                           if run.get("record") else "") + '</div>')
            if item["kind"] == "notice" and item["status"] not in ("done", "cancelled"):
                actions = (f'<form method="post" action="/items/{iid}/ack" class="inline"><button>Acknowledge'
                           f'</button></form>')
        elif item["status"] == "waiting":
            main.append(f'<div class="card"><p><b>{e(item.get("waiting") or "Waiting for the workflow to go on")}'
                        f'</b></p><p class="muted">Nobody needs to do anything here yet; it comes back to someone '
                        f'when the next step is theirs.</p>'
                        f'{self._wait_records_html(me, run, self._open_wait(run, wf))}</div>')
        elif item["status"] in ("done", "cancelled"):
            out = item["output"] or {}
            ok, missing = (True, [])
            if item["kind"] != "notice":
                viewer = Viewer(self.hub, me)
                ok, missing = viewer.step_visible(wf, item["step_id"])
                if kept_of := viewer.record_kept(run, item["step_id"]):
                    ok, missing = False, kept_of
            shown = self._output_html(out, me, run) if ok else f'<p class="muted">Content needs access to: {e(", ".join(self._class_name(c) for c in missing))}</p>'
            main.append(f'<div class="section"><h2>Result</h2><div class="card">{shown}</div></div>')
        elif item["kind"] == "notice":
            actions = (f'<form method="post" action="/items/{iid}/ack" class="inline"><button>Acknowledge</button></form>')
            if eng.escalated_item(me, item):  # overdue work this member may do: taking it is the first thing to do
                actions = (f'<form method="post" action="/items/{iid}/take-over" class="inline"><button>Take it over'
                           f'</button></form> <form method="post" action="/items/{iid}/ack" class="inline">'
                           f'<button class="secondary">Acknowledge</button></form>')
            else:
                for w in self._late_work_of(me, item):  # an escalation: the way to the late work itself
                    go = ("Take it over" if eng.may_take_over(me, w) else "Open the work")
                    actions = (f'<a class="btn {"danger" if go == "Take it over" else "primary"}" '
                               f'href="/items/{e(w["id"])}{"/take-over" if go == "Take it over" else ""}">{go} '
                               f'({e(self._key(w["id"]))})</a> ' + actions)
            about = (item.get("output") or {}).get("about") or ""
            if about.startswith("outbox:"):
                main.append(self._message_card(me, about.split(":", 1)[1]))
            else:
                main.append(f'<div class="card">{self._output_html(item["output"], me, run) if item.get("output") else ""}'
                            f'<p class="muted">A notice: read it, then acknowledge.</p></div>')
        elif item["kind"] == "hold":
            main.append(self._hold_form(me, item, run, kept))
        else:
            main.append(self._work_form(me, item, iid, step, kept))
            actions = self._item_actions(me, item)
        main.append(self._item_family(me, item, run))
        main.append(self._step_history(me, wf, item))
        events = [ev for ev in self.hub.track.list(run_id=run["id"], limit=500) if ev["subject"] == f"item:{iid}"]
        main.append(f'<div class="section"><h2>Activity</h2>{self._activity(list(reversed(events)), me)}</div>')
        body = f'<div class="issue wide"><div data-modal-body>{"".join(main)}</div>{details}</div>'
        return self.layout(req, item["title"], body, crumbs=crumbs, actions=actions)

    def item_now_html(self, item) -> str:
        """The status of a piece of work on its own page, with the mark of what an agent has of it, which keeps itself current while it
        has (``page_item_now``). What an agent said when it passed it up is in the card on the page."""
        said = f"{self._item_loz(item)}{self._urgency(item)} {self.work_mark(item, why=False, only=self.OPEN_MARKS)}".rstrip()
        return f'<div id="item-now"{live_attrs(said, f"/items/{item["id"]}/now")}>{said}</div>'

    def _passed_up_html(self, me, item) -> str:
        """A card saying an agent passed this work up to people, and why in its own words; empty when none did. Shown to
        whoever may see the item (not only to those who may act on it), on the record page and the item page."""
        before = self.hub.engine._agent_escalation(item) if item.get("persons_only") else None
        if before is None:
            return ""
        name = self.member_name(before["actor"])
        who = f"The {name}" if "agent" in name.lower() else f"{name}, an agent,"
        told = str(((before.get("data") or {}).get("note") or "")).strip()
        may = self.hub.engine.ask_again_refusal(me, item) is None
        how = ("You may do the step yourself, or send it back with “Ask the agent again”." if may else
               "Whoever it reaches may do the step themselves or send it back to the agent.")
        draft = ""
        kept = self.hub.engine.item_given(me, item).get("agent_draft")
        if isinstance(kept, dict) and kept.get("step") == item["step_id"] and isinstance(kept.get("answer"), dict) \
                and self.hub.engine.eligibility(me, item)[0]:  # its draft is for whoever may take the work over
            try:
                labels = {f["name"]: f.get("label") or self.human(f["name"])
                          for f in self.hub.engine.fields_for(self.hub.engine.step_of(item)[2], member=me)}
                labels |= agent_screens.labels(self.hub, self.hub.engine.run(item["run_id"]))
            except Exception:  # noqa: BLE001 - only the words of the fields: the draft is shown with its own names
                labels = {}
            def shown(v) -> str:  # words as the agent wrote them (Markdown) read as text: headings and lists, not their marks
                if isinstance(v, str):
                    return self.markdown_html(v, None, me) if v.strip() else ""
                if isinstance(v, list) and all(isinstance(x, str) for x in v):
                    return "".join(f"<p>{e(x)}</p>" for x in v)
                return e(json.dumps(v, default=str, ensure_ascii=False))
            rows = "".join(f'<tr><th scope="row">{e(labels.get(k) or self.human(k))}</th><td>{shown(v)}</td></tr>'
                           for k, v in kept["answer"].items())
            draft = (f'<details><summary>Its draft, to finish rather than start again</summary><div class="tablewrap">'
                     f'<table><tbody>{rows}</tbody></table></div></details>')
        failed = (self.hub.agent_work_state(item) or {}).get("state") == "failed"
        return (f'<div class="card hand-note passed-up" role="note"><p><b>{e(who)} {"could not do this" if failed else "passed this to people"}'
                f'{":" if told else "."}</b>{" " + e(told) if told else ""}</p>{draft}'
                f'<p class="muted">{how}</p></div>')

    def drawn_for(self, item: dict) -> str:
        """In every form that does something with a step: which step it was drawn for (``Engine.step_mark``). An item walks the steps of
        its run, so a form left open is refused once its step is over (``_already_done``)."""
        return f'<input type="hidden" name="_step" value="{e(self.hub.engine.step_mark(item))}">'

    def _claim_html(self, me, item, back: str = "", *, hint: bool = True) -> str:
        """Assign to me: only on a shared queue, where it tells the others it is taken; Done takes it anyway. ``hint``: with
        those words beside it, else in its tooltip."""
        iid = item["id"]
        if item["status"] != "open" or item["assignee"] == me["id"] or not self.hub.engine.eligibility(me, item)[0]:
            return ""
        hidden = (f'<input type="hidden" name="_back" value="{e(back)}">' if back else "") + self.drawn_for(item)
        said = "Optional: tells the others you are on it. Finishing it assigns it to you anyway."
        return (f'<form method="post" action="/items/{iid}/claim" class="inline">{hidden}'
                + (f'<button class="secondary" aria-describedby="claim-hint-{iid}">Assign to me</button> <span class="muted" '
                   f'id="claim-hint-{iid}">{said}</span></form>' if hint else
                   f'<button class="secondary" title="{said}">Assign to me</button></form>'))

    def _ask_again_html(self, me, item, back: str = "") -> str:
        """The way to send work an agent passed up to people back to the agents."""
        if not item["persons_only"] or self.hub.engine.ask_again_refusal(me, item):
            return ""
        q = f"?_back={e(urllib.parse.quote(back, safe=''))}" if back else ""
        return f'<a class="btn secondary" href="/items/{item["id"]}/ask-again{q}" data-modal>Ask the agent again…</a>'

    def _item_actions(self, me, item, back: str = "", *, folded: bool = False) -> str:
        """What a member may do with a person's step besides its form: assign it to themselves, give it back, or take
        it over or reassign it. ``back``: where the forms return to (the record page the step is shown on). ``folded``: giving it
        on as links to its dialogs (``hand_on_ways``), as a record's page has them, not as open forms."""
        eng, iid = self.hub.engine, item["id"]
        hidden = (f'<input type="hidden" name="_back" value="{e(back)}">' if back else "") + self.drawn_for(item)
        actions = self._claim_html(me, item, back, hint=not folded)
        if folded:
            actions += "".join(f'<a class="btn subtle" href="{x["href"]}" data-modal>{e(x["label"])}</a>' for x in self.hand_on_ways(me, item, back))
            return actions + self._ask_again_html(me, item, back)
        if item["status"] == "claimed" and eng.eligibility(me, item)[0]:  # theirs: given back once taken (``Engine.release``)
            actions += (f'<form method="post" action="/items/{iid}/release" class="inline">{hidden}<label>Why you give it '
                        f'back <span class="muted">(optional)</span> <input name="note"></label> '
                        f'<button class="secondary">Give it back</button></form>')
        if eng.may_reassign(me, item):
            free = eng.eligibility(me, {**item, "status": "open", "claimed_by": None, "assignee": None})[0]
            actions += self._reassign_form(me, item, hidden, free)
        return actions + self._ask_again_html(me, item, back)  # an agent passed it up: it may be sent back

    def _reassign_form(self, me, item, hidden: str, ok_free: bool, *, off: str = "", kept: dict | None = None) -> str:
        """Giving work to a named person, for whoever may reassign it (the step's escalation role, the organization's,
        a policy owner): work waiting in the queue, or in someone else's hands. A person is always picked and the
        choice is required; work in someone's hands may also go back to the queue, where whoever holds its role takes
        it. Why is required: they will see it. ``off``: in a dialog, what leaves it; ``kept``: what was typed in one that was refused."""
        eng, iid = self.hub.engine, item["id"]
        held_by = eng.holder(item)
        people = "".join(f'<option value="{e(m["id"])}">{e(m["name"])}</option>' for m in eng.reassign_options(item))
        mine = '<option value="me">Me</option>' if held_by and eng.may_take_over(me, item) and ok_free else ""
        queue = '<option value="queue">Back to the queue (anyone who can)</option>' if held_by else ""
        lead = f"Move from {e(self.member_name(held_by))} to" if held_by else "Give it to"
        # nothing is chosen until a person is: the blank option is the one selected, and the form needs a pick
        # (``pick`` tells the server this form asked for one; an older form's empty ``to`` was "Me")
        does = "Take over" if item["escalated"] and held_by else "Reassign" if held_by else "Give it"
        return (f'<form method="post" action="/items/{iid}/take-over" class="{"card stack" if off else "inline reassign"}" '
                f'id="take-over">{hidden}<input type="hidden" name="pick" value="1">'
                f'<label>{lead} <select name="to" required>'
                f'<option value="" selected>Choose a person…</option>{mine}{people}{queue}</select></label>'
                f'<label>Why <span class="muted">(they will see it)</span>{REQ} <input name="note" required value="{e((kept or {}).get("note", ""))}"></label>'
                + (f'<div class="filters"><button class="primary">{does}</button>{off}</div></form>' if off else f'<button>{does}</button></form>'))

    def _item_family(self, me, item, run) -> str:
        """The item a child closes back into, and the children an item waits on (each with its key and holder, where the member may
        see it)."""
        out = []
        if item.get("parent_id"):
            out.append(f'<p>Part of <a href="/items/{e(item["parent_id"])}">{e(self._key(item["parent_id"]))}</a>'
                       f'</p>')
        kids = self.hub.db.items.find({"_id": {"$in": list(item.get("children") or [])}}, sort="n") \
            if item.get("children") else []
        if kids:
            reach = self.hub.reach(me)  # one for the list
            rows = "".join(f'<li><a href="/items/{e(k["_id"])}">{e(self._key(k["_id"]))}</a> '
                           f'{e(k.get("step_title") or k["title"])} {self._loz(self.ITEM_STATUS, k["status"])} '
                           f'{self.holder_html(k, avatar=False)}</li>' if self.may_see_item(me, k, run, reach) else
                           '<li class="muted">A step you may not see</li>'
                           for k in kids)
            out.append(f'<div class="section"><h2>Parts</h2><ul class="plain">{rows}</ul></div>')
        return "".join(out)

    def _step_history(self, me, wf, item) -> str:
        """The steps this item has been through, in order: who held each, when it began and ended, and how."""
        hist = item.get("history") or []
        if not hist:
            return ""
        viewer = Viewer(self.hub, me)
        run, rows = viewer.run(item["run_id"]), []
        for h in hist:
            if h.get("by") != me["id"] and viewer.record_kept(run, h.get("step")):
                h = {k: v for k, v in h.items() if k not in viewer.ANSWERED}
            if not h.get("step") or not viewer.step_visible(wf, h["step"])[0]:   # (one with no step: ``Engine._history_given``)
                rows.append('<tr><td colspan="4" class="muted">A step you may not see</td></tr>')
                continue
            who = self.member_name(h.get("by")) or self.member_name(h.get("assignee")) or \
                self._role_words(h.get("role")) or ""
            how = (h.get("outcome") or ("in progress" if not h.get("done_at") else "done")).replace("_", " ")
            if not h.get("done_at") and not h.get("outcome") and h.get("step") == item.get("step_id") \
                    and item["status"] in ("open", "claimed"):  # the step now: whoever holds the item holds it
                held = holder(item)
                who = self.holder_text(item) if held["member"] else who
                how = "in progress" if held["how"] == "taken" else "waiting to be taken"
            extra = (" (ran out of time)" if h.get("timed_out") else "") + \
                (f" (escalated {h['escalated']}x)" if h.get("escalated") else "")
            rows.append(f'<tr><td>{e(h.get("title") or "")}</td><td>{e(who)}</td>'
                        f'<td>{self._at(h["started_at"]) if h.get("started_at") else ""}</td>'
                        f'<td>{e(how + extra)}</td></tr>')
        return (f'<div class="section"><h2>Steps so far</h2><table><thead><tr><th>Step</th><th>Who</th>'
                f'<th>Began</th><th>How it went</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>')

    def _work_form(self, me, item, iid, step, kept: dict | None = None, *, back: str = "",
                   on_record: bool = False) -> str:
        """A person's step: what it reads and its form (a decision, or its answer), the buttons first. ``back``: the
        page its forms return to; ``on_record``: shown on the record's own page, which is what the step reads, so
        that stays folded (unless an agent wrote it after reading outside words: the person reads that first, open,
        above the buttons). A record page with a workflow strip takes the pieces apart (``_work_parts``) and puts
        the buttons and the step's about text in the strip."""
        w = self._work_parts(me, item, iid, step, kept, back=back, on_record=on_record)
        if w["buttons"] is None:  # it cannot be taken, or shown: only what says why
            return w["head"]
        can = [b for b in w["buttons"] if not b.get("shut")]
        asks = [b for b in can if not b.get("sends")]
        each = "Each" if len(asks) == len(can) else "Each with “…”"  # the others are done on the press
        said = ("" if not asks else "Each opens what that decision signs and what follows it." if w["kind"] == "gate"
                else f"{each} opens what to note for it and what follows it." if w["outcomes"]
                else "Opens what this step asks you to fill in.")
        deciding = (f'<div class="section rw-decide"><h2>{"Decide" if w["kind"] == "gate" else "Do it"}</h2>'
                    f'<div class="rw-moves" role="group" '
                    f'aria-label="{"Your decision" if w["kind"] == "gate" else "How it went"}">'
                    f'{"".join(self.work_button_html(b) for b in w["buttons"])}</div>{self.gates_html(w["gates"])}'
                    + (f'<p class="muted">{said}</p>' if said else "") + '</div>')
        about = (f'<div class="section"><h2>About this step</h2><div class="card">{e(w["about"])}</div></div>'
                 if w["about"] else "")
        return "".join(w["up"]) + deciding + w["head"] + about + w["tail"]

    def gates_html(self, said: list) -> str:
        """The ways out that gates keep from the reader, each with who may take it or what has to hold first."""
        return "".join(f'<p class="muted gate-note">{e(words)}</p>{self.waits_html(no)}' for _, words, no in said)

    def work_button_html(self, b: dict) -> str:
        """One of a step's buttons (``_work_parts``): a link that opens the dialog for that outcome, or, for one that asks
        for nothing (``sends``), a button that ends the step at once: the form that dialog would have sent. Grey, with why,
        while a gate keeps that way out shut."""
        if b.get("shut"):
            return f'<span class="btn {b["kind"]}" role="link" aria-disabled="true" title="{e(b["shut"].words)}">{e(b["label"])}</span>'
        if b.get("sends"):
            hidden = "".join(f'<input type="hidden" name="{e(k)}" value="{e(v)}">' for k, v in b["sends"].items() if v)
            return (f'<form method="post" action="{b["action"]}" class="inline" data-quick>{hidden}'
                    f'<button class="{b["kind"]}">{e(b["label"])}</button></form>')
        return f'<a class="btn {b["kind"]}" href="{b["href"]}" data-modal>{e(b["label"])}…</a>'

    def _work_parts(self, me, item, iid, step, kept: dict | None = None, *, back: str = "",
                    on_record: bool = False) -> dict:
        """A person's step in the pieces the page places apart: ``buttons`` (one for each way it can end, as
        ``{"outcome", "label", "kind", "href"}``, with ``action`` and ``sends``, the form it posts, where that way asks for
        nothing (``Engine.asks_first``), and ``shut`` while a gate keeps it shut, in words; a way out that is not theirs has none;
        None when the step cannot be taken or shown, and then ``head`` says why); ``gates`` (``[(outcome, words)]``: every way out
        a gate keeps from them, and why: who may take it, or what has to hold first); ``kind`` ("gate" or "task") and
        ``outcomes`` (whether it has outcomes); ``about`` (the step's own instructions); ``up`` (what is read before the buttons, an agent's draft from outside words, with its
        callout); ``head`` (the request and any callout not already up) and ``tail`` (the rest, after the about
        text: what to link first, what it reads, the draft). ``_work_form`` puts them in one column."""
        eng = self.hub.engine
        kept = kept or {}
        none = {"buttons": None, "gates": [], "kind": "", "outcomes": False, "about": "", "up": [], "tail": ""}
        ok, why = eng.eligibility(me, item)
        if not ok:
            return {**none, "head": f'<div class="error">You cannot take this: {e(self.holder_refusal(me, item, why))}</div>'}
        try:
            ctx = eng.context(me, iid)
        except ProviderMissing as exc:  # its module is not running: the record's page still opens, and says why
            return {**none, "head": f'<div class="flash error" role="alert"><p>This step cannot be shown: {e(str(exc))}.</p></div>'}
        st = ctx["step"]
        head: list[str] = []  # what comes before the step's about text; ``tail``, what comes after it
        tail: list[str] = []
        parts = head
        run = self.hub.engine.run(item["run_id"])
        wf = self.hub.workflow_of(run)[0]
        asked = {k: v for k, v in ctx["context"].items() if k == "input" or k.startswith("input.")}
        if Viewer(self.hub, me).run_names_kept(run):  # it names a record out of their reach: none of its words is theirs
            asked, ctx = {}, {**ctx, "context": {}}
        if asked:  # what the person wrote, in their own words, before anything about it
            parts.append(f'<div class="section"><h2>The request</h2><div class="card request">'
                         f'{self._context(asked, wf, me)}</div></div>')
        parts.append(self.step_warning(me, run, step))  # what to know before doing it (``warn``): it refuses nothing
        rest = {k: v for k, v in ctx["context"].items() if k not in asked}
        # what an agent wrote after reading outside words is read BEFORE it is decided on: its note, then the text
        # (open, on the record's page too), then the buttons
        up = []
        marked = lambda v: isinstance(v, dict) and isinstance(v.get("outside"), dict)  # noqa: E731
        read_out = any(marked(v) for v in rest.values())
        outside_in = read_out or marked(ctx.get("draft"))
        callout = self.outside_callout({**rest, **({"draft": ctx["draft"]} if ctx.get("draft") else {})})
        (up if outside_in else parts).append(callout)
        parts = tail
        if st.get("needs") or st.get("needs_for"):  # requires_links: what to link first, on the record's page
            rec_url = self.about_href(run) + "#links"
            said = [f'Before this is done, the record needs: {e("; ".join(st["needs"]))}.'] if st.get("needs") else []
            only: dict[tuple, list[str]] = {}  # what only some decisions need, said once for the decisions it is for
            for o, want in (st.get("needs_for") or {}).items():
                only.setdefault(tuple(want), []).append(o)
            said += [f'Before {" or ".join(f"“{e(self.outcome_word(step, o))}”" for o in outs)} is decided, the '
                     f'record needs: {e("; ".join(want))}.' for want, outs in only.items()]
            parts.append(f'<div class="flash info" role="note"><p>{" ".join(said)} '
                         f'<a href="{e(rec_url)}">Link it on the record</a>.</p></div>')
        # how an agent is told to do it: shown where an agent may do this step (a task not kept for people), or to who may change
        # an agent's skill (a policy owner or an admin); never to the person a decision or a person's task is for, who
        # would read instructions that are not theirs (the manager's decision borrows the analyst's skill for its guard)
        agent_work = st["kind"] == "task" and not (getattr(step, "persons_only", False) or item.get("persons_only"))
        skill_editor = me.get("kind") == "person" and (self.hub.is_policy_owner(me) or self.hub.can(me, "member_admin", "organization:main"))
        if ctx.get("skill") and not on_record and (me.get("kind") != "person" or agent_work or skill_editor):
            parts.append(f'<details class="card"><summary>How an agent is told to do this ({e(ctx["skill"]["title"])})'
                         f'</summary><pre class="wrap">{e(ctx["skill"]["instructions"])}</pre></details>')
        note = step.context_note if step else ""
        if note:  # the step says in a line where the earlier work's answers are (the record's own file, say)
            worked = {s.id for s in wf.steps}
            rest = {k: v for k, v in rest.items() if k.split(".", 1)[0] not in worked}
        if on_record:   # the record itself is the page this stands on: said once
            others = {k: [r for r in v if f'{r.get("resourceType")}/{r.get("id")}' != run["record"]]
                      for k, v in rest.items() if k.startswith("record:") and isinstance(v, list) and v}
            rest = {k: others.get(k, v) for k, v in rest.items() if others.get(k) != []}
        off = (ctx.get("internet") or {}).get("off") or ""   # the step can be done without the web, and is now
        if rest or note or off:  # an earlier step's answer, said in words as its draft would be
            said = {k: eng.said_fields(run, wf, k) for k, v in rest.items() if isinstance(v, dict)
                    and k in {s.id for s in wf.steps}}
            (up if read_out else parts).append(
                f'<details class="section"{" open" if read_out or not on_record else ""}><summary><b>What this step reads'
                f'</b></summary><div class="card">' + (f'<p class="context-note">{e(note)}</p>' if note else "")
                + (f'<p class="context-note">{e(off)}</p>' if off else "")
                + (self._context(rest, wf, me, said) if rest else "") + '</div></details>')
        if ctx.get("draft"):
            by = ctx["draft"].get("by")
            (up if marked(ctx["draft"]) else parts).append(
                f'<div class="section"><h2>Draft{f" by {self.who(by)}" if by else ""}</h2><div class="card">'
                f'{self._values(ctx["draft"], me, ctx.get("draft_fields"))}</div></div>')
        q = urllib.parse.quote(back, safe="") if back else ""
        tail_q = f'&amp;_back={e(q)}' if q else ""
        if st["kind"] == "gate":
            # on the record's page, the record is the page above: only what changed in it is said again
            parts.append(self._signed_changes(me, run, step) if on_record else self._signed_record_view(me, run, step))
            # the decision leads, on the record's page and the step's own: a button for each outcome, as a record's
            # moves are, each opening a dialog for that outcome alone (what it signs, what it sets going, a comment,
            # the signature)
            last = len(st["outcomes"]) - 1
            buttons = [{"outcome": o, "label": self.outcome_word(step, o),
                        "kind": "danger-subtle" if i == last and self._ends(o) else "secondary",
                        "href": f'/items/{e(iid)}/decide?outcome={e(urllib.parse.quote(o, safe=""))}{tail_q}'}
                       for i, o in enumerate(st["outcomes"])]
        else:
            # a task leads the same way: a button for each way it can end (its outcomes), or one Done, each opening
            # a dialog with the step's fields; an answer refused comes back in its dialog, as typed
            outs = list(st["outcomes"]) if step else []
            buttons = [{"outcome": o, "label": self.outcome_word(step, o), "kind": "secondary",
                        "href": f'/items/{e(iid)}/answer?outcome={e(urllib.parse.quote(o, safe=""))}{tail_q}'}
                       for o in outs] or [
                {"outcome": "", "label": (step.edge_label if step else None) or "Done", "kind": "secondary",
                 "href": f'/items/{e(iid)}/answer?{tail_q[5:]}'}]
            for b in buttons if step else []:  # one that asks for nothing ends the step on the press
                if not eng.asks_first(me, run, step, b["outcome"]):
                    b.update(action=f"/items/{e(iid)}/complete", sends={"_dialog": "1", "_back": back, "outcome": b["outcome"],
                                                                                "_step": eng.step_mark(eng.item(iid))})
        main = self._main_button(wf, run, step, buttons)
        if main is not None:
            main["kind"] = "primary"
        ways = set(eng.open_outcomes(run, step)) or {""}   # one whose own condition does not hold is not spoken of
        shut = {o: no for o, no in eng.ways_refused(me, run, step).items() if o in ways}
        buttons = [{**b, "shut": shut[b["outcome"]]} if b["outcome"] in shut else b
                   for b in buttons if b["outcome"] not in shut or not shut[b["outcome"]].never]
        said = [(o, f"{self.outcome_word(step, o) if o else step.edge_label or 'Done'}: {no.words}.", no) for o, no in shut.items()]
        offered = {b["outcome"] for b in buttons if not b.get("shut")}
        said += [(o, f"{self.outcome_word(step, o) if o else step.edge_label or 'Done'}: {', '.join(titles)}, asked when you move it.", None)
                 for o, titles in eng.asked_at_move(run, step).items() if o in offered]
        return {"buttons": buttons, "gates": said, "kind": "gate" if st["kind"] == "gate" else "task", "outcomes": any(b["outcome"] for b in buttons),
                "about": st.get("instructions") or "", "up": up, "head": "".join(head), "tail": "".join(tail)}

    def _main_button(self, wf, run: dict, step, buttons: list[dict]) -> dict | None:
        """The one of a step's buttons drawn filled (``main_way``); a step with one way to end has that one."""
        if len(buttons) == 1 and not buttons[0]["outcome"]:
            return buttons[0]
        rt = self.hub.record_type(str(run.get("record") or "").split("/", 1)[0])
        way = self.main_way(rt, getattr(wf, "shape", None) or {}, getattr(step, "at_state", None) or run.get("at"),
                            [b["outcome"] for b in buttons])
        return next((b for b in buttons if way and b["outcome"] == way["id"]), None)

    def step_warning(self, me, run, step) -> str:
        """What a step warns whoever does it of (``Engine.warnings``, its ``warn``), as a note above its form: its first line
        says what it is, any more are what it is about, one each (the documents still to fill). It refuses nothing."""
        lines = self.hub.engine.warnings(me, run, step) if step is not None else []
        if not lines:
            return ""
        more = "".join(f"<li>{e(x)}</li>" for x in lines[1:])
        return (f'<div class="flash warning step-warning" role="note"><p>{e(lines[0])}</p>'
                + (f'<ul>{more}</ul>' if more else "") + '</div>')

    def _way_says(self, run: dict, step, outcome: str) -> str:
        """What the move that ending the step this way makes says before it is made (its type's ``confirm``), as a line of
        the step's dialog; "" when it says nothing."""
        made = self.hub.engine.way_move(run, step, outcome)
        said = self.move_confirm(made[0], made[2], made[1]) if made else ""
        return f'<p class="move-follows">{e(said)}</p>' if said else ""

    def outcome_word(self, step, outcome: str) -> str:
        """An outcome in words: on a workflow written as states and edges, its edge's label."""
        return (getattr(step, "outcome_labels", None) or {}).get(outcome) or self.human(outcome)

    @staticmethod
    def _ends(outcome: str) -> bool:
        """An outcome that turns the request down, shown as the quiet red button (decline, reject, cancel)."""
        return any(w in outcome for w in ("decline", "reject", "refuse", "cancel", "deny"))

    def _assign_fields(self, run: dict, step, outcome: str, kept: dict, me: dict | None = None) -> str:
        """Who does each piece of people's work this transition sets going (``Engine.assignments_needed``): one person
        each, chosen here and required, from those the work would let take it after ``me`` ends ``step``. A role's
        group is who may be chosen, not who it goes to."""
        return self._assign_selects(self.hub.engine.assignments_needed(run, step, outcome, me), kept,
                                    here=run["workflow_id"], uid=f'{run["id"]}-{step.id}-{outcome}')

    def _assign_selects(self, needed: list[dict], kept: dict, *, here: str = "", uid: str = "") -> str:
        """A required choice of one person for each piece of work in ``needed`` (``Engine.assignable``): only those
        it would let take it; whoever holds its role and is kept off it is named under the choice, with why. ``uid``
        names the dialog (its run or record and move), so two dialogs on a page never share a note's id."""
        out = []
        for n in needed:
            name = f"assign:{n['key']}"
            chosen = str(kept.get(name) or n.get("default") or n.get("last") or "")  # what was typed, else the step's default (default_to), else whoever did it last
            where = ("" if here and n["key"].startswith(f"{here}/")  # in a record it starts: which
                     else f' <span class="muted">({e(n["workflow"])})</span>')
            barred = "".join(f' <span class="not-offered">Not {e(b["name"])}: {e(b["why"])}.</span>'
                             for b in n.get("barred") or [])
            hid = "assign-help-" + re.sub(r"[^A-Za-z0-9_-]", "-", f'{uid}-{n["key"]}' if uid else n["key"])
            # the notes sit under the choice and are read with it (aria-describedby); in the label they were its name
            out.append(f'<div class="field"><label>Who does “{e(n["title"])}”{where} *'
                       f'{self.person_picker(name, sorted(n["people"], key=lambda m: m["name"]), chosen, attrs=f' aria-describedby="{hid}"',
                                            blank="Choose a person…", required=True)}</label>'
                       f'<small class="help" id="{hid}">It goes to this person, not to everyone in '
                       f'{e(self.hub.group_words(n.get("groups") or n["role"]))}.{barred}</small></div>')
        return "".join(out)

    def page_decide(self, req, iid, *, kept: dict | None = None, error=None):
        """One outcome of a decision, as its own dialog: what is decided about, the sentence this decision signs for
        this member, what it sets going (``Engine.outcome_follows``), a comment, and the signature. Sent from the
        record page's decision buttons (``data-modal``); posts to the item's decide as the full form does."""
        me, eng = req["me"], self.hub.engine
        item = eng.item(iid)
        kept = kept or {}
        outcome = kept.get("outcome") or req["query"].get("outcome", "")
        back = self.safe_back(kept.get("_back") or req["query"].get("_back"))
        run = eng.run(item["run_id"])
        wf = self.hub.workflow_of(run)[0]
        step = wf.step(item["step_id"])
        if step.kind != "gate" or outcome not in eng.open_outcomes(run, step):
            raise Invalid(f"“{self.human(outcome)}” is not a decision of “{step.title}”")
        ok, why = eng.eligibility(me, item)
        if not ok:
            raise Denied(self.holder_refusal(me, item, why))
        if item.get("status") not in ("open", "claimed"):
            raise Invalid("this decision has already been made")
        was = run["steps"].get(step.id) or {}
        if not kept and was.get("back_to") == me["id"]:   # what they said, before an automation refused it
            kept = {"comment": (was.get("kept") or {}).get("comment") or ""}
        label = self.outcome_word(step, outcome)
        need = ' <span class="req" aria-hidden="true">*</span>' if outcome in step.say_why else ""  # a comment this decision needs
        required = f"Required: {e(step.why_words.get(outcome) or 'say why')}. " if need else ""
        meaning = eng.meaning_for(me, run, step, outcome)
        about = self.hub.run_title(me, run)
        follows = eng.follows_said(run, step, outcome)  # steps of the workflow they are deciding in: theirs to see
        then = ("".join(f"<li>{e(s.title)}</li>" for s in follows) if follows else "")
        hidden = (f'<input type="hidden" name="_back" value="{e(back)}">' if back else "") + self.drawn_for(item)
        cancel = back or f"/items/{iid}"
        err = (f'<div class="flash error" role="alert">{self.refusal_html(error, "That did not go through: ")}'
               f'{self.waits_html(getattr(error, "gate", None))}<p>Nothing was decided. What you typed is kept below.</p></div>' if error is not None else "")
        body = (f'<div data-modal-body>{err}<p><b>{e(step.title)}</b> <span class="muted">·</span> {e(about)}</p>'
                + self.step_warning(me, run, step) + self._way_says(run, step, outcome)
                + (f'<div class="card"><p class="muted">What follows</p><ul class="plain then">{then}</ul></div>'
                   if then else '<p class="muted">Nothing else follows from it in this workflow.</p>')
                + f'<form method="post" action="/items/{e(iid)}/decide" class="card stack">{hidden}'
                f'<input type="hidden" name="outcome" value="{e(outcome)}"><input type="hidden" name="_dialog" value="1">'
                f'{self._work_screen(me, run, step, outcome, kept, error)}{self._assign_fields(run, step, outcome, kept, me)}<label>Comment{need}<textarea name="comment" rows="3"{" required" if need else ""}>{e(str(kept.get("comment", "")))}</textarea>'
                f'<small>{required}Kept with your decision in the record\'s history.</small></label>'
                + (f'<p class="sign">Deciding is your electronic signature: <b>“{e(meaning)}”</b>, over exactly what '
                   f'this step shows you. If it changes before you decide, you are asked to read it again.</p>'
                   f'{self._sign_prompt(me)}<input type="hidden" name="seen" value="{e(eng.shown_digest(me, iid))}">'
                   f'<div class="filters"><button class="primary">{e(label)}: sign and decide</button>'
                   if step.signs(outcome) else  # a decline: recorded, by whom and why, and not signed
                   f'<p class="muted">This decision is not signed: it is kept in the record\'s history with your name '
                   f'and your comment.</p><div class="filters"><button class="primary">{e(label)}</button>')
                + f'<a class="btn secondary" href="{e(cancel)}" data-modal-close>Cancel</a></div></form></div>')
        crumbs = [(cancel, about), (None, label)]
        return self.layout(req, label, body, crumbs=crumbs)

    def page_answer(self, req, iid, *, kept: dict | None = None, error=None):
        """A task's answer, as its own dialog: what it sets going (ended with one of its outcomes, ``?outcome=``, or
        along its one way on) and who does that; the step's fields, with a draft or what was typed before filled in;
        Done. Sent from the step's buttons (``data-modal``) on the record's page or the step's own; posts to the
        item's complete."""
        me, eng = req["me"], self.hub.engine
        item = eng.item(iid)
        kept = kept or {}
        outcome = kept.get("outcome") or req["query"].get("outcome", "")
        back = self.safe_back(kept.get("_back") or req["query"].get("_back"))
        run = eng.run(item["run_id"])
        if shownmod.is_shown(run):
            return self._page_shown(req, item, run, kept, error, back)
        wf = self.hub.workflow_of(run)[0]
        step = wf.step(item["step_id"])
        if item["kind"] != "task":
            raise Invalid(f"“{step.title}” is not a task")
        if step.outcomes and outcome not in eng.open_outcomes(run, step):
            raise Invalid(f"“{self.human(outcome)}” is not a way “{step.title}” can end")
        ok, why = eng.eligibility(me, item)
        if not ok:
            raise Denied(self.holder_refusal(me, item, why))
        if item.get("status") not in ("open", "claimed"):
            raise Invalid("this step has already been done")
        ctx = eng.context(me, iid)
        # what an agent had when it passed this up to people comes first, to finish rather than start again; the step's
        # own draft, then what was typed, are laid over it
        prefill = dict((ctx.get("agent_draft") or {}).get("answer") or {})
        prefill.update(ctx.get("draft") or {})
        prefill.update(ctx.get("answered") or {})   # what was answered before an automation refused it
        prefill.update(self._form_output(kept, {f["name"] for f in ctx["fields"] if f["type"] == "list"}))
        drawn: dict[str, str] = {}   # by group: "" is the form itself; any other is folded under its name, after it
        for f in ctx["fields"]:
            if (f["name"] != "outcome" or not step.outcomes) and fieldmod.asked(f, outcome):  # only what this way of ending it asks
                group = f.get("group") or ""
                drawn[group] = drawn.get(group, "") + self._field(self._with_agents(eng, run, step, f),
                                                                  ctx["choices"].get(f["name"]), prefill.get(f["name"]))
        passed = agent_screens.as_typed((ctx.get("agent_draft") or {}).get("answer"))   # what the agent had for the record's screens
        on_record = {**{self.ON_SCREEN + n: v for n, v in passed.items()}, **kept}
        fields = drawn.pop("", "") + "".join(f'<details class="field-group"><summary>{e(g)}</summary>{body}</details>'
                                             for g, body in drawn.items())
        label = self.outcome_word(step, outcome) if outcome else (step.edge_label or "Done")  # the edge's own name
        about = self.hub.run_title(me, run)
        follows = eng.follows_said(run, step, outcome)  # one of its outcomes, or its one way on
        then = (f'<div class="card"><p class="muted">What follows</p><ul class="plain then">'
                + "".join(f"<li>{e(s.title)}</li>" for s in follows) + "</ul></div>" if follows else "")
        hidden = (f'<input type="hidden" name="_back" value="{e(back)}">' if back else "") + \
            (f'<input type="hidden" name="outcome" value="{e(outcome)}">' if outcome else "") + self.drawn_for(item)
        cancel = back or f"/items/{iid}"
        err = ""
        if error is not None:
            err = (f'<div class="flash error" role="alert">{self.refusal_html(error, "That did not go through: ")}'
                   f'{self.waits_html(getattr(error, "gate", None))}<p>Nothing was saved. What you typed is kept below.</p></div>')
        body = (f'<div data-modal-body>{err}<p><b>{e(step.title)}</b> <span class="muted">·</span> {e(about)}</p>'
                f'{self.step_warning(me, run, step)}{self._way_says(run, step, outcome)}{then}'
                f'<form method="post" action="/items/{e(iid)}/complete" class="card stack">{hidden}'
                f'<input type="hidden" name="_dialog" value="1">{self._work_screen(me, run, step, outcome, on_record, error)}{fields}'
                f'{self._assign_fields(run, step, outcome, kept, me)}'
                f'<div class="filters"><button class="primary">{e(label)}</button>'
                f'<a class="btn secondary" href="{e(cancel)}" data-modal-close>Cancel</a></div></form></div>')
        return self.layout(req, label, body, crumbs=[(cancel, about), (None, label)])

    def page_ask_again(self, req, iid, *, kept: dict | None = None, error=None):
        """The dialog for sending work an agent passed up to people back to the agents: what changed, or what the agent
        should do differently (required). Posts to the item's ask-again."""
        me, eng = req["me"], self.hub.engine
        item = eng.item(iid)
        kept = kept or {}
        back = self.safe_back(kept.get("_back") or req["query"].get("_back"))
        refused = eng.ask_again_refusal(me, item)
        if refused and error is None:
            raise refused[0](refused[1])
        said = eng.what(eng.item_told(me, item))
        before = eng._agent_escalation(item)
        told = str(((before or {}).get("data") or {}).get("note") or "")
        err = (f'<div class="flash error" role="alert">{self.refusal_html(error, "That did not go through: ")}</div>'
               if error is not None else "")
        hidden = (f'<input type="hidden" name="_back" value="{e(back)}">' if back else "") + self.drawn_for(item)
        cancel = back or f"/items/{iid}"
        passed = (f'<div class="card"><p class="muted">What the agent said when it passed this up</p>'
                  f'<p>{e(told)}</p></div>' if told else "")
        body = (f'<div data-modal-body>{err}<p><b>{e(said)}</b></p>{passed}'
                f'<form method="post" action="/items/{e(iid)}/ask-again" class="card stack">{hidden}'
                f'<label>What changed, or what the agent should do differently <span class="req" aria-hidden="true">*</span> '
                f'<textarea name="note" rows="4" required>{e(kept.get("note", ""))}</textarea></label>'
                f'<p class="muted">The work goes back to the agent, which is given your words with it.</p>'
                f'<div class="filters"><button class="primary">Ask the agent again</button>'
                f'<a class="btn secondary" href="{e(cancel)}" data-modal-close>Cancel</a></div></form></div>')
        return self.layout(req, "Ask the agent again", body, crumbs=[(cancel, said), (None, "Ask the agent again")])

    @staticmethod
    def _with_agents(eng, run: dict, step, f: dict) -> dict:
        """A member field that says ``agents = true``, with the agents that could take the work it names
        (``Engine.answer_agents``) as the picker offers them; any other field as it is."""
        if f.get("agents") and f.get("type") == "member":
            fit = eng.answer_agents(run, step, f)
            return {**f, "_agents": fit} if fit is not None else f
        return f

    ALONE_BADGES = {"owner": '<span class="badge alone">approved alone by the owner</span>',
                    "key": '<span class="badge alone">approved alone with the organization’s key</span>'}

    def _signed_badge(self, ev) -> str:
        """A person's signature, or an agent's attested decision, which is never a signature. An approval the
        organization's owner made alone (``data.alone``) says so beside it."""
        alone = self.ALONE_BADGES.get(str((ev.get("data") or {}).get("alone")))
        return (f" {alone}" if alone else "") + self._signature_badge(ev)

    def _signature_badge(self, ev) -> str:
        if ev.get("signature"):  # (a signing says it already: "Record signed", never "Record signed signed")
            return "" if str(ev.get("action") or "").endswith(".signed") else ' <span class="badge signed">signed</span>'
        att = (ev.get("data") or {}).get("attested")
        if att:
            return (f' <span class="badge">decided by {e(self.member_name(att.get("agent") or ev["actor"]))} (an agent)'
                    f', not a signature</span>')
        return ""

    EVENT_FILE_KIND = ("content_type", "contentType")   # an event's data names a file's kind by its MIME type
    EVENT_LABELS = {"content_type": "Kind of file", "contentType": "Kind of file", "roles": "Groups", "role": "Group", "to_role": "Group",
                    "alone_reason": "Reason for approving alone", "with_key": "Done with the organization’s key", "tapas_id": "Signs in as",   # (the name, behind any gateway)
                    "sign_in_groups": "Groups where they sign in"}
    EVENT_QUIET = {"signed", "attested", "refs", "refs_sha256", "hash", "mac", "signature", "version", "parent",
                   "blocks", "skills", "cause", "credential", "token", "jti", "token_id", "wrote"}

    def _event_words(self, ev: dict, me: dict, memo: dict | None = None, raw: bool = True) -> str:
        """An event's data as plain lines, "Label: value", members by name, records by their title or kind, a step
        by its title, no ids; the raw data stays under Details for whoever needs it."""
        memo = {} if memo is None else memo
        data = {k: v for k, v in (ev.get("data") or {}).items() if k not in ("signed", "attested")}
        if not data:
            return ""
        if ev["action"] == "record.workflow_changed" and "change" in data:
            return self.moved_words(me, ev)
        wf = self._event_workflow(ev, me, memo)
        rt = self._event_type(ev, memo)  # the record type it is about: its states, fields and choices in words
        try:
            step = wf.step(data["step"]) if wf is not None and isinstance(data.get("step"), str) else None
        except KeyError:
            step = None

        def member(v):
            if ("m", v) not in memo:
                memo[("m", v)] = self.hub.db.members.get(v) if self.SLUG_RE.fullmatch(v) else None
            return memo[("m", v)]

        def field_of(name):
            return next((f for f in rt.fields if f["name"] == name), None) if rt is not None else None

        def say(k, v, depth=0) -> str:
            if v is None or v == "" or v == [] or v == {}:
                return ""
            if k == "answer_sources" and isinstance(v, list):  # what an agent may read to answer a mention, as its page says it
                return e(source_words.list_words(self.hub, me, v))
            if k == "passages" and isinstance(v, list):  # the documents an agent searched: each by its record's title
                return ", ".join(x for x in (self._passage_words(me, d) for d in v[:6] if isinstance(d, str)) if x)
            if isinstance(v, bool):
                return "Yes" if v else "No"
            if isinstance(v, (int, float)):
                return e(str(v))
            if k == "tapas_id" and isinstance(v, str):  # the name itself, not the member it is
                return e(v)
            if isinstance(v, str):
                lc = (rt.lifecycle or {}) if rt is not None else {}
                f = field_of(k)
                if lc and (k in ("from", "to", "moved_to", "state") or f is not None and f["name"] == lc.get("field")):
                    return e(rt.state_label(v))  # a state by its name: Approved, not approved
                if k == "changed" and rt is not None:
                    return e((field_of(v) or {}).get("label") or self.human(v))
                if k in self.EVENT_FILE_KIND and "/" in v:  # a file's kind in words, never its MIME type
                    return e(filetext.kind_words(v, str(data.get("name") or "")))
                if k in ("type", "resourceType") and self.hub.record_type(v) is not None:
                    return e(self._type_label(v))  # a record type by its label, not its id
                if k == "outcome" and step is not None:
                    return e(self.outcome_word(step, v))
                if k == "how":
                    return self._how(v, me)
                if k == "tool":  # an agent's call to the documents its task names, in words
                    return {"sources_search": "searched the documents", "sources_read": "read a document",
                            "sources_list": "listed the documents"}.get(v, e(self.human(v)))
                if f is not None and f["type"] == "choice":
                    return e(self._choice_label(f, v))
                if k == "workflow":
                    try:
                        return e(self.hub.workflow(v)[0].title)
                    except HubError:
                        return e(self.human(v))
                if v in ("override", "break_glass"):
                    return "emergency access"
                if k in ("when", "until", "where") and wf is not None:  # a condition, in words: never as written
                    return e(cond_words(wf, v, self.hub.record_type, step).removeprefix("when "))
                if k == "for_each" and wf is not None:  # the list it goes over, by its field's label
                    over = re.fullmatch(r"\{\{\s*record\.([\w.]+)\s*\}\}", v.strip())
                    f = field_of(over.group(1)) if over and rt is not None else None
                    if f is not None:
                        return e(f["label"])
                if (k in ("role", "escalate_to", "to_role") or k in self.GROUP_KEYS and str(ev.get("action") or "").startswith(
                        ("member.roles_", "member.added", "member.owner_at_seed", "member.sign_in_group_kept", "access."))) and self.hub._role_known(v):
                    return e(self.hub.role(v)["name"])
                if k in ("step", "step_id") and wf is not None:
                    try:
                        return e(wf.step(v).title)
                    except KeyError:
                        pass
                m = member(v)
                if m:
                    return e(m["name"])
                if v.startswith("workflow:"):
                    return "automation"
                ref = self._ref_html(me, v)
                if ref:
                    return ref
                if self.ID_RE.fullmatch(v):
                    return ""  # an internal id says nothing to a reader
                if self.MARKED_RE.search(v) and (depth or len(v) > 160 or "\n" in v) and not self.ID_RE.fullmatch(v):
                    # an agent's written text (a heading, a list, a table): formatted as the rest of Nova's text is,
                    # never flattened into one run with its marks, and kept in a box that scrolls rather than a wall
                    return (f'<div class="ev-text" tabindex="0">'
                            f'{self.markdown_html(self.ID_RE.sub("", v), None, me)}</div>')
                plain = " ".join(self.ID_RE.sub("", markup.plain(v, 10 ** 5) if self.MARKED_RE.search(v) else v).split())
                if plain != v and plain.lower() in ("", "run", "item", "event"):
                    return ""
                return e(plain if len(plain) <= 160 else plain[:160] + "…")
            if isinstance(v, list):
                parts = [x for x in (say(k, x, depth + 1) for x in v[:6]) if x]
                return ", ".join(parts) + (" …" if len(v) > 6 else "")
            if isinstance(v, dict) and depth < 1:
                if any(isinstance(x, str) and self.MARKED_RE.search(x) for x in v.values()):
                    items = [f'<li><span class="muted">{e(self.human(kk))}:</span> {x}</li>'
                             for kk, x in ((kk, say(kk, vv, depth + 1)) for kk, vv in v.items()
                                           if kk not in self.EVENT_QUIET) if x]
                    return f'<ul class="plain ev-fields">{"".join(items[:8])}</ul>'  # one line each, its text formatted
                parts = [f"{e(self.human(kk))} {x}" for kk, x in ((kk, say(kk, vv, depth + 1)) for kk, vv in v.items()
                                                                    if kk not in self.EVENT_QUIET) if x]
                return "; ".join(parts[:6]) + (" …" if len(parts) > 6 else "")
            return ""

        lines = []
        for k, v in data.items():
            if k in self.EVENT_QUIET or k == "action" and step is not None or k == "alone":
                continue  # (an automation's step names what it did: not its action's id; "alone" is the badge's)
            if k == "step" and step is not None and ev.get("subject") == f"step:{step.id}":
                continue  # the step it is on, named once (``_event_on``)
            text = say(k, v)
            if text:
                lines.append(f'<li><span class="muted">{e(self.EVENT_LABELS.get(k) or self.human(k))}:</span> {text}</li>')
        plain = f'<ul class="plain ev-lines">{"".join(lines[:10])}</ul>' if lines else ""
        if not raw or ev["action"] == Viewer.HAPPENED:   # (all there is of one about a limited record is said)
            return plain
        return (plain + f'<details><summary class="meta" data-chat="no">Details</summary><pre data-chat="no">{e(json.dumps(data, indent=1, default=decimals.jsonable))}</pre>'
                        f'</details>')

    def _event_workflow(self, ev: dict, me: dict, memo: dict):
        """The workflow of an event's run, as this member may see it; None for an event of no run."""
        if not ev.get("run_id"):
            return None
        key = ("wf", ev["run_id"])
        if key not in memo:
            memo[key] = Viewer(self.hub, me).workflow_of_run(ev["run_id"])
        return memo[key]

    def _event_type(self, ev: dict, memo: dict):
        """The record type an event is about: its subject's, else its run's record's. None for neither."""
        subject = str(ev.get("subject") or "")
        if self.REF_RE.fullmatch(subject):
            return self.hub.record_type(subject.split("/", 1)[0])
        if not ev.get("run_id"):
            return None
        key = ("rt", ev["run_id"])
        if key not in memo:
            ref = (self.hub.db.runs.get(ev["run_id"]) or {}).get("record") or ""
            memo[key] = self.hub.record_type(ref.split("/", 1)[0]) if "/" in ref else None
        return memo[key]

    SLUG_RE = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")
    # words that carry formatting marks (a heading, a list, bold, code, a link, more than one line): said without them
    MARKED_RE = re.compile(r"\n|^\s*(?:#{1,6}|[-*+>]|\d+\.)\s|\*\*|`|\]\(", re.M)

    def _passage_words(self, me: dict, doc: str) -> str:
        """A document an agent searched (``Type/id#field`` or ``Type/id#file:<sha>``): its record, linked by its title,
        and which part of it (its file by name, or the field by its label); never the key as written."""
        ref, _, part = doc.partition("#")
        link = self._ref_html(me, ref)
        if not link:
            return ""
        rtype = ref.split("/", 1)[0]
        seen = self._may_read(me, rtype) and not self.reach_of(me).keeps_from(ref)
        if part.startswith("file:"):
            index = self.hub.db.source_docs
            row = (index.get(doc) or index.get(doc + sources.FOR_AGENTS)) if seen else None
            what = (row or {}).get("name") or "a file"
        else:
            rt = self.hub.record_type(rtype)
            f = next((x for x in rt.fields if x["name"] == part), None) if rt is not None and seen else None
            what = (f or {}).get("label") or (self.human(part) if seen and part else "")
        return f'{link} <span class="muted">({e(what)})</span>' if what else link

    def _cause_words(self, me: dict, seq, memo: dict) -> str:
        """The event something answered, in words: what happened and what it was about (a step, a work item, a record),
        the what linked to that event. Nothing of an event this member may not see. ``memo``: ``_events``' own, with the ``viewer`` of the
        page and the ``causes`` of its events, by seq."""
        if not seq:
            return ""
        key = ("cause", seq)
        if key not in memo:
            row = memo["causes"].get(seq)
            seen = memo["viewer"].events([row]) if row else []
            if not seen:
                memo[key] = '<span class="muted">something you may not see</span>' if row else ""
            else:
                cev = seen[0]
                on = self._event_on(me, cev["subject"], self._event_workflow(cev, me, memo), memo["viewer"])
                memo[key] = (f'<a href="/track/{cev["seq"]}">{e(self._action_name(cev["action"]))}</a>'
                             + (f' · {on}' if on else ""))
        return memo[key]
    # an internal id, with the short kind it may start with (a conversation's ch-…, its message's cm-…): all of it
    ID_RE = re.compile(r"\b(?:(?:run|item|ev|evt|out|tok|cred)[-_][A-Za-z0-9]{6,}|(?:[a-z]{1,4}[-_])?[0-9a-f]{10,})\b")

    NOT_THEIRS = "a piece of work you may not see"

    def _event_on(self, me, subject: str, wf=None, viewer=None) -> str:
        """What an event was about, in words: a record by its title (or its kind), a workflow by its title, a step of
        ``wf`` (the event's run's workflow) by its title, a work item by its title. ``viewer``: the reader's, of the page."""
        if not subject:
            return ""
        if subject == Viewer.LIMITED:
            return f'<span class="muted">{subject}</span>'
        kind, _, rest = subject.partition(":")
        if kind == "step" and wf is not None:
            try:
                return e(wf.step(rest).title or "a step")
            except KeyError:
                pass
        if kind == "item" and not rest:   # not theirs to open (``Viewer.event``)
            return f'<span class="muted">{self.NOT_THEIRS}</span>'
        if kind == "item":
            row = self.hub.db.items.get(rest)
            if row and row.get("title"):
                viewer = viewer or Viewer(self.hub, me)
                named = viewer.names_kept_in(row.get("run_id"))   # (its title may be made of what the run was given)
                title = "a work item" if named else self.hub.engine.item_told(me, self.hub.engine._item_row(row), viewer=viewer)["title"]
                return f'<a href="/items/{e(rest)}">{e(title)}</a>'
        ref = self._ref_html(me, subject)
        if ref:
            return ref
        if kind == "workflow":
            try:
                return e(self.hub.workflow(rest.split("@")[0])[0].title)
            except HubError:  # retired (none in force): named by its newest version's title
                return e(self.hub.definition_title("workflow", rest.split("@")[0]) or "a workflow")
        if kind == "block" and rest:
            return e(self.hub.definition_title("block", rest) or "a block")
        words = {"step": "a step", "item": "a work item", "member": "a member", "role": "a group", "block": "a block",
                 "type": "a record type", "screen": "a screen", "view": "a view", "skill": "a skill", "gate": "a gate", "module": "a module"}
        if kind in words and rest:
            m = self.hub.db.members.get(rest) if kind == "member" else None
            return e(m["name"]) if m else words[kind]
        return e(self.human(subject)) if not self.ID_RE.search(subject) else ""

    FEED_WORDS = {   # what somebody did, after their name in an activity feed
        "run.started": "started this work", "run.completed": "finished this work", "run.cancelled": "cancelled this work",
        "run.deadline_missed": "noted that this work missed its deadline",
        "run.moved_version": "moved this work to the version of its workflow in force", "action.ran": "did an automatic step", "action.fetched": "read something from the web",
        "step.activated": "started a step", "step.done": "finished a step", "step.skipped": "found a step not needed",
        "step.waiting": "is waiting", "step.failed": "could not do a step", "step.refused": "refused a step", "step.retried": "tried a step again",
        "step.queued": "put an automatic step in the queue", "step.started": "began an automatic step",
        "step.requeued": "put a step that was cut short back in the queue",
        "step.late": "got the answer to a step after it was over",
        "step.not_moved": "left the record where it is, for a person to decide",
        "step.deferred": "finished a step's work once the record's own move had settled",
        "item.claimed": "took the work", "item.released": "gave the work back", "item.escalated": "passed the work up",
        "item.overdue": "noted the work is late", "item.taken_over": "took the work over", "item.held": "held the work "
        "for approval", "item.passed_on": "passed the work on", "item.refused": "refused the work",
        "item.answer_refused": "gave an answer Nova refused",
        "hold.decided": "decided on the held work", "notice.acknowledged": "read a notice",
        "picture.asked": "asked an agent for a picture", "picture.drawn": "drew a picture that was asked for",
        "picture.not_drawn": "could not draw a picture that was asked for",
        "record.created": "created", "record.updated": "changed", "record.transitioned": "moved on",
        "record.signed": "signed", "record.attested": "attested", "record.viewed": "opened",
        "record.retirement_asked": "asked to retire it", "record.retirement_approved": "agreed to retire it",
        "record.retirement_withdrawn": "withdrew the ask to retire it",
        "access.asked": "asked why someone may not open it",
        "record.deleted": "deleted", "record.restored": "restored", "record.read": "said what an agent wrote was read", "record.placed": "put in order", "record.moved": "moved to another place",
        "record.rekeyed": "gave another key", "record.handed_over": "put on another workflow", "record.workflow_changed": "moved as the workflow changed", "record.not_moved": "could not move", "record.kept_ours": "kept the text as it was changed here",
        "record.listed": "added to another space", "record.unlisted": "took out of another space",
        "file.added": "added a file", "file.commented": "added comments in a file", "booking.overbooked": "overbooked a slot", "event.received": "received an event",
        "run.stopped": "stopped this work", "step.withdrawn": "took back a step no longer needed", "step.sign_again": "asked for a signature again",
        "step.move_again": "asked for the move again",
        "step.timed_out": "went on, as the time to wait was over", "step.later": "goes on with a step later",
        "item.completed": "finished the work", "item.asked_again": "asked the agent to do the work again",
        "item.model_used": "used a model for the work", "item.blocked": "noted that nobody free to do the work may see it",
        "item.unstaffed": "noted that nobody can do the work", "gate.decided": "decided", "notice.closed": "closed a notice",
        "agent.parts": "did the work in parts", "agent.internet": "looked on the internet",
        "record.child": "made a record from this one", "record.assigned": "gave it to someone",
        "record.stayed": "left it with who had it", "record.owner_changed": "changed its owner", "record.rekeyed": "gave it another key",
        "screen.shown": "asked someone to fill in a screen", "mention.answered": "answered a mention",
        "mention.notice_skipped": "did not tell who mentioned the agent, as they are no longer here",
        "trigger.failed": "could not start the next work", "access.denied": "was refused",
    }

    def _activity(self, events, me) -> str:
        """Events as an activity feed in words, redacted for this viewer. Events about steps this member may not see
        fold into one line each run of them; event numbers and raw data are for policy owners (who audit)."""
        rows, memo = [], {}
        said = [s.get("events", {}) for _, s in reversed(hooks.editors(self.hub.pack))]   # (the one in use last: its words stand)
        words = {**{k: v for d in said for k, v in d.items()}, **self.FEED_WORDS}
        audit = self.hub.is_policy_owner(me)
        hidden = 0

        def fold():
            if hidden:
                rows.append(f'<li class="muted"><span class="av empty" aria-hidden="true">·</span><div class="body">'
                            f'{hidden} thing{"s" if hidden != 1 else ""} happened in steps you may not see.</div></li>')

        viewer = Viewer(self.hub, me)
        for ev in viewer.events(viewer.found(events)):
            data = {k: v for k, v in ev["data"].items() if k not in ("signed", "attested")}
            if data and set(data) <= {"hidden"}:  # all it would say is that it is hidden
                hidden += 1
                continue
            fold()
            hidden = 0
            signed = self._signed_badge(ev)
            cause = (f' · because of <a href="/track/{ev["cause"]}">#{ev["cause"]}</a>'
                     if ev["cause"] and audit else "")
            seq = f'<a href="/track/{ev["seq"]}">#{ev["seq"]}</a> · ' if audit else ""
            what = words.get(ev["action"], ev["action"].replace(".", " ").replace("_", " "))
            rows.append(f'<li>{self._av(ev["actor"])}<div class="body"><div><b>{e(self.member_name(ev["actor"]))}</b> '
                        f'{e(what)}{signed}</div><div class="meta">{seq}{self._at(ev["at"])}{cause}</div>'
                        + (self._event_words(ev, me, memo, raw=audit) if data else "") + "</div></li>")
        fold()
        return f'<ul class="activity">{"".join(rows)}</ul>' if rows else '<p class="muted">No activity yet.</p>'

    # ------------------------------------------------------------------------------------------ runs
    def _agent_work(self, wf) -> set[str]:
        """The steps of a workflow an agent of this hub could take as its members stand now
        (``Engine.agents_could``): the work its pages mark as an agent's to take."""
        could = self.hub.engine.agents_could
        return {s.id for s in wf.steps if could(s, wf)}

    STEP_KINDS = {"task": ("Task", "T"), "gate": ("Decision", "D"), "automation": ("Automation", "A"),
                  "wait": ("Wait", "W")}
    STEP_TONES = {"done": "success", "active": "inprogress", "waiting": "inprogress", "queued": "inprogress",
                  "running": "inprogress", "failed": "removed"}
    FLOW_W = 230  # a step's card: its width in the drawing, and about how many letters a line of its title takes
    FLOW_TITLE = 24

    def _flow_graph(self, wf, run=None, links=None, viewer=None, agents=()) -> dict:
        """The workflow as its diagram draws it (``window.NovaNodeGraph``'s plain data): a card for each step, a wire
        from each step it comes right after (``step_wires``), dashed into a step that runs only when something holds.
        With a run and a ``viewer``: a step the member may not see is drawn as one, without its title, condition or
        state (which branch ran is what it would tell). ``links``: ``{step: address}``, the card is that link.
        ``agents``: the steps an agent of the hub could take (``_agent_work``), marked so."""
        hide = {s.id for s in wf.steps if viewer and run and viewer.step_state(wf, run, s.id) is None}
        alias = {sid: f"hidden-{i + 1}" for i, sid in enumerate(s.id for s in wf.steps if s.id in hide)}
        name = lambda sid: alias.get(sid, sid)
        states = (viewer.run_steps(wf, run) if viewer else run["steps"]) if run else {}
        nodes, edges, heard = [], [], {}
        wires = step_wires(wf.steps)  # over the steps' own ids: a hidden step is still a link in the chain
        for s in wf.steps:
            hidden = s.id in hide
            title = "A step you may not see" if hidden else s.title or s.id
            word, letter = self.STEP_KINDS["task" if hidden else s.kind]
            role = "" if hidden or not s.role else self._role_words(s.role) or s.role
            when = None
            if not hidden and not (viewer and run and viewer.step_state(wf, run, s.id) == "if-needed"
                                   and not viewer.full(wf)):
                when = cond_words(wf, s.when, self.hub.record_type, s) or None
            timing = None if hidden else step_timing(s)
            ai = not hidden and s.id in agents
            state = None if hidden else (states.get(s.id) or {}).get("state")
            said = self.STEP_STATE.get(state, (state, ""))[0] if state else ""
            current = state in ("active", "waiting", "failed", "queued", "running")
            lines = [x for x in (" · ".join(x for x in (word, role) if x), said,
                                 f"only {when}" if when else "", timing or "") if x]
            heading = textwrap.wrap(title, self.FLOW_TITLE, max_lines=2, placeholder="…") or [title]
            label = ", ".join(x for x in (f"{word}: {title}", role, said, f"only {when}" if when else "", timing or "",
                                          "an agent here could do it" if ai else "",
                                          "where it is now" if current else "") if x)
            heard[label] = heard.get(label, 0) + 1
            if heard[label] > 1:  # two stops never go by one name
                label += f" ({heard[label]})"
            tip = f"{title} ({word.lower()}{', ' + role if role else ''})" \
                + (f" — runs {s.action}" if s.action and not hidden else "") \
                + (f" — only {when}" if when else "") + (f" — {timing}" if timing else "")
            node = {"id": name(s.id), "kind": "task" if hidden else s.kind, "w": self.FLOW_W,
                    "h": max(18, 15 * len(heading)) + 15 * len(lines) + 17, "title": heading, "lines": lines,
                    "mark": {"t": letter, "k": "task" if hidden else s.kind}, "label": label, "tip": tip}
            if ai:
                node["ai"] = True
            if state:
                node["tone"] = self.STEP_TONES.get(state, "default")
                node["dim"] = state == "skipped"
                node["current"] = current
            if links and not hidden and links.get(s.id):
                node["href"] = links[s.id]
            nodes.append(node)
            for a in wires[s.id]:
                wire = {"id": f"w{len(edges)}", "from": name(a), "to": name(s.id), "cond": bool(when)}
                if when:
                    wire["tip"] = f"only {when}"
                edges.append(wire)
        titles = ", ".join(n["tip"].split(" (")[0] for n in nodes)
        return {"nodes": nodes, "edges": edges, "label": "Workflow diagram: " + titles}

    @staticmethod
    def graph_html(graph: dict, *, wide: bool = False) -> str:
        """Where the page's script draws ``graph`` (``_flow_graph``, ``lifecycle_map``) with the node graph, whose
        script it loads then, from the address said here. Without scripts it is an empty, unseen element: the page
        says the same in words. ``wide``: a dialog that shows it is given more room."""
        data = json.dumps(graph, default=decimals.jsonable).replace("</", "<\\/")
        return (f'<div class="ng-host" data-graph-src="{e(vendor_url("nodegraph.js"))}"{" data-wide" if wide else ""}>'
                f'<script type="application/json">{data}</script></div>')

    def _flow(self, wf, run=None, links=None, legend=True, viewer=None) -> str:
        graph = self._flow_graph(wf, run, links, viewer, self._agent_work(wf))
        dim = '<span>a dashed box was not needed</span>' if any(n.get("dim") for n in graph["nodes"]) else ""
        leg = ('<div class="legend ng-key"><span><span class="ki task">T</span> something a person does</span><span>'
               '<span class="ki gate">D</span> a decision someone signs</span><span><span class="ki automation">A</span> '
               f'done automatically</span>{self.AGENT_KEY}<span>- - - only when needed</span>{dim}</div>') if legend else ""
        return self.graph_html(graph) + leg

    # the key to the mark on work an agent of the hub could take (``_agent_work``), in every diagram's legend
    AGENT_KEY = '<span><span class="badge agent">AI</span> marks work an agent here could do</span>'

    def _cond_html(self, wf, src: str, lead: str, step=None, me=None) -> str:
        """A condition as the workflow's page says it: its words ("only when the document is in review"), never the
        text as written; a policy owner (``me``) may open that text under "For builders"."""
        said = (cond_words(wf, src, self.hub.record_type, step) or f"when {src}").removeprefix("when ")
        raw = (f' <details class="builders"><summary class="muted">For builders</summary><code>{e(src)}</code></details>'
               if me is not None and self.hub.is_policy_owner(me) else "")
        return f'<span class="muted">{e(lead)}</span> {e(said)}{raw}'

    def _states_view(self, wf, marks: dict | None = None, me=None) -> str:
        """A workflow written as states and edges (nova/states.py), as its page shows it: where the record
        enters, then each state it stops in with the work done there, and each edge out of it: what the person
        chooses (or, on an automated state, when the record leaves that way), the automations that run on the way,
        and where it lands. ``marks`` (a record's own view of it): ``{"visited", "current", "taken"}``, the states
        that record has been in, the one it is in, and the edges it took, each said in a word beside its name."""
        shape = wf.shape
        marks = marks or {}
        agents = self._agent_work(wf)
        tones = {st["id"]: st.get("tone") for st in shape["states"]}
        names = {st["id"]: st.get("label") or self.human(st["id"]) for st in shape["states"]}

        def loz(sid):
            return f'<span class="loz {self.TONE_CLASS.get(tones.get(sid) or "", "default")}">{e(names.get(sid, sid))}</span>'

        def step_line(sid):
            st = wf.step(sid)
            bits = []
            if st.kind != "automation":
                who = self._role_name(st.role) if st.role else ""
                bits.append(f"by {e(who)}" if who else "")
                if st.id in agents:
                    bits.append('<span class="badge agent">an agent may do it</span>')
                if st.due:
                    rt = self.hub.record_type(wf.record) if wf.record else None
                    bits.append(e(f"within {duration_text(st.due)}" if wfmod.duration_seconds(st.due) is not None
                                  else f"due {wfmod.due_words(st.due, rt and {f['name']: f['label'] for f in rt.fields})}"))
                if getattr(st, "priority", None) == "urgent":
                    bits.append('<span class="badge urgent">urgent</span>')
            if st.kind == "wait" and step_timing(st):  # how long it waits, or when it gives up
                bits.append(e(step_timing(st)))
            when = (" " + self._cond_html(wf, st.when, "only when", st, me)
                    if st.when and st.kind != "automation" else "")
            kind = {"task": "task", "gate": "gate"}.get(st.kind, "automation")
            letter = {"task": "T", "gate": "D"}.get(st.kind, "A")
            return (f'<li><span class="ki {kind}">{letter}</span> {e(st.title)}'
                    f'{(" <span class=muted>· " + " · ".join(b for b in bits if b) + "</span>") if any(bits) else ""}'
                    f'{when}</li>')

        def edge_block(edge, automated=False):
            cond = ""
            if edge.get("when"):
                cond = (f'<div class="wf-cond">'
                        f'{self._cond_html(wf, edge["when"], "when" if automated else "offered only when", None, me)}</div>')
            elif automated:
                cond = '<div class="wf-cond muted">otherwise</div>'
            dos = []
            for sid in edge.get("steps", []):
                st = wf.step(sid)
                line = f'<span class="ki automation">A</span> {e(st.title)}'
                own = next((a for a in edge["do"] if a.get("id") == sid), {})
                if own.get("when"):
                    line += " " + self._cond_html(wf, own["when"], "only when", st, me)
                if own.get("to"):
                    line += f' <span class="muted">and sends it to</span> {loz(own["to"])}'
                dos.append(f"<li>{line}</li>")
            lands = (f'{loz(edge["to"])}' if edge.get("to") else "")
            took = edge["id"] in (marks.get("taken") or ())
            return (f'<li class="wf-edge{" taken" if took else ""}"><div class="wf-edge-head">'
                    f'<span class="wf-edge-name">{e(edge["label"])}</span>'
                    f' <span class="wf-arrow" aria-label="goes to">→</span> {lands}'
                    f'{" <span class=wf-mark>taken</span>" if took else ""}</div>{cond}'
                    + (f'<ul class="wf-do">{"".join(dos)}</ul>' if dos else "") + "</li>")

        edges, finished = {x["id"]: x for x in shape["edges"]}, set(self.hub.finished_in(wf))
        out = [f'<div class="wf-state wf-entry"><div class="wf-state-head"><span class="muted">Enters</span></div>'
               f'<ul class="wf-edges">{edge_block(shape["start"])}</ul></div>']
        for st in shape["states"]:
            work = "".join(step_line(w) for w in st["work"])
            if st.get("automated"):
                how = "Automated: it moves on by itself, by the first way out whose condition holds"
            elif st["id"] in finished:
                how = "The work is finished here"
            elif len(st["out"]) > 1:
                how = "The person who does the work chooses the way out"
            elif st["out"]:
                how = "Once the work is done it moves on" if st["work"] else ""
            else:
                how = "Nothing leads out of it"
            ways = "".join([*(edge_block(edges[x], st.get("automated")) for x in st["out"]),
                            *(edge_block(x) for x in shape.get("pull_backs") or [] if x["from"] == st["id"]),
                            *(edge_block(x) for x in shape.get("automation_edges") or [] if x["from"] == st["id"])])
            mark = ('<span class="wf-mark now">it is here</span>' if st["id"] == marks.get("current") else
                    '<span class="wf-mark">been here</span>' if st["id"] in (marks.get("visited") or ()) else "")
            out.append(f'<div class="wf-state{" visited" if mark else ""}" id="state-{e(st["id"])}">'
                       f'<div class="wf-state-head">{loz(st["id"])} {mark}'
                       f' <span class="muted">{e(how)}</span></div>'
                       + (f'<p class="muted">{e(st["help"])}</p>' if st.get("help") else "")
                       + (f'<ul class="wf-work">{work}</ul>' if work else "")
                       + (f'<ul class="wf-edges">{ways}</ul>' if ways else "") + "</div>")
        return f'<div class="wf-states">{"".join(out)}</div>'

    def page_run(self, req, rid):
        """Work about a record is worked on the record's page: there it goes, to its work (303). Work about no
        record (or a record of a type this member may not read) keeps this page: where it is and its steps."""
        me, hub = req["me"], self.hub
        run = self._run_for(me, rid)
        ref = run.get("record")
        if ref and "/" in ref:
            hub.require_reach(me, ref)  # a run about a record out of reach is refused as the record is
        if ref and "/" in ref and self._may_read(me, ref.split("/", 1)[0]):
            raise Redirect(self.run_href(run))
        self._note_run_view(me, run)
        wf, _ = hub.workflow_of(run)
        viewer = Viewer(hub, me)
        rows, links, unseen = [], {}, 0
        shown_steps = viewer.run_steps(wf, run)
        named = viewer.run_names_kept(run)  # it names a record out of their reach: none of its words is theirs
        for s in wf.steps:
            if s.id not in shown_steps:  # not theirs to see: not its title, not whether it ran
                unseen += 1
                continue
            st = {**run["steps"][s.id], **shown_steps[s.id]} if shown_steps[s.id]["state"] != "if-needed" \
                else shown_steps[s.id]
            out = viewer.step_output(wf, run, s.id)
            if st.get("item"):
                links[s.id] = f'/items/{st["item"]}'
            detail = ""
            if st["state"] == "done" and isinstance(out, dict) and viewer.run_withheld(run):
                detail = f'<div class="muted">{e(viewer.run_withheld(run))}</div>'
            elif st["state"] == "done" and isinstance(out, dict) and named:
                detail = ""
            elif st["state"] == "done" and (kept_of := viewer.record_kept(run, s.id)):
                detail = f'<div class="muted">result needs access to: {e(", ".join(kept_of))}</div>'
            elif st["state"] == "done" and isinstance(out, dict):
                ok, missing = viewer.step_visible(wf, s.id)
                if ok:
                    shown = {k: v for k, v in out.items() if k not in ("by", "by_kind", "by_name", "event", "signature")}
                    if out.get("by_kind") == "agent" and s.kind == "gate":
                        shown = {"decided by": f"{self.member_name(out['by'])} (an agent)", **shown}
                    shown = without_kept(hub, me, shown, self.reach_of(me)) or {}  # not what names a record out of reach
                    detail = (f"<details><summary class='muted'>result</summary>{self._values(shown)}</details>"
                              if shown else "")
                else:
                    detail = f'<div class="muted">result needs access to: {e(", ".join(missing))}</div>'
            if st.get("error"):
                detail = (f'<div class="error">{e(viewer.run_withheld(run) or ("This step did not go through" if named
                                                                                 else st["error"]))}</div>')
                if st["state"] == "failed" and run["status"] == "running" and hub.is_policy_owner(me):
                    detail += (f'<form method="post" action="/runs/{rid}/steps/{e(s.id)}/retry" class="inline">'
                               f'<input name="reason" placeholder="what was fixed" aria-label="What was fixed" '
                               f'required><button>Retry this step</button></form>')
            title = (f'<a href="/items/{e(st["item"])}">{e(s.title)}</a>' if st.get("item") else e(s.title))
            key = f'<span class="key">{self._key(st["item"])}</span>' if st.get("item") else ""
            cond = (f"only {cond_words(wf, s.when, self.hub.record_type, s)}" if s.when and viewer.full(wf) else "")  # the lozenge says "if needed"
            meta = " · ".join(x for x in [self._role_words(s.role) if s.role else "", cond] if x)
            rows.append(f'<div class="row{" skipped" if st["state"] == "skipped" else ""}">{self._ki(s.kind)}{key}'
                        f'<div class="t">{title} <span class="muted">{e(meta)}</span>{detail}</div>'
                        f'{self._av(st["by"]) if st.get("by") else ""}{self._loz(self.STEP_STATE, st["state"])}</div>')
        if unseen:
            missing = viewer.missing(visibility_classes(wf))
            kinds = " and ".join(self._class_name(c).lower() for c in missing) or "restricted"
            rows.append(f'<div class="row muted"><div class="t">{unseen} more step{"s" if unseen != 1 else ""} '
                        f'{"are" if unseen != 1 else "is"} kept from you: '
                        f'{"they show" if unseen != 1 else "it shows"} {e(kinds)} information.</div></div>')
        events = list(reversed(hub.track.list(run_id=rid, limit=500)))
        actions = ""
        if run["status"] == "running" and (run["started_by"] == me["id"] or hub.is_policy_owner(me)):
            actions = (f'<details class="cancel-work"><summary class="btn subtle">Cancel this work…</summary>'
                       f'<form method="post" action="/runs/{rid}/cancel" class="inline"><label>Why it is cancelled{REQ} '
                       f'<input name="reason" required></label> <button class="danger">Cancel this work</button>'
                       f'</form></details>')
        dl = [("Status", self._loz(self.RUN_STATUS, "failed" if run.get("failed") else run["status"])),
              ("Workflow", self._workflow_html(run, wf))]
        about = run["subject"] if run.get("subject") and run["subject"] != run.get("record") else run.get("record")
        sc = self.subject_cfg(about)
        if sc:
            dl.append((sc["label"], self._ref_html(me, about) or e(sc["label"])))
        dl += [("Started by", self.who(run["started_by"])), ("Created", self._at(run["created_at"])),
               ("Updated", self._at(run["updated_at"]))]
        if run.get("root_event") and hub.is_policy_owner(me):  # the audit trail: for who audits
            dl.append(("Caused by", f'<a href="/track/{run["root_event"]}">event #{run["root_event"]}</a>'))
        details = ('<aside class="details"><h3>Details</h3><dl>'
                   + "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in dl) + "</dl></aside>")
        main = (self._pass_strip(me, run) + self._run_head(me, run, wf, shown_steps)
                + f'<div class="section"><h2>Workflow</h2>{self._flow(wf, run, links, viewer=viewer)}</div>'
                f'<div class="section"><h2>Steps</h2><div class="subtasks">{"".join(rows)}</div></div>'
                f'<div class="section"><h2>Activity</h2>{self._activity(events, me)}</div>')
        return self.layout(req, self._run_heading(me, run, wf), f'<div class="issue wide"><div>{main}</div>{details}</div>',
                           crumbs=[("/runs", "All work"), self._workflow_of(run, wf)], actions=actions)

    def _comment_workflow_href(self) -> str:
        """Where a comment's own workflow is drawn (``live.comment_workflow``). An organization that has a workflow of that id
        from before keeps its page: Nova's is then at the mention's."""
        return f"/workflows/{MENTION_WORKFLOW if self.hub.versions(COMMENT_WORKFLOW) else COMMENT_WORKFLOW}"

    @staticmethod
    def _is_mention(run) -> bool:
        """Whether a run carries the notice of a mention: on every page that is a step, Told, of a comment's workflow,
        whatever the mention was made in. The run itself keeps the id ``mention``."""
        return run.get("version") == 0 and run["workflow_id"] == MENTION_WORKFLOW

    def _workflow_of(self, run, wf) -> tuple[str, str]:
        """The page and the title of the workflow a run is on."""
        if self._is_mention(run):
            return self._comment_workflow_href(), comment_workflow().title
        return f"/workflows/{wf.id}", wf.title

    def _workflow_html(self, run, wf) -> str:
        """The workflow a run is on, linked, with the version it runs (Nova's own has none) or, for a mention, its step."""
        href, title = self._workflow_of(run, wf)
        more = " · Told" if self._is_mention(run) else f' v{run["version"]}' if run["version"] else ""
        return f'<a href="{e(href)}">{e(title)}</a>{more}'

    def _mentioned_in(self, me, run) -> str:
        """What a mention was made in, for its notice, linked: a comment on the record leads there; a comment inside a file
        is the file's own, so it names the file and leads to the record. Empty for any other notice, and where the record is
        kept from ``me``."""
        row = self.hub.db.mentions.get((run.get("ctx") or {}).get("mention") or "")
        if not row or Viewer(self.hub, me).run_names_kept(run):
            return ""
        at = str(row.get("anchor") or "")
        if at.startswith("file:"):
            named = row.get("file") and not mentions_of(self.hub).field_hidden(me, row)
            words = f'a comment in the file {row["file"]}' if named else "a comment in its file"
        elif at.startswith("c-"):
            words = "a comment"
        elif at.startswith("step:"):   # given to an agent by a step of the record's workflow
            return ""
        else:
            words = "its text"
        return f'<a href="{e(self.run_href(run))}">{e(words)}</a>'

    def _run_heading(self, me, run, wf) -> str:
        """A run page's title: the work and whom it is about ("Appointment request: Ellen MacLeod (born …)") when this
        member may read who that is, else the work alone; never the record's summary, which the head shows once."""
        about = run.get("subject") or run.get("record")
        title = self.hub.run_title(me, {**run, "record": about}) if about else wf.title
        n = self._pass_number(run) if run.get("record") else 1  # a record walked more than once: which time
        return f"{title}, {self._ordinal(n)} time" if n > 1 or (run.get("record") and self._next_pass(run)) else title

    def _run_head(self, me, run, wf, shown_steps) -> str:
        """The top of a run's page, in words: the record it walks and its state, where the work is now (even at a step
        this member may not see, said as such), who holds it and how late, what is waiting beside it, what comes
        next."""
        hub, eng = self.hub, self.hub.engine
        viewer = Viewer(hub, me)
        lines = []
        if run.get("record") and "/" in run["record"]:
            rtype, rid = run["record"].split("/", 1)
            rt = hub.record_type(rtype)
            try:
                r = hub.face_of(me, hub.records.read(rtype, rid))
            except HubError:
                r = None
            field = ((rt.lifecycle or {}).get("field") if rt else None)
            state = rt.state_label(r.get(field)) if r and field and self._may_read(me, rtype) else ""
            words = e(rt.label) if rt else e(rtype)
            lines.append(("About", f'<a href="{e(self.record_href(run["record"]))}">{words}</a>'
                          + (f' <span class="loz">{e(state)}</span>' if state else "") if hub.ref_told(me, run["record"], viewer.reach()) else
                          f'<span class="muted">{e(noticesmod.RECORD)}</span>'))
        if run["status"] != "running":
            lines.append(("Status", self._loz(self.RUN_STATUS, "failed" if run.get("failed") else run["status"]) + self._pass_outcome_words(me, run)))
        item = eng.wait_given(me, eng.item(run["item"])) if run.get("item") and hub.db.items.get(run["item"]) else None
        at = None
        if run["status"] == "running" and item and item["status"] in ("open", "claimed", "held", "waiting"):
            at = item.get("step_id")
            step = next((s for s in wf.steps if s.id == at), None)
            stopped = next((s for s in wf.steps if ((run.get("steps") or {}).get(s.id) or {}).get("state") == "failed"), None)
            if not at and (stopped is None or stopped.id in shown_steps):   # it is at no step: it has not reached one yet, or its first failed
                now = (f'<b>{e(stopped.title)}</b> {self._loz(self.STEP_STATE, "failed")}' if stopped else
                       '<span class="muted">It has not reached a step yet</span>')
            elif step and at in shown_steps and self.may_see_item(me, item, run):
                now = (f'<span class="key">{self._key(item["id"])}</span> '
                       f'<a href="/items/{e(item["id"])}"><b>{e(step.title)}</b></a>')
            else:
                missing = viewer.step_visible(wf, at)[1] if step else []
                kinds = " and ".join(self._class_name(c).lower() for c in missing)
                now = (f'<b>{schema.a_an(e(kinds))} step</b> <span class="muted">(kept from you)</span>' if kinds
                       else '<b>a step you may not see</b>')
            lines.append(("Now", now + (self._urgency(item) if item["status"] != "waiting" else "")))
            if not at and stopped:
                lines.append(("Assignee", '<span class="muted">Nobody, until it is tried again</span>'))
            elif item["status"] == "waiting":
                lines.append(("Assignee", f'<span class="muted">Nobody: it waits for</span> '
                                         f'{e(item.get("waiting") or "the workflow to go on")}'))
            else:
                lines.append(("Assignee", self.holder_html(item)))
        if run["status"] == "running":
            beside = [s for s in wf.steps if s.id in shown_steps and s.id != at
                      and shown_steps[s.id]["state"] in ("waiting", "active", "queued", "running")]
            for s in beside:
                lines.append(("Also", f'{e(s.title)} {self._loz(self.STEP_STATE, shown_steps[s.id]["state"])}'))
            nxt = [s for s in wf.steps if s.id in shown_steps and shown_steps[s.id]["state"] == "pending"][:2]
            if nxt:
                lines.append(("Next", e(", then ".join(s.title for s in nxt))))
        if not lines:
            return ""
        rows = "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in lines)
        extra = (self._blocked_html(item) if item else "") + (
            self._wait_records_html(me, run, next((s for s in wf.steps if s.id == at), None))
            if run["status"] == "running" else "")
        return f'<div class="card run-head"><dl class="run-now">{rows}</dl>{extra}</div>'

    # ------------------------------------------------------------------------------------------ workflows
    def _propose_form(self, source, note="", problems=None, unnamed=None, begun=None, new=False) -> str:
        probs = ("<div class='error'><ul>" + "".join(f"<li>{e(p)}</li>" for p in problems) + "</ul></div>") if problems else ""
        actions = ", ".join(sorted(self._actions()))
        return (f'{probs}<form method="post" action="/workflows/propose" class="card">{self._begun_field(begun)}{NEW_FIELDS if new else ""}<label>Workflow (JSON)'
                f'<textarea name="source" rows="28" class="code" spellcheck="false">{e(source)}</textarea></label>'
                f'<label>What changes, and why<input name="note" value="{e(note)}" required></label>'
                f'<small>Actions available to automations: {e(actions)}. Groups: '
                f'{e(", ".join(sorted(self.hub.pack.role_ids())))}.</small>'
                + (self._unnamed_html(unnamed) if unnamed else "") + '<button>Propose</button>'
                + (self._naming_button(unnamed["choices"], "secondary") if unnamed and unnamed["choices"] else "")
                + '<button class="secondary" name="keep" value="1" formnovalidate>Keep as a draft</button></form>')

    def _actions(self):
        from ..engine import core_actions
        return core_actions(self.hub.pack) | set(self.hub.pack.actions if self.hub.pack else {}) | self.hub.own_action_keys()

    def _action_catalog(self) -> list[dict]:
        """Every action a step may name, for the editor: ``{id, title, source, params, open}``, and ``asks``, the record types it asks Nova for
        while it runs, each with its words, which the step names in ``reads``. ``source`` says where it comes
        from (``core``, ``module``: a module's, a connector's or an overlay's, ``own``: one of the organization's own); ``params``
        are the declared parameters (field specs), ``None`` when it declares none (the editor keeps its JSON box);
        ``open``: it keeps any name it is given."""
        from ..engine import CORE_ACTION_OPEN, CORE_ACTION_WORDS
        pack = self.hub.pack
        out = []
        own = self.hub.own_action_keys()
        for aid in sorted(self._actions()):
            if aid in own:  # a record: its title and declared parameters are its own
                try:
                    a = self.hub.action(actionsmod.id_of(aid))[0]
                except NotFound:
                    continue
                out.append({"id": aid, "title": a.title, "from": self.hub.action_origin(aid), "source": "own" if aid.startswith(actionsmod.PREFIX) else "module", "open": False,
                            "params": [self._param_said(spec) for spec in a.params] or None,
                            **({"output": [{k: v for k, v in spec.items() if k in ("name", "label", "type", "list")} for spec in a.output]} if a.output else {}),
                            **{k: [[t, self.hub.records_words(t)] for t in named]
                               for k, named in (("asks", a.asks), ("changes", list(dict.fromkeys([*a.change, *a.comments, *a.move])))) if named},
                            **({"also": a.writes_in_words()} if a.comments or a.tell_groups or a.tell_people or a.move else {})})
                continue
            specs, is_open = pack.action_param_specs(aid) if pack else (None, False)
            out.append({"id": aid, "title": CORE_ACTION_WORDS.get(aid) or aid, "from": self.hub.action_origin(aid),
                        "source": "core" if aid in CORE_ACTION_WORDS else "module",
                        "params": [self._param_said(spec) for spec in specs] if specs is not None else None,
                        "open": bool(is_open or aid in CORE_ACTION_OPEN),
                        # a module's says no more of an output than its type, so its form is the one it calls ``form``
                        **({"forms": [["form", "Form"]]} if pack and any(x.get("name") == "form" and x.get("type") == "json"
                                                                      for x in pack.action_outputs.get(aid) or ()) else {})})
        return out

    def _param_said(self, spec: dict) -> dict:
        """An action's parameter as the editor is told of it: a record's ``of`` as the types it may be of, those under each too."""
        out = {k: v for k, v in spec.items() if k in PARAM_KEYS}
        of = out.get("of")
        if of is not None:
            of = [of] if isinstance(of, str) else list(of)
            out["of"] = of if "*" in of else self.hub.concrete(of)
        return out

    def _record_fields(self, me) -> dict:
        """The fields of each record type the person may pick as a workflow's record (the same types the editor's About list
        offers), as ``{type: [{name, label, type}]}`` (``list: true`` on a field that holds a list): for an ``object``
        parameter such as ``set`` to pick its keys from, and for a step's due date and assignee. A
        field the person is not offered is left out (:meth:`~nova.hub.Hub.fields_not_named`)."""
        hub = self.hub
        types = hub.record_types()
        out = {}
        for t in self._workflow_types(me):
            rt = types.get(t["id"])
            if rt is None:
                continue
            hidden = {f["path"] for f in hub.fields_not_named(me, rt)}
            out[rt.id] = [{"name": f["path"], "label": f.get("label") or f["name"], "type": f.get("type", "string"),
                           **({"list": True} if f.get("list") else {}),
                           **({"agents": True} if f.get("agents") else {}),
                           **({"choices": f["choices"], "labels": f.get("labels") or {}} if f.get("choices") else {}),
                           **({"target": f["target"]} if f.get("target") else {})}
                          for f in rt.fields if "*" not in f["path"] and f["path"] not in hidden]
        return out

    def _workflow_places(self, me) -> dict:
        """Where the record a workflow's start makes may be kept, for each type the About list offers that is kept in a space or a
        folder: ``{type: {field, options: [[reference, path]], more}}``. The places are those the person may read."""
        out, types, index = {}, self.hub.record_types(), self.hub.places(me)   # the places are read once, for all the types
        for t in self._workflow_types(me):
            owner = (rt := types.get(t["id"])) is not None and rt.owner
            if not owner or not self._is_place_field(owner):
                continue
            options, more = self._place_options(me, {**owner, "makes": rt.id}, [], None, index=index)
            out[rt.id] = {"field": owner["path"], "options": options, "more": more}
        return out

    def api_workflow_places(self, req):
        """Where a workflow's start may make its record: asked for by the editor when the start is opened."""
        return {"places": self._workflow_places(req["me"])}

    def _workflow_screens(self, me) -> dict:
        """The screens the records of each type the About list offers have, for a way out or a piece of work that asks one."""
        types = self.hub.record_types()
        return {t["id"]: self.hub.screen_names(rt) for t in self._workflow_types(me) if (rt := types.get(t["id"])) is not None}

    def _screen_origins(self, me) -> dict:
        """Where each screen that ``_workflow_screens`` names came from, by type."""
        types = self.hub.record_types()
        return {t: {n: self.hub.type_screen_origin(types[t], n) for n in names} for t, names in self._workflow_screens(me).items()}

    def _workflow_types(self, me) -> list[dict]:
        """The record types a workflow may be about, for the editor's About list: every type of the organization the
        person may name (:meth:`~nova.hub.Hub.may_name_type`), the main subject first. A person who is not known (a read-only
        page) is offered the main subject only."""
        hub = self.hub
        if me is None:
            return [{"id": self.main["type"], "label": self.main["label"], "about": schema.a_an(schema.mid_sentence(self.main["label"]))}] \
                if self.main else []
        main = self.main["type"] if self.main else None
        apart = hub.types_not_automated()   # nothing is automated on how the organization works
        rts = [t for t in hub.record_types().values() if (not t.abstract or names_all(t)) and t.id not in apart and hub.may_name_type(me, t.id)]
        rts.sort(key=lambda t: (t.id != main, t.label.lower()))
        # "about": the phrase for the About list ("an agency", "a proposal"), made here, once, so one rule gives the article
        return [{"id": t.id, "label": t.label, "about": schema.a_an(schema.mid_sentence(t.label)), "from": hub.origin("type", t.id)} for t in rts]

    def _family_about(self, me, wid: str | None) -> dict:
        """The type a workflow is about that the About list does not offer, for it stands for the kinds under it: {its id: the phrase}."""
        about = next((d["workflow"].record for d in self.hub.workflows() if d["workflow"].id == wid), None) if me and wid else None
        rt = self.hub.record_types().get(about)
        return {rt.id: schema.a_an(schema.mid_sentence(rt.label))} if rt is not None and rt.abstract else {}

    def _followed_states(self, rt) -> list:
        """The states of a type that lists none of its own (#768), as ``[[state, words]]``: those of the workflows its records
        follow, by label, with a workflow's title behind a label where the workflows do not name a state alike."""
        titles = {d["workflow"].id: d["workflow"].title for d in self.hub.workflows()}
        found = self.hub.states_by_workflow(rt)
        said: dict = {}
        for own in found:
            for st in own.states():
                said.setdefault(st, {}).setdefault(own.state_label(st), []).append(titles.get(own.states_by, own.states_by))
        return [[st, next(iter(by)) if len(by) == 1 else ", ".join(f"{words} ({' / '.join(whose)})" for words, whose in by.items())]
                for st, by in said.items()]

    def _catalog(self, me=None, wid: str | None = None) -> dict:
        from ..engine import CORE_PROVIDER_WORDS, CORE_PROVIDERS
        from ..states import ON
        from ..web_access import outside_of
        from . import flow_details as said
        pack = self.hub.pack
        return {
            # what a state and an edge may say, with the words the workflow's page has for it
            "on": list(ON.items()), "contents": list(said.CONTENTS_SAID.items()),
            "words": {"contents_go_on": said.CONTENTS_GO_ON_SAID, "signatures": said.SIGNATURES_SAID, "out_of_use": said.OUT_OF_USE_SAID,
                      "escalation": said.ESCALATION_SAID, "writes": said.WRITES_SAID, "drop_revision": said.DROPS_SAID},
            "types": self._workflow_types(me), "said": self._family_about(me, wid),
            "roles": [{"id": r["id"], "name": r.get("name", r["id"]), "from": self.hub.origin("group", r["id"])} for r in self.hub.roles()],
            "skills": {s.id: {"id": s.id, "title": s.title, "output": [f["name"] for f in s.output], "from": self.hub.origin("skill", s.id)}
                       for s in self.hub.skills_now().values()},
            "actions": self._action_catalog(),
            "checks": self.hub.start_checks(),
            "context_actions": [{**a, "from": self.hub.action_origin(context_actions.key_in(a["value"]))} for a in context_actions.offered(self.hub)],
            "record_fields": self._record_fields(me),
            "record_schemes": {t["id"]: rt.scheme for t in self._workflow_types(me) if (rt := self.hub.record_type(t["id"])) is not None},
            "people": person_paths.offered(self.hub),
            "members": [[c.value, c.words, c.line] for c in self.people_to_choose(self.member_choices({"agents": True}))] if me else [],
            "persons": [m["id"] for m in self.member_choices({})] if me else [],   # those of them who are people
            "record_states": {t["id"]: [[st, rt.state_label(st)] for st in rt.states()]
                              for t in self._workflow_types(me) if (rt := self.hub.record_type(t["id"])) is not None and rt.states()},
            "followed_states": {t["id"]: said for t in self._workflow_types(me)
                                if (rt := self.hub.record_type(t["id"])) is not None and not rt.states() and (said := self._followed_states(rt))},
            "providers": sorted(set(CORE_PROVIDERS) | set(pack.providers if pack else {})),
            "provider_words": {**CORE_PROVIDER_WORDS, **(pack.provider_words if pack else {})},
            "outside_providers": sorted(outside_of(pack)) if pack else [],
            "sources": source_words.offer_types(self.hub, me) if me else [],
            "provider_from": {p: self.hub.origin("provider", p) for p in (pack.providers if pack else [])},
            "screen_from": self._screen_origins(me),
            "screen_acts": self.workflow_screens(me, self._workflow_types(me)) if me else {},
            "data_classes": [{"id": d["id"], "name": d.get("name", d["id"])} for d in (pack.all_data_classes() if pack else [])],
            "subject": self.main["type"] if self.main else "", "subject_label": self.main["label"] if self.main else "",
            "subject_about": schema.a_an(schema.mid_sentence(self.main["label"])) if self.main else "",
            "blocks": {b["block"].id: {"id": b["block"].id, "title": b["block"].title, "from": self.hub.origin("block", b["block"].id), "runtime": b["block"].runtime,
                                       "kind": b["block"].step_kind, "capability": b["block"].capability,
                                       "active": b["row"]["version"] is not None,
                                       "inputs": [{k: f.get(k) for k in ("name", "type", "required", "default", "help",
                                                                          "choices")} for f in b["block"].inputs],
                                       "outputs": [f["name"] for f in b["block"].outputs]}
                       for b in self.hub.blocks()},
        }

    def _lifecycle_starters(self, me) -> dict:
        """What a workflow about each type of the About list starts from, for one with states of its own that follows no workflow
        yet (``workflow_editor.from_lifecycle``)."""
        reads = {css: tone for tone, css in self.TONE_CLASS.items() if tone != "waiting"}
        types = self.hub.record_types()
        out = {t["id"]: from_lifecycle(rt, lambda st, rt=rt: reads.get(self._state_tone(st, rt)))
               for t in self._workflow_types(me) if (rt := types.get(t["id"])) is not None}
        return {tid: d for tid, d in out.items() if d}

    def page_workflow_new(self, req):
        """Create workflow: an empty one, or (``?copy=<id>&name=<name>``) a copy of one in force. Nothing is kept until it is
        proposed or kept as a draft."""
        me, wid, name = req["me"], req["query"].get("copy", ""), " ".join(req["query"].get("name", "").split())[:100]
        if not wid or not name:
            return self.page_workflow_edit(req, None)
        of = self._workflow_copy_sources(me).get(wid)
        if of is None:
            raise NotFound(f"there is no workflow {wid!r} to copy")
        source, said = self._workflow_copy(of, name)
        try:
            self.hub.check_workflow(source, member=me)
            problems = []
        except wfmod.DefinitionError as exc:
            problems = exc.problems
            said += " Below is what cannot come along as it is: change it or take it out before you propose."
        return self.page_workflow_edit(req, None, source=source, note=f"A copy of {of.title}", problems=problems, copied=said)

    def _workflow_copy_sources(self, me: dict) -> dict:
        """The workflows ``me`` may start a copy of: those in force that are not kept from them."""
        hub = self.hub
        return {w["workflow"].id: w["workflow"] for w in hub.workflows()
                if not hub.kept_from(me, hub.definition_ref("workflow", w["workflow"].id))}

    def _workflow_copy(self, of, name: str) -> tuple[str, str]:
        """``(text, what the editor says of it)``: a new workflow called ``name`` with the states, ways and steps of ``of``,
        under an id of its own. What it says of its record type's records (``nova/workflow_says.py``) is left out, and who may
        start and move it is no part of its text."""
        hub, doc = self.hub, remarks.raw(self.hub.workflow(of.id)[1]["source"])
        claims = {"usual": "that records of its type usually follow it", "only_makes": "that only it makes some records",
                  "stands_in": "that it runs in another's place", "change_kind_by": "who changes the kind of a record",
                  "agent_drafts": "whether an agent may be asked for a draft"}
        left = [words for key, words in claims.items() if doc.pop(key, None) not in (None, False, {})]
        doc.pop("remark", None)   # (it is about the one copied)
        made = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        if not wfmod.ID.fullmatch(made):
            made = f"workflow-{made}".rstrip("-")
        free = made
        for n in itertools.count(2):
            if not (hub.versions(free) or free in wfmod.RESERVED_IDS or hub._own_id_problems(free)):
                break
            free = f"{made}-{n}"
        said = (f"A copy of {of.title}, as a workflow of its own. Not copied: who may start it and who takes each way out"
                f"{''.join(f', {x}' for x in left)}. Set who may on its Access tab once it is in force: until then each way out waits "
                "for whoever may move such records.")
        if of.event or of.schedule:
            said += f" It also starts by itself, as {of.title} does: change that in Workflow settings if it should not."
        return editor_text({**doc, "id": free, "title": name}), said

    def _workflow_copy_form(self, me: dict) -> str:
        """On Create workflow: start from a copy of a workflow in force."""
        sources = sorted(self._workflow_copy_sources(me).values(), key=lambda wf: wf.title.lower())
        if not sources:
            return ""
        rows = "".join(f'<option value="{e(wf.id)}">{e(wf.title)}</option>' for wf in sources)
        return ('<details class="wf-copy"><summary>Start from a copy of…</summary><form method="get" action="/workflows/new" '
                f'class="card stack"><label>Workflow<select name="copy" required>{rows}</select></label>'
                '<label>Name of the new one<input name="name" required maxlength="100"></label>'
                '<div class="filters"><button>Make the copy</button></div></form></details>')

    def _new_workflow(self, me) -> str:
        """The workflow a new one starts from, in this organization's words: about its subject, with no states. Who starts it and
        who takes each way out are set on its Access tab once it is in force."""
        source = NEW_WORKFLOW.replace("SUBJECT", self.main["type"] if self.main else "")
        if not self.main:  # about nothing in particular: the workflow names no record type
            source = source.replace('  "record": "",\n', "")
        return source

    def page_workflow_edit(self, req, wid, *, source=None, note="", problems=None, copied=""):
        copying = self._workflow_copy_form(req["me"]) if not wid and source is None else ""
        begun = self._begun(req, "workflow", wid)
        if source is None:
            if wid:
                versions = self.hub.versions(wid)
                if not versions:
                    raise NotFound(f"there is no workflow {wid!r}")
                source, note, _ = self._draft_opened(req, "workflow", wid)
                if source is None:
                    try:
                        source = self.hub.workflow(wid)[1]["source"]
                    except NotFound:
                        source = next(v for v in versions if v["status"] != "draft")["source"]
                source = remarks.shown(source)   # one stored before JSON is shown as JSON
            else:
                source = self._new_workflow(req["me"])
        problems = self.told(problems or [])
        if req["query"].get("plain"):
            return self.layout(req, "Edit workflow", self._draft_said(req["me"], "workflow", wid, begun) + self._propose_form(
                source, note, problems, self._draft_unnamed(req["me"], source), begun, new=not wid))
        try:
            data = remarks.raw(source)  # with its remarks: the diagram carries them as any key it has no control for
        except remarks.TextError:
            data = None
        old = is_old_form(data)  # a list of steps: the diagram edits states and edges, so it is never converted
        visual = data is not None and not old
        starters = self._lifecycle_starters(req["me"])
        boot = json.dumps({"data": data if visual else None, "problems": problems or [],
                           "catalog": {**self._catalog(req["me"], wid), "gates": self.gate_catalog(req["me"], wid),
                                       "screens": self._workflow_screens(req["me"])},
                           "gate_words": self.gate_words(data) if visual else {},
                           "places": self._places(req["me"], data, problems or []),
                           "words": condition_words([data if visual else {}, starters]), "old": old,
                           "source_words": source_words.said_in(self.hub, req["me"], data) if visual else {},
                           "agent_work": self._draft_agent_work(source) if visual else [],
                           "unnamed": self._draft_unnamed(req["me"], source), "warnings": self._draft_warnings(source),
                           "starters": starters, "starter": None if wid else remarks.raw(self._new_workflow(req["me"])),
                           "locked_id": bool(wid), "taken": [] if wid else sorted(self._open_workflows(req["me"])), "graph": f"nova.graph-edit.{wid or ''}"},  # dragged places, the editor's own
                          default=str).replace("</", "<\\/")
        title = "Create workflow"
        crumbs = [("/workflows", "Workflows")]
        name = data.get("title", wid) if isinstance(data, dict) else wid
        if wid:
            title = f"Edit: {name}"
            crumbs.append((f"/workflows/{wid}", name))
        old_note = ('<div class="section-msg warning" id="wf-old" role="note"><p><strong>This workflow is written in the old form, '
                    'as a list of steps.</strong> The diagram edits a workflow written as states and the ways out of '
                    'them, so it does not open this one, and it does not convert it for you. Edit it as text: '
                    '<a href="?plain=1">open the text editor</a>, or use the Text tab above.</p></div>') if old else ""
        body = (
            '<p class="muted">Lay out the states a record moves through, the work done in each, and the ways out. '
            f'Your change is a proposal: {self.hub.who_approves_words()} approves it before any new run uses it.</p>'
            + (f'<div class="flash info" role="status"><p>{e(copied)}</p></div>' if copied else "") + copying +
            f'{self._usual_said(data)}{self._draft_said(req["me"], "workflow", wid, begun)}{old_note}<div id="wf-editor"><div class="ed-tabs" role="tablist">'
            f'<button type="button" data-tab="visual" class="{"on" if visual else ""}">Diagram</button>'
            f'<button type="button" data-tab="toml" class="{"" if visual else "on"}">Text</button></div>'
            f'<div id="wf-visual"{"" if visual else " hidden"}><div class="ed"><div>'
            '<div class="ed-tools"><button type="button" class="primary" data-add-state>Add a state</button>'
            '<button type="button" class="secondary" data-settings>Workflow settings</button>'
            '<button type="button" class="secondary" data-undo aria-keyshortcuts="Control+Z Meta+Z" disabled>Undo</button>'
            '<button type="button" class="secondary" data-redo aria-keyshortcuts="Control+Shift+Z Meta+Shift+Z" disabled>Redo</button>'
            '<span class="muted" style="font-size:12px">Select a state, its work, an automation, a way out or the start '
            'to change it. Drag from the port on a state\'s right onto a state to add a way out. Delete removes what is selected.</span></div>'
            '<div class="flowwrap wf-canvas" id="wf-canvas"></div>'
            f'{self._graph_legend()}</div>'
            '</div></div>'
            f'<div id="wf-text"{" hidden" if visual else ""}><textarea id="wf-toml" class="code" rows="30" '
            f'spellcheck="false" aria-label="Workflow text">{"" if visual else e(source)}</textarea></div>'
            '<form method="post" action="/workflows/propose" id="wf-propose" class="ed-bar">'
            f'<input type="hidden" name="source"><input type="hidden" name="model">{self._begun_field(begun)}<div class="status" id="wf-status"></div>'
            f'{"" if wid else NEW_FIELDS}'
            f'<input name="note" value="{e(note)}" placeholder="What changes, and why" required aria-label="What changes, and why">'
            '<button>Propose change</button>' + self._naming_button([], "") +
            '<button name="keep" value="1" class="secondary" formnovalidate>Keep as a draft</button></form></div>'
            f'<noscript><p>The diagram editor needs JavaScript. <a href="?plain=1">Edit the text instead.</a></p></noscript>'
            f'<script type="application/json" id="wf-boot">{boot}</script>')
        return self.layout(req, title, body + self.definition_file_card("workflow", wid or None), crumbs=crumbs, room=True,
                           scripts=("nodegraph.js",))

    def post_propose(self, req):
        f = self.form(req)
        source = source_of(f)  # the text editor's text, or the visual editor's model written out
        naming = f.get("specification", "") if f.get("both") and not f.get("keep") else ""
        hub, me, note = self.hub, req["me"], f.get("note", "")
        begun = self._begun(req, "workflow", None)
        items = []
        try:
            if f.get("new"):   # from "Create workflow": never a version of a workflow there is
                source = self._under_a_new_id(source, f.get("made", ""))
            items = [{"kind": "workflow", "id": self._source_id(source), "source": source}] if naming else []
            draft = self._own_draft(me, "workflow", source)
            if naming and (begun or draft and draft.get("based_on")):
                raise Invalid("A change begun from somebody else's draft is proposed on its own. Propose it, then name it on the page of "
                              "the workflow specification.")
            if naming:
                with hub.db:
                    out = hub.propose_together(me, items, note, naming=naming)
                    if draft:   # what they were writing is in what they propose
                        hub.drop_draft(me, "workflow", draft["workflow_id"], draft["version"])
                raise Redirect(f"/define/together/{out['together']}")
            out = self._kept_or_proposed(me, "workflow", source, note, begun, bool(f.get("keep")))
        except Invalid as exc:
            wid = self._source_id(source)
            wid = wid if wid and not f.get("new") and self.hub.versions(wid) else None
            return self.page_workflow_edit(req, wid, source=source, note=f.get("note", ""),
                                           problems=self._own_problems(exc.problems or [str(exc)], items))
        raise Redirect(f"/workflows/{out['workflow_id']}#v{out['version']}")

    def api_check_workflow(self, req):
        """Checks a workflow as it is edited: the text editor sends its ``source``, the visual editor its ``model``
        (the document, written out here as the text it would propose). The answer carries the text, the document
        read back from it, whether that is the old form (a list of steps), and its conditions in words."""
        body = self.body_json(req)
        model = body["model"] if isinstance(body.get("model"), dict) else None
        if model is not None:
            source = editor_text(model)
        else:
            source = str(body.get("source", ""))
        try:
            data = remarks.raw(source)  # with its remarks, which the editor carries like any key it has no control for
        except remarks.TextError as exc:
            return {"ok": False, "problems": [f"The workflow is {exc}"], "data": None,
                    "source": source}
        try:
            self.hub.check_workflow(source, member=req["me"])
            problems = []
        except wfmod.DefinitionError as exc:
            problems = self.told(exc.problems)
        return {"ok": not problems, "problems": problems, "places": self._places(req["me"], data, problems, model),
                "data": data, "source": source, "old": is_old_form(data), "words": condition_words(data),
                "gate_words": self.gate_words(model or data),   # as the model has them: the editor asks for each by how it writes it
                "source_words": source_words.said_in(self.hub, req["me"], data),
                "agent_work": self._draft_agent_work(source), "ends": self._draft_ends(source),
                "unnamed": self._draft_unnamed(req["me"], source), "warnings": self._draft_warnings(source)}

    def _draft_warnings(self, source: str) -> list[str]:
        """What the check warns of in a workflow's text that is no problem, as the approver and the server's log read it
        (``Hub.stage_warning``; none while it cannot be read)."""
        try:
            wf = wfmod.parse(source)
            why, unsaid, signed = self.hub.stage_warning(wf), self.hub.holds_unsaid(wf), [*changes_signed(wf), *self.hub.refuses_late(wf)]
            signed += [schema.sentence(x) + "." for x in self.hub.screens_missing(wf)]
            signed += [x + "." for x in self.hub.revision_unmoved(wf)]
        except Exception:  # noqa: BLE001 - its problems are said by the check, not here
            return []
        return [*signed, *unsaid, *([why[:1].upper() + why[1:]] if why else [])]

    def _draft_unnamed(self, me: dict, source: str) -> dict | None:
        """What the editor says of where records follow a workflow's text (``nova/workflow_naming.py``), as the member may be told
        it: ``says``, in words; ``href``: the workflow specifications, where that is where to go on; and ``choices``: those the
        member may name it in as they propose it. None when there is nothing to say. It says no more than the type's page does,
        which every member may open."""
        try:
            wf = wfmod.parse(source)
            said = workflow_naming.of(self.hub, wf)
        except Exception:  # noqa: BLE001 - a text that cannot be read: its problems are said by the check, not here
            return None
        if said is None:
            return None
        choices, asked, unfit = workflow_naming.offer(self.hub, me, wf)
        says = list(said["says"])
        if unfit:
            says.append(f" None can name it as the two are: {'; '.join(unfit[:3])}.")
        for ref in asked:
            says += [" Records there follow another workflow, so name it on the page of ", specifications.Of(ref),
                     ", which asks what becomes of them."]
        return {"says": specifications.told(self.hub, [specifications.reason(*says)], me)[0], "choices": choices,
                "href": (self.record_href(asked[0]) if asked else workflow_naming.LIST) if said["listed"] else "",
                "link": specifications.called(self.hub, asked[0], me) if asked else "Workflow specifications"}

    @staticmethod
    def _naming_button(choices: list[dict], cls: str) -> str:
        """The press that proposes a workflow with a line of a workflow specification, and which one where there is more than one.
        With no choice it is there unseen, for the editor's script to show."""
        options = "".join(f'<option value="{e(c["ref"])}">{e(c["name"])}</option>' for c in choices)
        return (f'<span class="wf-naming"{"" if choices else " hidden"}><label{"" if len(choices) > 1 else " hidden"}>Workflow specification '
                f'<select name="specification">{options}</select></label> <button{f" class={cls}" if cls else ""} name="both" value="1">'
                'Propose it and name it in a workflow specification</button></span>')

    @staticmethod
    def _unnamed_html(unnamed: dict) -> str:
        link = f' <a href="{e(unnamed["href"])}">{e(schema.sentence(unnamed["link"]))}</a>' if unnamed["href"] else ""
        return f'<p class="ed-type">{e(unnamed["says"])}{link}</p>'

    def _open_workflows(self, me: dict) -> set[str]:
        """The workflows ``me`` may open already: those in force that are not kept from them, and those they wrote a version of. Nothing
        is told of any other, not even its id."""
        hub = self.hub
        in_force = {w["workflow"].id for w in hub.workflows()}
        return ({wid for wid in in_force if not hub.kept_from(me, hub.definition_ref("workflow", wid))}
                | {r["workflow_id"] for r in hub.db.workflow_versions.find({"author": me["id"]}, fields=["workflow_id"])})

    def _under_a_new_id(self, source: str, made: str) -> str:
        """A new workflow's text under an id no workflow has. An id Nova gave it (made from the title: ``made``, before any number; or the
        one a new text starts with) takes the next free number; one typed by hand is refused, saying no more than that it is taken."""
        wid = self._source_id(source)
        if not wid or not self.hub.versions(wid):
            return source
        if wid == "my-workflow":
            made = wid
        if not made or not re.fullmatch(re.escape(made) + r"(-\d+)?", wid):
            raise Invalid("the workflow has problems", [f"id: the id {wid} is taken, choose another id"])
        free = next(x for n in itertools.count(2) if not self.hub.versions(x := f"{made}-{n}"))
        return editor_text({**remarks.raw(source), "id": free})

    @staticmethod
    def _source_id(source: str) -> str:
        """The id a workflow's text says, or ""."""
        try:
            wid = remarks.loads(source).get("id")
        except (remarks.TextError, AttributeError):
            return ""
        return wid if isinstance(wid, str) else ""

    def _own_problems(self, problems: list[str], items: list[dict]) -> list[str]:
        """The problems of a workflow proposed with a specification's line, as its editor lists them: as its check says them."""
        if not items:
            return problems
        return [p.removeprefix(f"workflow {items[0]['id']}: ") for p in self.told(problems)]

    def _places(self, me, data, problems, model=None) -> list:
        """``workflow_editor.places``, with the record type's page for who may read the type."""
        return places(data, problems, model,
                      lambda t: f"/define/types/{t}" if t and self.hub.may_read(me, t) else None)

    def _draft_ends(self, source: str) -> list[str]:
        """The words of the states of a workflow's text, as it is edited, in which the work on a record is finished
        (``Hub.finished_in``; none while it cannot be read)."""
        try:
            wf = wfmod.parse(source)
        except Exception:  # noqa: BLE001 - its problems are said by the check, not here
            return []
        named = {st["id"]: st.get("label") or st["id"] for st in (wf.shape or {}).get("states") or []}
        return [named[i] for i in self.hub.finished_in(wf)]

    def _draft_agent_work(self, source: str) -> list[str]:
        """``_agent_work`` of a workflow's text as it is edited (none while it cannot be read)."""
        try:
            return sorted(self._agent_work(self.hub._with_takers(wfmod.parse(source))))
        except Exception:  # noqa: BLE001 - its problems are said by the check, not here
            return []

    def _graph_legend(self, more: str = "") -> str:
        """The key under a workflow's graph, on its page and in its editor."""
        return ('<details class="legend-fold" open><summary>What the marks mean</summary>'
                '<div class="legend"><span><span class="ki task">T</span> task</span><span><span class="ki gate">D</span> '
                'decision (signed)</span><span><span class="ki automation">A</span> automation: a stage of its own on the '
                f'way</span>{self.AGENT_KEY}<span>- - - only when its condition holds</span>'
                '<span><svg class="key-auto" width="26" height="8" viewBox="0 0 26 8" aria-hidden="true"><path d="M1 4h24"/></svg> '
                '<b class="auto-tag">auto</b> taken with no one\'s click: the record leaves by itself</span>'
                f'<span><b class="n-mark">A 2</b> a way out that runs 2 automations</span>{more}</div></details>')

    def _workflow_graph(self, wf, source: str, fallback: str, uid: str = "wf", version: int = 0, marks=None) -> str:
        """The workflow as a node graph (states, the automations on the way, the ways out), read only, drawn by the
        vendored ``nodegraph.js`` from the model the editor's script makes of it; without the script, its states as a
        list. Boxes a person drags stay where they put them, in their browser, for this ``version``. Each state, way out and place a record enters opens its
        details (``FlowDetails``: built here, from the compiled workflow, and put in the page with the graph) in the popup, read only.
        ``uid`` tells two graphs of one page apart (the proposed versions are drawn under the active one).
        ``marks``: what a proposed version adds or changes (``flow_changes``), said on those parts."""
        data = remarks.loads(source)
        boot = json.dumps({"data": data, "catalog": self._catalog(), "problems": [], "words": condition_words(
                               data, lambda c: cond_words(wf, c, self.hub.record_type).removeprefix("when ")),
                           "old": False, "readonly": True, "finished": self.hub.finished_in(wf), "agent_work": sorted(self._agent_work(wf)),
                           "details": self.flow_details(wf), "graph": f"nova.graph.{wf.id}.v{version}", "marks": marks},
                          default=str).replace("</", "<\\/")
        return (f'<div class="wf-view" data-wf-view="{e(uid)}-boot"><div class="wf-split">'
                f'<div class="flowwrap wf-canvas"></div></div>'
                '<p class="muted wf-hint">Select a stage, a way out or an automation to see what it does. Drag to look '
                'around; pinch, or Ctrl or ⌘ and scroll, to zoom.</p>'
                f'{self._graph_legend(MARK_KEY if marks else "")}</div>'
                f'<noscript>{fallback}</noscript><script type="application/json" id="{e(uid)}-boot">{boot}</script>')

    def page_workflow(self, req, wid):
        me, hub = req["me"], self.hub
        versions = hub.versions(wid)
        if not versions:
            if wid in (MENTION_WORKFLOW, COMMENT_WORKFLOW):   # one page for both: a mention is a step of a comment's
                if (at := self._comment_workflow_href()) != f"/workflows/{wid}":
                    raise Redirect(at)
                return self._page_comment_workflow(req)
            if wid in hub.home_workflows():
                return self._page_own_workflow(req, wid)
            raise NotFound(f"there is no workflow {wid!r}")
        return self.page_of_definition(req, "workflow", wid)

    def _workflow_says(self, req, wid) -> Says:
        me, hub = req["me"], self.hub
        versions = hub.versions(wid)
        try:
            wf, active = hub.workflow(wid)
        except NotFound:
            wf, active = None, None
        main, dl = [], []
        if wf:
            if wf.shape:
                main.append(f'<p>{e(wf.summary)}</p><div class="section"><h2>Where it is, and how it moves on</h2>'
                            f'{self._workflow_graph(wf, active["source"], self._states_view(wf, None, me), version=active["version"])}</div>')
            else:
                main.append(f'<p>{e(wf.summary)}</p><div class="section"><h2>How it flows</h2>{self._flow(wf)}</div>')
            could = self._agent_work(wf)
            agents = [s.title for s in wf.steps if s.id in could]
            dl = [("Active", f"v{active['version']}"), ("About", e(getattr(self.hub.record_types().get(wf.record), "label", None) or wf.record or "nothing in particular")),
                  ("Started by", e(self._role_words(self.hub.start_groups(wf.id)) or "—")), ("On event", e(wf.event or "—")),
                  ("Steps", str(len(wf.steps))), ("Agents may do", e(", ".join(agents) or "nothing"))]
            if wf.usual and (line := workflow_says.usual_line(hub, wf.id, wf.record)):
                dl.insert(2, ("Usual", e(line)))
            if wf.in_spaces:
                dl.insert(4, ("On schedule", e(self.clock_words(me, wf))))
            elif wf.schedule:
                dl.insert(4, ("On schedule", e(schedule_text(wf.schedule))))
            if getattr(wf, "deadline", None):
                names = {r["id"]: r["name"] for r in hub.roles()}
                who = wf.deadline_escalate_to or hub.organization.get("escalation_role")
                dl.append(("Deadline", e(f"done within {duration_text(wf.deadline)}"
                                         + (f"; if not, {names.get(who, who)} is told" if who else ""))))
        rows, proposals = [], []  # a proposal stands under the table: in a cell, a phone cut its words off
        alone = hub.versions_approved_alone("workflow.approved", f"workflow:{wid}")
        for v in versions:
            if v["status"] == "draft":
                proposals.append(self._draft_card(me, "workflow", v, versions))
            elif v["status"] == "proposed" and v.get("together"):   # decided on the page of all of them, not here
                proposals.append(self._part_of_set("workflow", v))
            elif v["status"] == "proposed":
                people = self._hand_words(v)   # said above, not among what changes for agents
                impact = specifications.told(hub, [n for n in hub.agent_impact(wid, v["version"], me) if n not in people], me) \
                    + hub.action_check_notes(wid, v["version"], me)
                if (then := hub.workflow(wid, v["version"])[0]).in_spaces:
                    impact = [self.clock_words(me, then), *impact]
                reads = self._may_review_access(me)
                shown = f'<input type="hidden" name="_lists" value="{e(hub.lists_digest(v))}">' if reads and v.get("takers") else ""
                buttons = self.decision(me, "workflow", v, f"/workflows/{e(wid)}/{v['version']}", more=shown)
                chat = self.from_chat_note("workflow", wid, v["version"], v["author"])
                proposals.append(f'<div class="card"><p><b>Proposed: v{v["version"]}</b></p>{chat}'
                                 f'{self._proposed_flow(v, versions, self._impact_list(impact), f"v{v['version']}")}'
                                 f'{self._takers_said(then, v["takers"]["payload"] if reads and v.get("takers") else None)}'
                                 f'{self.with_lists_part(me, then, v)}'
                                 f'{self.version_records(me, v)}'
                                 f'{self.reach_note(me, [("workflow", wid)])}'
                                 f'<div class="filters" style="margin-top:10px">{buttons}</div></div>')
            rows.append(f'<tr id="v{v["version"]}"><td>v{v["version"]}</td><td><span class="badge {e(v["status"])}">'
                        f'{e(v["status"])}</span></td><td>{self.who(v["author"])}</td><td>{e(v["note"])}</td>'
                        f'<td>{self._approved_by(v, alone)}</td></tr>')
        main.append(f'<div class="section"><h2>Versions</h2><table><tr><th></th><th>Status</th><th>Author</th><th>Note</th>'
                    f'<th>Approved by</th></tr>{"".join(rows)}</table>{"".join(proposals)}</div>')
        main.append(self.retire_section(req, "workflows", wid, wf is not None))
        if wf is not None and (unread := named_keys.unread(hub, wf)):   # (in force before it was refused: it goes on running)
            main.insert(0, '<div class="flash warning" role="status">' + "".join(
                f"<p>{e(x[:1].upper() + x[1:])}.</p>" for x in unread) + "</div>")
        if wf is None and any(v["status"] == "retired" for v in versions):
            main.insert(0, '<div class="flash warning" role="status"><p>This workflow was retired: it is no longer '
                           'started. Work that began on it finishes on the version it began on.</p></div>')
        details = ('<aside class="details below"><h3>How it runs</h3><dl>'
                   + "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in dl) + "</dl></aside>") if dl else ""
        start, where = self._start_now(me, wf) if wf is not None else ("", "")
        main.insert(0, where)
        if wf is not None:   # the workflow and who may start and move it, as tabs
            main.insert(0, self.access_tabs(req, f"/workflows/{wid}", "first", "Workflow"))
        # no side column: the page's content first, its details below (a state's own open in a popup)
        return Says(wf.title if wf else wid, f'{"".join(main)}{details}', ("/workflows", "Workflows"),
                    start + f'<a class="btn" href="/workflows/{e(wid)}/edit">Edit workflow</a>'
                    + (self.bpmn_download_link(wid) if wf else ""),
                    ("nodegraph.js",) if any("data-wf-view" in m for m in main) else ())

    def _start_now(self, me, wf) -> tuple[str, str]:
        """A workflow's page: the button that starts it, for whoever may start it by hand, else, for whoever reads its lists, where
        they are. Neither for work started from the record it is about."""
        hub = self.hub
        if wf.record and not (wf.makes or wf.new_record or wf.schedule):
            return "", ""
        if hub.start_offered(me, wf) and (not wf.in_spaces or space_starts.startable(hub, me, wf)):
            return f'<a class="btn primary" href="/start?workflow={e(wf.id)}" data-modal>Start now</a>', ""
        if not self._may_review_access(me):
            return "", ""
        return "", (f'<p class="muted">You cannot start it by hand here. Who may is its Start list, on the '
                    f'<a href="/workflows/{e(wf.id)}/access">Access tab</a>.</p>')

    def _page_own_workflow(self, req, wid):
        """The page of one of Nova's own workflows (``Hub.home_workflows``), which every notice links: what it is for. It has
        no versions, and nobody proposes, edits, starts or retires it."""
        wf = self.hub.workflow(wid, 0)[0]
        body = (f'<p>{e(wf.summary)}</p><p class="muted">This is one of Nova\'s own workflows. It carries notices to the people '
                'they are for; nobody proposes or edits it.</p>')
        return self.layout(req, wf.title, body, crumbs=[("/workflows", "Workflows")])

    def _page_comment_workflow(self, req):
        """A comment's own workflow, drawn as any other is, read only: its two states, its two moves and Told."""
        wf = comment_workflow()
        body = (f'<p>{e(wf.summary)}</p><p class="muted">This is one of Nova\'s own workflows, the same in every organization; '
                'nobody proposes or edits it. A comment written inside a file belongs to the file and has no states here; an @ '
                'in it sends the same notice.</p>'
                f'<div class="section"><h2>How it flows</h2>{self._states_view(wf)}</div>')
        return self.layout(req, wf.title, body, crumbs=[("/workflows", "Workflows")])

    @staticmethod
    def _impact_list(impact: list[str]) -> str:
        """What a proposed workflow changes about what agents may do, for its approver."""
        link = f' <a href="{workflow_naming.LIST}">Workflow specifications</a>'
        return ("<ul>" + "".join(f"<li>{e(n)}{link if workflow_naming.UNNAMED in n else ''}</li>" for n in impact) + "</ul>") if impact else \
            "<p class='muted'>No change to what agents may do.</p>"

    def _usual_said(self, data) -> str:
        """The editor's line on a text that says it is the usual workflow of its type, which it keeps as written."""
        if not isinstance(data, dict) or data.get("usual") is not True:
            return ""
        line = workflow_says.usual_line(self.hub, str(data.get("id")), data.get("record"))
        return f'<p class="muted">{e(line)}</p>' if line else ""

    def _proposed_flow(self, v: dict, versions: list[dict], impact: str, uid: str) -> str:
        """A proposed workflow version as its approver reads it: what it changes in words, the text's diff folded under
        them, what changes for agents (``impact``, as HTML), and its graph, marked. ``versions``: every version of it, with the
        one in force; ``uid`` tells this graph from the others of the page."""
        active = next((x for x in versions if x["status"] == "active"), None)
        diff = "\n".join(difflib.unified_diff((active["source"] if active else "").splitlines(),
                                              v["source"].splitlines(), "active", f"v{v['version']}", lineterm=""))
        words, marks = self._what_changes(v, versions, diff)
        try:
            pwf, _ = self.hub.workflow_of(v)
            # drawn as the active one is, and as clickable: an approver reads what each automation does first
            pflow = '<h3>The proposed flow</h3>' + (
                self._workflow_graph(pwf, v["source"], "", uid, v["version"], marks)
                if pwf.shape else self._flow(pwf, legend=False))
        except (NotFound, Invalid):  # a proposal today's rules no longer pass: its text below, no drawing
            pflow = ""
        warned = self._revision_note(v)
        return f'{words}{warned}{self.checked_note("workflow", v["source"])}{self._people_impact(v)}<h3>What changes for agents</h3>{impact}{pflow}'

    def _revision_note(self, v: dict) -> str:
        """For whoever approves: a proposed workflow that never numbers a new version of its records (``Hub.revision_unmoved``)."""
        try:
            wf, _ = self.hub.workflow_of(v)
        except (NotFound, Invalid):
            return ""
        return "".join(f'<p class="flash warning">{e(x)}.</p>' for x in self.hub.revision_unmoved(wf))

    def _takers_said(self, wf, proposed: dict | None = None) -> str:
        """Of a proposed version, whom the work of each state will wait for and who may take each way out, by the lists as they are, or
        with those ``proposed`` with it: groups by name, no record and no person."""
        hub = self.hub
        states = {w: s.get("label") or s["id"] for s in (wf.shape or {}).get("states") or [] for w in s.get("work") or []}   # by work
        ways = {x["id"]: x.get("label") or x["id"] for x in (wf.shape or {}).get("edges") or []}

        def named(groups):
            return ", ".join("everyone" if g == EVERYONE else hub.group_name(g) for g in groups) or "nobody"
        rows = []
        for step in wf.steps:
            if step.kind not in ("task", "gate") or not step.exits:
                continue
            own = {x: (proposed or {}).get("exits", {}).get(x, hub.exit_groups(wf.id, x)) for x in step.exits}
            may = {x: own[x] or hub.exit_takers(wf.id, x, wf.record, step.under) for x in step.exits}
            takers = list(dict.fromkeys(g for groups in may.values() for g in groups))
            if step.assign_to or step.for_each:
                waits = "goes to whom the step names"
            else:
                under = hub.waits_under(wf, step, wf.record, takers)
                waits = f"waits for {named([under] if under else [g for g in takers if g == EVERYONE])}"
            items = "".join(
                f'<li>{e(ways.get(x, x))}: {e(named(may[x]))}{"" if own[x] else " (who may move such records)"}'
                f'{e(f". Only {only} may take it.") if (only := self._only_by_words(wf, x)) else ""}</li>' for x in step.exits)
            rows.append(f'<li>{e(states.get(step.id, ""))}, “{e(step.title)}”: {e(waits)}<ul>{items}</ul></li>')
        if not rows:
            return ""
        spaces = '<p class="muted">A space with a permission specification of its own goes by its Move list.</p>' \
            if permission_lines.others(hub) else ""
        return f'<h3>Who each way will wait for</h3><ul>{"".join(rows)}</ul>{spaces}'

    def _hand_words(self, v: dict) -> list[str]:
        """What the proposed version ``v`` does to who makes records by hand."""
        try:
            new, _ = self.hub.workflow_of(v)
            old = self.hub._active_workflow(new.id)
        except (NotFound, Invalid):
            return []
        return workflow_says.told(self.hub, old, new, bool(v.get("module")), getattr(self._local, "me", None))

    def _people_impact(self, v: dict) -> str:
        said = self._hand_words(v)
        return "<h3>What changes for people</h3><ul>" + "".join(f"<li>{e(n)}</li>" for n in said) + "</ul>" if said else ""

    @staticmethod
    def _stale_note(newer: int) -> str:
        """What a proposal made before another version came into force says in place of Approve."""
        return (f'<p class="muted stale">Version {newer} was approved after this was proposed, so this cannot be approved: '
                f'propose the change again from version {newer}.</p>')

    @staticmethod
    def body_limit(method: str, raw_path: str, headers: dict) -> int:
        """The most a request may send, from its line, before any of it is read (``make_handler``): a module's package and the
        form around it where one is added, else ``MAX_BODY``."""
        adds = method == "POST" and urllib.parse.urlsplit(raw_path).path == ADD_MODULE
        return module_package.MAX_PACKAGE + 64 * 1024 if adds else MAX_BODY

    def too_large(self, method: str, raw_path: str, headers: dict, size: int | None, limit: int) -> tuple[int, dict, bytes]:
        """The 413 for an upload over the limit: how large it is (``size``; None for a chunked upload, whose size is not
        known: "more than N MB"), how large a file may be, and, as the normal error page, a link back to the page it was
        sent from (never read: the body is not). A request under /api or /mcp/ gets its JSON error, in the shape those
        routes use."""
        mb = lambda n: f"{n / (1024 * 1024):.1f}".removesuffix(".0")  # noqa: E731
        path = urllib.parse.urlsplit(raw_path).path
        most = mb(module_package.MAX_PACKAGE if path == ADD_MODULE else self.hub.MAX_FILE)
        said = f"This file is {mb(size)} MB; a file may be at most {most} MB." if size is not None and size > limit else \
            f"This file is more than {most} MB; a file may be at most {most} MB."
        if path.startswith("/mcp/"):
            from .. import mcp
            from .mcp_pages import JSON, _rpc
            return 413, dict(JSON), _rpc(mcp.INVALID_REQUEST, said)
        if path.startswith("/api/"):
            return 413, {"Content-Type": "application/json"}, _json({"error": said})
        req = {"method": method, "path": urllib.parse.urlsplit(raw_path).path, "query": {}, "headers": headers,
               "body": b"", "me": None}
        try:
            req["me"] = self.authenticate(headers, {})
        except Exception:
            pass
        if not req["me"]:
            page = (f'<!doctype html><meta charset="utf-8"><title>That did not work</title><p>{e(said)}</p>'
                    f'<p><a href="{e(self._back_link(req))}">Back</a></p>')
        else:
            self._local.me = req["me"]
            page = self.error_page(req, Invalid(said), [])
        return 413, {"Content-Type": "text/html; charset=utf-8"}, page.encode()

    ERROR_TITLES = {403: "You may not do that", 404: "We could not find that"}

    def error_page(self, req, exc, problems) -> str:
        """The one page every refusal is shown on: what was refused, in words, and the way back to where the person
        was (``_back_link``)."""
        items = "".join(f"<li>{e(schema.sentence(str(p)))}</li>" for p in problems if str(p) != str(exc))
        back = self._back_link(req)
        body = (f'<div class="error" role="alert"><p>{e(schema.sentence(str(exc)))}</p>{"<ul>" + items + "</ul>" if items else ""}</div>{self._see(exc)}'
                f'<p><a href="{e(back)}">{"Back to the page you were on" if back != "/" else "Back to your work"}</a></p>')
        code = 403 if isinstance(exc, Denied) else 404 if isinstance(exc, NotFound) else 422
        return self.layout(req, self.ERROR_TITLES.get(code, "That did not work"), body)

    @staticmethod
    def _see(exc) -> str:
        """The link to where what stands in the way of a refused thing is changed (``HubError.see``)."""
        see = getattr(exc, "see", None)
        return f'<p><a href="{e(see[0])}">{e(see[1])}</a></p>' if see else ""

    def problem_page(self, req, title: str, said: str, next_step: str, *, search: bool = False) -> str:
        """An error that is no refusal (a missing page, a bug, a busy database) in the same style as ``error_page``: said
        in words, with the way back and, for a missing page, the search. It never fails: a page that cannot be drawn
        in the person's layout is drawn plain."""
        back = self._back_link(req)
        find = '<p><a href="/search">Search</a></p>' if search and req.get("me") else ""
        body = (f'<div class="error" role="alert"><p>{e(said)}</p></div><p class="muted">{e(next_step)}</p>'
                f'<p><a href="{e(back)}">{"Back to the page you were on" if back != "/" else "Back to your work"}</a></p>{find}')
        try:
            return self.layout(req, title, body)
        except Exception:  # noqa: BLE001 - the layout is what failed: a bare page
            return (f'<!doctype html><html lang="en"><meta charset="utf-8"><title>{e(title)}</title>'
                    f'<h1>{e(title)}</h1><p>{e(said)}</p><p><a href="/">Back to your work</a></p></html>')

    @staticmethod
    def _back_link(req) -> str:
        """Where the error page links back to: the page a form was posted from or a link was followed from, on this site only;
        else home."""
        headers = req.get("headers") or {}
        ref = urllib.parse.urlsplit(headers.get("referer", ""))
        # the address the browser used: the Host, and behind a proxy of ours the one it forwarded (as ``same_origin`` believes)
        mine = {str(headers.get("host", ""))}
        if headers.get(PROXIED_HEADER):
            mine.add(str(headers.get("x-forwarded-host", "")).split(",")[0].strip())
        same_site = (not ref.scheme and not ref.netloc) or (ref.scheme in ("http", "https") and ref.netloc in mine - {""})
        path = ref.path
        pre = prefixmod.taken(headers)   # the page goes out with the app's prefix put on it: not twice
        if pre and (path == pre or path.startswith(pre + "/")):
            path = path[len(pre):] or "/"
        if req.get("method") == "GET" and (not path or path == req.get("path")):  # no page before it, or this one
            return "/"
        if same_site and path.startswith("/") and not path.startswith("//") and "\\" not in path:
            return path + (f"?{ref.query}" if ref.query else "")
        return "/"

    # ------------------------------------------------------------------------------------------ sign in
    SESSION_COOKIE = "nova_session={}; Path=/; HttpOnly; SameSite=Strict"

    def post_login(self, req):
        """A person signs in with their member id and passphrase. A failure shows the form again, saying so; the
        attempt is counted against the member and on the track."""
        f = self.form(req)
        mid = str(f.get("member", "")).strip()[:64]
        try:
            m = self.hub.sign_in(mid, str(f.get("passphrase", "")), client=req["headers"].get(CLIENT_HEADER))
        except (Denied, Invalid) as exc:
            raise Rendered(403, self.layout(req, "Sign in", self._login_form(mid, str(exc)))) from None
        raise Redirect(self._after_sign_in(m), self.SESSION_COOKIE.format(self.hub.start_session(m)))

    def _after_sign_in(self, m) -> str:
        """Where a person lands once they are signed in: on what was done to their account that they have not said they read (who gave a code for
        it, and when), else on the first page."""
        told = self.hub.account_notices(m["id"])
        return f"/items/{told[0]['id']}" if told else "/"

    def page_logout(self, req):
        jar = cookies.SimpleCookie(req["headers"].get("cookie", ""))
        if "nova_session" in jar:
            self.hub.end_session(jar["nova_session"].value)
        # the session cookie too: else the next visit is signed in again as the same member
        raise Redirect("/login", ["nova_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict",
                                  "nova_as=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict"])

    # ------------------------------------------------------------------------------------------ passphrases
    def _passphrase_fields(self, current: bool) -> str:
        cur = ('<label>Your current passphrase<input name="current" type="password" autocomplete="current-password" '
               'required></label>') if current else ""
        return (f'{cur}<label>New passphrase<input name="new" type="password" autocomplete="new-password" minlength="12" '
                f'required><small>At least 12 characters: a few words you will remember. It is yours alone: '
                f'every signature asks for it.</small></label>'
                f'<label>The new passphrase again<input name="again" type="password" autocomplete="new-password" '
                f'required></label>')

    def _setup_form(self, member: str = "", error: str = "") -> str:
        err = f'<div class="error" role="alert">{e(error)}</div>' if error else ""
        return (f'{err}<form method="post" action="/setup" class="card"><p>Set your passphrase with the one-time setup '
                f'code you were given. {self._admins_who_help()} gives you one.</p>'
                f'<label>Your member id<input name="member" value="{e(member)}" autocomplete="username" required '
                f'autocapitalize="none" spellcheck="false"></label>'
                f'<label>Setup code<input name="code" autocomplete="one-time-code" required autocapitalize="characters" '
                f'spellcheck="false" placeholder="XXXXX-XXXXX-XXXXX-XXXXX"></label>'
                f'{self._passphrase_fields(False)}<button class="primary auth-submit">Set your passphrase</button></form>'
                f'<p class="auth-note"><a href="/login">Sign in</a></p>')

    def page_setup(self, req):
        return self.layout(req, "Set your passphrase", self._setup_form(str(req["query"].get("member", ""))[:64]))

    def post_setup(self, req):
        f = self.form(req)
        mid = str(f.get("member", "")).strip()[:64]
        try:
            if f.get("new", "") != f.get("again", ""):
                raise Invalid("the two passphrases are not the same")
            m = self.hub.redeem_setup_code(mid, str(f.get("code", "")), str(f.get("new", "")),
                                           client=req["headers"].get(CLIENT_HEADER))
        except (Denied, Invalid) as exc:
            code = 403 if isinstance(exc, Denied) else 422
            raise Rendered(code, self.layout(req, "Set your passphrase", self._setup_form(mid, str(exc)))) from None
        raise Redirect(self._after_sign_in(m), self.SESSION_COOKIE.format(self.hub.start_session(m)))

    SETTING_WORDS = {
        "theme": ("Appearance", {"system": "Match my device", "light": "Light", "dark": "Dark"}),
        "editor": ("Formatted text opens as", {"visual": "Formatted (what you see is what you get)",
                                               "markdown": "Markdown (the marks as typed)"}),
    }

    def page_settings(self, req, error: str = "", done: bool = False):
        me = req["me"]
        prefs = self.hub.preferences(me["id"])
        err = f'<div class="error" role="alert">{e(error)}</div>' if error else ""
        ok = '<div class="ok" role="status">Your settings are saved.</div>' if done else ""
        groups = ""
        for key, (legend, words) in self.SETTING_WORDS.items():
            opts = "".join(f'<label class="radio"><input type="radio" class="opt-input" name="{key}" value="{e(v)}"'
                           f'{" checked" if prefs[key] == v else ""}> {e(words.get(v, v))}</label>'
                           for v in self.hub.PREFERENCES[key])
            groups += f'<fieldset class="choices options"><legend>{e(legend)}</legend>{opts}</fieldset>'
        sign_in = (f'<h2>Signing in and signing</h2><p>Your passphrase is on <a href="{e(self.member_href(me))}#passphrase">'
                   f'your profile</a>: you sign in with it, and every electronic signature asks for it.</p>'
                   if me["kind"] == "person" and not self.signed_in_by else
                   f'<h2>Signing in and signing</h2><p>{self.signed_in_by} signs you in. Signing a decision asks for no '
                   f'passphrase: it records your {self.signed_in_by} name and that you signed in through '
                   f'{self.signed_in_by}.</p>'
                   if me["kind"] == "person" else "")
        body = (f'{ok}{err}<p>These change how Nova looks and works for you only. '
                f'<a href="{e(self.member_href(me))}">Your profile</a> shows your groups and what you may do.</p>'
                f'<form method="post" action="/me/settings" class="card settings">{groups}'
                f'<button>Save settings</button></form>{sign_in}')
        return self.layout(req, "Your settings", body, crumbs=[("/team", "Team"), ("/team/" + me["id"], me["name"]),
                                                              (None, "Your settings")])

    def post_settings(self, req):
        f = self.form(req)
        try:
            self.hub.set_preferences(req["me"], {k: str(f[k]) for k in self.hub.PREFERENCES if k in f})
        except Invalid as exc:
            raise Rendered(422, self.page_settings(req, error=str(exc))) from None
        return self.page_settings(req, done=True)

    def _own_passphrase(self, me, error: str = "", done: bool = False) -> str:
        has = self.hub.has_passphrase(me["id"])
        err = f'<div class="error" role="alert">{e(error)}</div>' if error else ""
        ok = '<div class="ok" role="status">Your passphrase is set. Use it to sign in and to sign.</div>' if done else ""
        intro = ("<p>You sign in with it, and every electronic signature asks for it again. Changing it signs you out "
                 "everywhere else.</p>" if has else
                 "<p>You have no passphrase yet. Set one: every electronic signature asks for it.</p>")
        codes = "".join(f"<li>{self._code_said(c)}</li>" for c in self.hub.codes_given(me["id"]))
        given = (f'<details class="codes-given"><summary>Setup codes given for your account</summary><ul class="plain">{codes}</ul>'
                 f'<p class="muted">If you did not ask for one of them, tell a policy owner.</p></details>' if codes else "")
        return (f'<section id="passphrase" class="own-passphrase"><h2>Your passphrase</h2>{ok}{err}{intro}'
                f'<details{" open" if error or done else ""}><summary>{"Change" if has else "Set"} your '
                f'passphrase</summary><form method="post" action="/me/passphrase" class="card">'
                f'{self._passphrase_fields(has)}<button>{"Change" if has else "Set"} your passphrase</button></form>'
                f'</details>{given}</section>')

    def _code_giver(self, mid: str) -> str:
        """Who gave a setup code: a member, or whoever runs the server."""
        return self.who(mid) if self.hub.db.members.exists({"_id": mid}) else e(THE_SERVER)

    def _code_said(self, c: dict) -> str:
        """One setup code of a member's (a row of ``setup_codes``) in words: by whom, when, who approved it and what became of it."""
        approved = f', approved by {self.who(c["approved_by"])}' if c.get("approved_by") else ""
        now = clock.real().replace(microsecond=0).isoformat().replace("+00:00", "Z")
        used = str(c["used_at"] or "")
        state = ("never used: another took its place, or it was declined" if used.startswith("superseded") else f"used {self._at(used)}" if used else
                 "waits for a second policy owner" if c.get("waits") else "never used: it ran out" if (c["expires_at"] or "") <= now else
                 f"works until {self._at(c['expires_at'])}")
        return f'{self._at(c["created_at"])}, by {self._code_giver(c["issued_by"])}{approved}: {state}.'

    def page_passphrase(self, req, error: str = "", done: bool = False):
        """Your passphrase lives on your own profile."""
        me = req["me"]
        if me["kind"] != "person":
            raise Denied("agents and services use access tokens: they have no passphrase")
        if not error and not done and req["method"] == "GET":
            raise Redirect(f"/team/{me['id']}#passphrase")
        return self.page_member(req, me["id"], passphrase=(error, done))

    def post_passphrase(self, req):
        me, f = req["me"], self.form(req)
        try:
            if f.get("new", "") != f.get("again", ""):
                raise Invalid("the two passphrases are not the same")
            self.hub.set_passphrase(me, me["id"], str(f.get("new", "")), current=str(f.get("current", "")) or None)
        except (Denied, Invalid) as exc:
            code = 403 if isinstance(exc, Denied) else 422
            raise Rendered(code, self.page_passphrase(req, error=str(exc))) from None
        page = self.page_passphrase(req, done=True)
        jar = cookies.SimpleCookie(req["headers"].get("cookie", ""))
        if "nova_session" in jar:  # setting it ended every session: this one goes on as a new one
            raise Rendered(200, page, self.SESSION_COOKIE.format(self.hub.start_session(me)))
        return page

    # ------------------------------------------------------------------------------------------ inbox
    # ------------------------------------------------------------------------------------------ items
    def _hold_form(self, me, hold, run, kept: dict | None = None) -> str:
        """An agent's held high-risk answer, for its sponsor to approve or reject."""
        eng = self.hub.engine
        kept = kept or {}
        chk = lambda o: " checked" if kept.get("outcome") == o else ""  # noqa: E731
        held = eng.item(hold["output"]["holds"])
        ok, why = eng.eligibility(me, hold)
        wf, _ = self.hub.workflow_of(run)
        vis, missing = Viewer(self.hub, me).step_visible(wf, held["step_id"])
        answer = self._held_answer(me, run, held["output"] or {}) if vis else (
            f'<p class="muted">Content needs access to: {e(", ".join(self._class_name(c) for c in missing))}</p>')
        parts = [f'<p>{self.who(held["claimed_by"])} answered <b>{e(wf.step(held["step_id"]).title)}</b>, a high-risk '
                 f'step. Nothing has happened yet: the answer waits for you.</p><h2>The answer</h2>{answer}']
        if not ok:
            return "".join(parts) + f'<div class="error">You cannot decide this: {e(why)}</div>'
        parts.append(f'<form method="post" action="/items/{e(hold["id"])}/decide" class="card">'
                     f'<fieldset class="choices options decide"><legend>Your decision'
                     f'<span class="req" aria-hidden="true"> *</span></legend>'
                     f'<label class="radio"><input type="radio" class="opt-input" name="outcome" value="approve" required'
                     f'{chk("approve")}> <b>Approve</b> <small>apply it</small></label>'
                     f'<label class="radio"><input type="radio" class="opt-input" name="outcome" value="reject" required'
                     f'{chk("reject")}> <b>Reject</b> <small>give the work to people</small></label></fieldset>'
                     f'<label>Comment<textarea name="comment" rows="2">{e(str(kept.get("comment", "")))}</textarea></label>'
                     f'<p class="sign">Approving is your electronic signature: <b>“I approve this agent\'s work”</b>, '
                     f'over the answer shown above.</p>{self._sign_prompt(me)}<input type="hidden" name="seen" '
                     f'value="{e(eng.shown_digest(me, hold["id"]))}"><button>Decide</button></form>')
        return "".join(parts)

    def _held_answer(self, me, run, output: dict) -> str:
        """An agent's held answer as its sponsor reads it: the step's own fields, then what it gives the record, by its fields' labels,
        and how many of those are not this person's to read."""
        reads = agent_screens.readable(self.hub, me, run.get("record"), output)
        given, had = reads.get(screensmod.ANSWER), output.get(screensmod.ANSWER)
        rt = self.hub.record_type(str(run.get("record") or "").split("/", 1)[0])
        if not isinstance(had, dict) or rt is None:
            return self._values(output)
        own = {k: v for k, v in reads.items() if k not in (screensmod.ANSWER, agent_screens.LEFT)}
        why = reads.get(agent_screens.LEFT)
        out = [self._values(own)] if own else []
        if given:
            out.append(f"<h3>{e(self.hub.run_title(me, run))}</h3>{self._values(given, me, rt.fields)}")
        if why:
            out.append(f"<h3>Left empty</h3>{self._values(why, me, rt.fields)}")
        if n := len(had) - len(given):
            out.append(f"<p class='muted'>It fills in {n} more field{'' if n == 1 else 's'} of the record you may not read.</p>")
        return "".join(out)

    def _context_label(self, key: str, wf=None) -> str:
        """What a context entry is, in words: an input's label, a step's title, a data class's name."""
        if key.startswith("record:"):
            dc = key.split(":", 1)[1]
            names = {d["id"]: d.get("name") for d in (self.hub.pack.all_data_classes() if self.hub.pack else [])}
            return names.get(dc) or dc.capitalize() + " records"
        if key.startswith("provider:"):
            return key.split(":", 1)[1].replace("-", " ").capitalize()
        if key.startswith(context_actions.PREFIX):
            return context_actions.title_of(self.hub, context_actions.key_in(key))
        if key.startswith("file:"):
            return self.human(key.split(":", 1)[1])
        head, _, rest = key.partition(".")
        inputs = {i["name"]: i.get("label") or i["name"] for i in (wf.inputs if wf else [])}
        if head == "input":
            return inputs.get(rest, rest.replace("_", " ").capitalize()) if rest else "What was asked"
        titles = {s.id: s.title for s in (wf.steps if wf else [])}
        if head in titles:
            return titles[head] + (f": {rest.replace('_', ' ')}" if rest else "")
        return key

    def _shown_by_action(self, val: dict) -> str:
        """What the organization's own action works out for a step (``nova/context_actions.py``), as words: nothing in it is markup."""
        def table(rows):
            names = list(dict.fromkeys(k for r in rows for k in r))
            head = "".join(f"<th>{e(n)}</th>" for n in names)
            body = "".join("<tr>" + "".join(f"<td>{e('' if r.get(n) is None else str(r[n]))}</td>" for n in names) + "</tr>" for r in rows)
            return f'<div class="scroll"><table class="list"><tr>{head}</tr>{body}</table></div>' if rows else "<p class='muted'>none</p>"

        out = [f"<p class='muted'>{e(val['not_shown'])}</p>"] if val.get("not_shown") else []
        out += [f"<h4>{e(s['title'])}</h4>" + (table(s["rows"]) if "rows" in s else lines_html(s["text"])) for s in val.get("sections") or []]
        out += [f"<details><summary>{e(p['title'])}</summary>{lines_html(p['text'])}</details>" for p in val.get("parts") or []]
        return "".join(out) or "<p class='muted'>Nothing.</p>"

    def _context(self, data: dict, wf=None, me: dict | None = None, said: dict | None = None) -> str:
        """What a step reads. ``said``: an earlier step's answer fields by its id, so its answer reads in words."""
        out = []
        for key, val in data.items():
            label = self._context_label(key, wf)
            if key.startswith("record:"):
                pack = self.hub.pack
                lines = []
                for r in val:
                    head = e(self.hub.title(r))
                    facts = ""
                    if pack and self.is_subject_type(r.get("resourceType") or "") and hasattr(pack, "facts"):
                        # who they are and how to reach them (and whom to call), in the open: an urgent task needs it
                        rows = "".join(f"<tr><th>{e(self.fact_label(k))}</th><td>{self._fact_html(v)}</td></tr>"
                                       for k, v in self.hub.facts(r).items() if v not in (None, ""))
                        facts = f"<table class='kv'>{rows}</table>"
                    lines.append(f'<li>{facts and "<b>" + head + "</b>" + facts}'
                                 f'<details><summary>{e(self._type_label(r.get("resourceType", "")))}'
                                 f'{"" if facts else ": " + head}</summary>{self.record_words_html(r)}</details></li>')
                out.append(f"<h3>{e(label)}</h3><ul class='plain'>{''.join(lines) or chr(10)}</ul>"
                           if lines else f"<h3>{e(label)}</h3><ul class='plain'><li class='muted'>none</li></ul>")
            elif key.startswith(context_actions.PREFIX) and isinstance(val, dict):
                out.append(f"<h3>{e(label)}</h3>{self._shown_by_action(val)}")
            elif key.startswith("provider:") and isinstance(val, list):
                out.append(f"<h3>{e(label)}</h3><p class='muted'>{schema.counted(len(val), 'option')}, offered in the form below.</p>")
            elif key.startswith("file:"):  # the record's file: open it; its words, when it has some
                if not isinstance(val, dict):
                    out.append(f"<h3>{e(label)}</h3><p class='muted'>No file.</p>")
                    continue
                href = f"/records/{val['ref']}/files/{val['blob']}"
                words = (f"<details><summary>Its words</summary>{lines_html(val['text'])}</details>"
                         if val.get("text") else "<p class='muted'>No words could be read from it: open it.</p>")
                out.append(f"<h3>{e(label)}</h3><p><a href=\"{e(href)}\" target=\"_blank\" rel=\"noopener\">"
                           f"{e(val.get('name') or 'the file')}</a> <span class='muted'>{e(filetext.kind_words(val.get('contentType') or '', val.get('name') or ''))}"
                           f"</span></p>{words}")
            else:
                out.append(f"<h3>{e(label)}</h3>" + self._values(val, me, (said or {}).get(key)))
        return "".join(out) or "<p class='muted'>Nothing.</p>"

    def _fact_html(self, v) -> str:
        if isinstance(v, str) and v.startswith("member:"):
            return self.who(v.removeprefix("member:"))
        return e(str(v))

    @classmethod
    def fact_label(cls, key) -> str:
        """A headline fact's name: as its type's label or its pack writes it, first letter raised (ID card number,
        Emergency contact); one written as a key (found_in_chart) as words."""
        text = str(key)
        if not text or re.search(r"[_-]|[a-z][A-Z]", text):
            return cls.human(text)
        return text[:1].upper() + text[1:]

    @staticmethod
    def human(key) -> str:
        """A key or slug as words: found_in_chart, review-flagged, valueQuantity -> Found in chart, ..."""
        return schema.human(key)

    def _choice_label(self, f: dict | None, v) -> str:
        """A choice in words: the field's label for it, else the code as words (new-concern -> New concern)."""
        return schema.choice_label(f, v)

    # keys whose value is a member's id: said by name
    MEMBER_KEYS = frozenset({"by", "about", "who", "member", "assignee", "actor", "signer", "owner", "agent", "person"})

    def _member_of(self, k, x) -> str | None:
        """A value that names a member (``member:<id>``, or a member's id under a key that holds one): that id."""
        if not isinstance(x, str):
            return None
        mid = x.removeprefix("member:") if x.startswith("member:") else x if k in self.MEMBER_KEYS else None
        return mid if mid and self.hub.db.members.get(mid) else None

    OUTSIDE_ADDRESS = re.compile(r"https?://[^\s<>\"']+")

    def _values(self, v, me: dict | None = None, fields: list[dict] | None = None, outside: bool = False,
                pruned: bool = False) -> str:
        """Values as a person reads them. With the ``fields`` they answer (a draft's: ``draft_fields``), each is
        said under its field's label, and a choice by its words (Kind of job: Deep clean). A ``summary`` (a step's own
        sentence) reads as on the record's page: each record named in it a link (``_said_html``). A draft that carries
        the ``outside`` mark (an agent wrote it after reading words from outside the organization) is read as the person
        will decide on it: its text is formatted by the same safe renderer as any page (never raw HTML), an http(s)
        address is a link that opens in a new tab, and the mark itself is not a row (the note above it says it)."""
        if me is not None and not pruned:
            v = without_kept(self.hub, me, v, self.reach_of(me))  # what names a record out of their reach is not said
            if v is None:
                return "<span class='muted'>—</span>"
        if isinstance(v, dict):
            outside = outside or isinstance(v.get("outside"), dict)
            by_name = {f["name"]: f for f in fields or []}

            def said(k, x):  # a choice's code by its words; one that is a record (a match on file) stays a link
                f = by_name.get(k)
                xs = x if isinstance(x, list) else [x]
                if f is not None and (f["type"] == "choice" or f.get("labels")) and x not in (None, "", []) and all(
                        isinstance(y, str) and (y in (f.get("labels") or {}) or re.fullmatch(r"[a-z][a-z0-9_-]*", y))
                        for y in xs):
                    return e(", ".join(self._choice_label(f, y) for y in xs))
                if outside and isinstance(x, str) and f is not None and f["type"] in ("text", "markdown") and x.strip():
                    return self.markdown_html(x, None, me)  # the draft's own text, formatted as the rest of Nova's is
                if k == "summary" and me is not None and isinstance(x, str) and "\n" not in x:
                    return self._said_html(me, x)  # a step's own sentence: read as on the record's page, refs named
                return self.who(self._member_of(k, x)) if self._member_of(k, x) else self._values(x, me, outside=outside,
                                                                                              pruned=True)
            # who did it, or who it is about, named (not their id or their kind); a reference, linked by its title
            rows = "".join(f"<tr><th>{e(by_name[k]['label'] if k in by_name else self.human(k))}</th>"
                           f"<td>{said(k, x)}</td></tr>"
                           for k, x in v.items() if k not in ("event", "by_kind", "by_name", "outside"))
            return f"<table class='kv'>{rows}</table>"
        if isinstance(v, list) and (names := self._table_names(v)):   # rows of the same columns: a table, each cell as a value
            head = "".join(f"<th>{e(self.human(k))}</th>" for k in names)
            body = "".join(f"<tr>{''.join(f'<td>{self._values(row[k], me, outside=outside, pruned=True)}</td>' for k in names)}</tr>" for row in v)
            return f'<div class="tablewrap"><table><tr>{head}</tr>{body}</table></div>'
        if isinstance(v, list):
            return ("<ul>" + "".join(f"<li>{self._values(x, me, outside=outside, pruned=True)}</li>" for x in v) + "</ul>"
                    if v else "<span class='muted'>none</span>")
        if v is None or v == "":
            return "<span class='muted'>—</span>"
        if isinstance(v, bool):
            return "Yes" if v else "No"
        if outside and isinstance(v, str):
            if self.OUTSIDE_ADDRESS.fullmatch(v.strip()):  # a source: opened, not copied (and never in this tab)
                return (f'<a href="{e(v.strip())}" target="_blank" rel="noopener noreferrer">{e(v.strip())}</a>'
                        f'<span class="visually-hidden"> (opens in a new tab)</span>')
            if "\n" in v:
                return self.markdown_html(v, None, me)
        if isinstance(v, str) and "\n" in v:
            return lines_html(v)
        if me is not None and isinstance(v, str):
            link = self._ref_html(me, v)
            if link:
                return link
        return e(str(v))

    @staticmethod
    def _table_names(v: list) -> list[str]:
        """The columns of ``v`` where it is a table: rows of plain values, all with the same two columns or more; [] otherwise."""
        if not v or not all(isinstance(r, dict) and len(r) > 1 and not any(isinstance(x, (dict, list)) for x in r.values()) for r in v):
            return []
        names = list(v[0])
        return names if all(set(r) == set(names) for r in v) and "outside" not in names else []

    REF_RE = re.compile(r"([A-Z][A-Za-z0-9]*)/([A-Za-z0-9][A-Za-z0-9_.-]*)")

    def _ref_html(self, me: dict, v: str, rec: dict | None = None, *, redacted: bool = False) -> str | None:
        """A value that is a reference to a known record, as a link named the way the record is named, by its title; one of a type this
        member may not read by its type's label, with no link. ``None`` when it is not a reference. ``rec``: the
        record, when the caller has read it (``redacted``: as this member may see it), so it is not read again."""
        m = self.REF_RE.fullmatch(v)
        if not m:
            return None
        rtype, rid = m.groups()
        if rtype in self.hub.member_types():
            return self.who(rid) if self.hub.db.members.get(rid) else None
        rt = self.hub.record_type(rtype)
        if rt is None:
            return None
        if self.reach_of(me).keeps_from(v):  # out of their reach: no link, not even its kind
            return '<span class="muted">a record you may not see</span>'
        if self._record_closed(me, v):
            return f'<span class="muted">{e(rt.label)} you may not open</span>'
        text = rt.label
        try:
            shown = rec if redacted and rec else self.hub.face_of(me, rec if rec else self.hub.records.read(rtype, rid))
        except HubError:
            shown = None
        if shown:
            text = self.hub.title(shown) or text
        return f'<a href="{e(self.record_href(v))}">{e(text)}</a>'

    def _output_html(self, out: dict, me: dict, run: dict | None = None) -> str:
        """A step's or a notice's output: its ``summary`` as a sentence first (the rest under Details), references
        as links named in words."""
        if run is not None and Viewer(self.hub, me).run_names_kept(run):
            return ""  # the run names a record out of their reach: none of its words is theirs
        out = without_kept(self.hub, me, out, self.reach_of(me)) if isinstance(out, dict) else out  # (out of reach: not said)
        if isinstance(out, dict) and isinstance(out.get("summary"), str) and out["summary"].strip():
            rest = {k: v for k, v in out.items() if k != "summary"}
            more = (f'<details><summary>Details</summary>{self._values(rest, me)}</details>' if rest else "")
            return f'<p class="summary">{e(out["summary"])}</p>{more}'
        return self._values(out, me)

    def _field(self, f, choices, value) -> str:
        """A form control in its label; the help below it, tied to the control (``aria-describedby``)."""
        name, typ = f["name"], f["type"]
        val = value if value is not None else f.get("default")
        if f.get("hidden"):
            return f'<input type="hidden" name="{e(name)}" value="{e(str(val if val is not None else ""))}">'
        req = " required" if f.get("required") and typ != "boolean" else ""
        helps = [f["help"]] if f.get("help") else []
        slots = bool(choices) and typ == "choice" and all("day" in c and "with" in c for c in choices)
        cid, ids = self._control_id(name, bool(helps) or slots)
        if slots:
            return self._slot_picker(f, choices, val, cid, ids, req, helps)
        if (f.get("list") and typ not in ("list", "table", "object", "json")  # several values, held as one list
                or typ == "list" and choices is not None):  # (a step's list of choices: several of them)
            return self._several(f, choices, val, cid, ids, req, helps)
        if choices is not None and typ != "member" and len(choices) <= self.CARDS and not f.get("_one_line"):
            return self._option_cards(f, [(str(c["value"]), self.human(c["label"]) if str(c["label"]) == str(c["value"])
                                           else str(c["label"])) for c in choices],
                                      [] if val is None else [str(x) for x in val] if isinstance(val, list)
                                      else [str(val)], multi=typ == "list")
        if choices is not None or typ == "member":
            offered = self.people_to_choose(self.member_choices(f, val)) if typ == "member" else [self._to_choose(c) for c in choices]
            ctl = picker(name, offered, val, attrs=ids, required=bool(req))
        elif typ == "text":
            code = (f' class="mono" spellcheck="false" data-code="{e(f["language"])}" data-code-src="{e(vendor_url("codemirror.js"))}"'
                    if f.get("language") else "")   # the script puts the code editor in its place (``codeEditors``)
            ctl = f'<textarea name="{e(name)}"{ids} rows="5"{code}{req}>{e(str(val or ""))}</textarea>'
        elif typ == "markdown":
            # a plain text box of Markdown that the script turns into a formatted (what you see) editor; it stays a
            # text box without the script. The start is the server's own safe rendering, never the browser's.
            hid = "md-" + re.sub(r"[^A-Za-z0-9_-]", "-", name)
            titles = "".join(f'<option value="{e(t)}">' for t in f.get("_titles", []))
            kind = f' data-type="{e(f["_type"])}"' if f.get("_type") else ""  # what its link box suggests among
            kind += f' data-mention-ref="{e(f["_ref"])}"' if f.get("_ref") else ""  # what its @ list is for
            ctl = (f'<textarea name="{e(name)}" id="{hid}" class="markdown" rows="16" '
                   f'aria-describedby="{hid}-help"{kind}{req}>{e(str(val or ""))}</textarea>'
                   f'<template class="md-start" data-for="{hid}">{f.get("_start", "")}</template>'
                   + (f'<datalist id="{hid}-titles">{titles}</datalist>' if titles else ""))
            words = "".join(f"{e(h)} " for h in helps)
            return (f'<div class="field"><label>{self._label_words(f)}{ctl}</label>'
                    f'<small id="{hid}-help" class="help md-help">{words}Formatting: # heading, **bold**, *italic*, '
                    f'- list, | table |, [words](https://…). Link a page with [[Its title]], any record with its key '
                    f'or number ([[DOC-7]]) or [[Type/id]], a piece of work with [[work:id]].</small></div>')
        elif typ == "list":
            txt = "\n".join(map(str, val)) if isinstance(val, list) else str(val or "")
            ctl = f'<textarea name="{e(name)}"{ids} rows="3" placeholder="one per line"{req}>{e(txt)}</textarea>'
        elif typ == "boolean":  # a switch: the native checkbox, drawn as a toggle
            ctl = (f'<input type="hidden" name="{e(name)}" value="false"><input type="checkbox" class="switch" '
                   f'name="{e(name)}"{ids} value="true"{" checked" if val is True else ""}>')
            words = self._label_words(f)
            out = f'<label class="switch-row">{ctl}<span>{words}</span></label>'
            return (f'<div class="field">{out}<small id="{cid}-help" class="help">{e(helps[0])}</small></div>'
                    if helps else out)
        elif typ == "decimal":  # text, so no digit is lost on the way; the hub rounds it to its places
            shown = decimals.text(val) if isinstance(val, decimals.Decimal) else str(val if val is not None else "")
            scale = f.get("scale") or 0
            # a measure with a unit (hours, a percent) is not an amount: its example is a plain 0.00, its unit sits beside the box
            example = ("0" + ("." + "0" * scale if scale else "")) if f.get("unit") else decimals.example(scale)
            ctl = self._with_unit(f'<input type="text" inputmode="decimal" name="{e(name)}"{ids} value="{e(shown)}" '
                                  f'placeholder="{e(f.get("empty") or example)}"{req}>', f.get("unit"))
        else:
            kind = {"number": "number", "date": "date", "datetime": "datetime-local"}.get(typ, "text")
            step = ' step="any"' if typ == "number" else ""
            empty = f' placeholder="{e(f["empty"])}"' if f.get("empty") and kind in ("number", "text") else ""
            if typ == "string":  # the form stops at the length the hub allows (a title is not typed past it)
                empty += f' maxlength="{int(f.get("max_length") or 500)}"'
            ctl = self._with_unit(f'<input type="{kind}" name="{e(name)}"{ids} value="{e(str(val if val is not None else ""))}"'
                                  f'{empty}{req}{step}>', f.get("unit") if typ == "number" else None)
        return self._labelled(f, ctl, cid, helps)

    @staticmethod
    def _with_unit(control: str, unit) -> str:
        """An input with its unit (h, %) on the same line, just after the box, not under it."""
        return f'<span class="with-unit">{control}<span class="unit">{e(unit)}</span></span>' if unit else control

    def _to_choose(self, c: dict) -> Choice:
        """A choice of a form (``{"value", "label"}``, and ``about``: one line on what it is) by its words: a code alone, said as words."""
        return Choice(str(c["value"]), self.human(c["label"]) if str(c["label"]) == str(c["value"]) else str(c["label"]), str(c.get("about") or ""))

    def _several(self, f, choices, val, cid, ids, req, helps) -> str:
        """A list field (``list = true``, or a step's ``list`` of choices) of members or choices: every one it holds
        ticked (chips, for a few) or picked (a list to pick several in); of other values, a line each. The form sends
        them all."""
        name, typ = f["name"], f["type"]
        held = [str(x).removeprefix("member:") for x in (val if isinstance(val, list) else [val])
                if x not in (None, "")]
        if typ == "member":  # as a single member field offers: active people (agents only when it says agents = true)
            choices = [{"value": c.value, "label": c.words, "about": c.line} for c in self.people_to_choose(self.member_choices(f, val))]
        if choices is None:
            shown = "\n".join(decimals.text(x) if isinstance(x, decimals.Decimal) else str(x)
                              for x in (val if isinstance(val, list) else [val]) if x not in (None, ""))
            ctl = (f'<textarea name="{e(name)}"{ids} rows="3" placeholder="one per line"{req}>{e(shown)}</textarea>')
            return self._labelled(f, ctl, cid, helps + ["One per line."])
        given = [self._to_choose(c) for c in choices]
        options, have = [(c.value, c.words) for c in given], {c.value for c in given}
        options = [(v, self.member_name(v) if typ == "member" else self.hub.named_by(v)[1] if f.get("people") else self._choice_label(f, v))
                   for v in held if v not in have] + options  # what it holds now is never dropped by saving
        if len(options) <= self.CHIPS:
            return self._option_cards(f, options, held, multi=True)
        lines = {c.value: c.line for c in given}
        ctl = self._sent(name) + picker(name, [Choice(v, lbl, lines.get(v, "")) for v, lbl in options], held, attrs=ids, several=True, required=bool(req))
        return self._labelled(f, ctl, cid, helps)

    def _slot_picker(self, f, choices, val, cid, ids, req, helps) -> str:
        """Appointment slots: pick a day and whom it is with, then the time. The filters have no name, so only the
        slot is sent; without the script it is one list of every slot, grouped by day, and still works."""
        days = list(dict.fromkeys((c["day"], c["day_label"]) for c in choices))
        whom = list(dict.fromkeys((c["with"], c["with_name"]) for c in choices))
        chosen = next((c for c in choices if str(c["value"]) == str(val)), None)
        day_opts = "".join(f'<option value="{e(d)}"{" selected" if chosen and chosen["day"] == d else ""}>{e(lab)} '
                           f'({sum(1 for c in choices if c["day"] == d)} free)</option>' for d, lab in days)
        who_opts = "".join(f'<option value="{e(w)}"{" selected" if chosen and chosen["with"] == w else ""}>{e(n)}</option>'
                           for w, n in whom)
        groups = ""
        for d, lab in days:
            opts = "".join(f'<option value="{e(str(c["value"]))}" data-day="{e(d)}" data-with="{e(c["with"])}"'
                           f'{" selected" if chosen is c else ""}>{e(c["time"])} with {e(c["with_name"])}</option>'
                           for c in choices if c["day"] == d)
            groups += f'<optgroup label="{e(lab)}">{opts}</optgroup>'
        pick = (f'<div class="slot-filters"><label>Day<select data-slot-day><option value="">Any day</option>{day_opts}'
                f'</select></label><label>With<select data-slot-with><option value="">Anyone</option>{who_opts}'
                f'</select></label></div>')
        ctl = f'<select name="{e(f["name"])}"{ids}{req} data-slot-time data-plain><option value=""></option>{groups}</select>'
        count = (f'{schema.counted(len(choices), "free slot")} over {schema.counted(len(days), "day")} with {len(whom)} '
                 f'{"person" if len(whom) == 1 else "people"}')
        return (f'<fieldset class="slot-picker" data-slots><legend>{self._label_words(f)}</legend>{pick}'
                f'<label>Time{ctl}</label>'
                f'<small id="{cid}-help" class="help">{" · ".join(e(h) for h in [*helps, count])}</small></fieldset>')

    @staticmethod
    def _form_output(form: dict, lists=()) -> dict:
        """The form's values, one each; of a list field (``lists``) sent several times, every one ticked or picked."""
        out = {}
        for k, v in form.items():
            if k in lists and isinstance(v, list):
                out[k] = [x for x in v if x not in (None, "")]
                continue
            out[k] = v[-1] if isinstance(v, list) else v  # a checked box sends "false" then "true"
        return out

    def _sign_prompt(self, me: dict | None = None) -> str:
        """Every electronic signature asks again for the signer's passphrase. Dev mode asks the same way, in the same
        words (its sign-in page says what differs): only a signer who has set no passphrase may leave it empty, and
        then the box says so (no star, a note) rather than marking it required and taking nothing."""
        if self.signed_in_by:  # the gateway signed the person in: no passphrase
            return self.gateway_sign_prompt()
        none_set = bool(me) and not self.hub.has_passphrase(me["id"])
        if self.dev and none_set:
            field = ('<label>Your passphrase, to sign <span class="muted">(optional in dev mode: you have set none)</span>'
                     '<input name="passphrase" type="password" autocomplete="current-password"></label>')
        else:
            field = ('<label>Your passphrase, to sign *<input name="passphrase" type="password" '
                     'autocomplete="current-password" required></label>')
        if not self.dev and none_set and me.get("kind") == "person":
            return ('<div class="error">You have no passphrase yet, and signing asks for it: '
                    '<a href="/me/passphrase">set your passphrase</a>, then come back.</div>' + field)
        return field

    def _confirm_signer(self, req, f) -> None:
        """A signature is made with the signer's own credential, given for it: on a page, their passphrase typed again;
        over the API, the call's ``Authorization: Bearer`` (sent with that request, never ambient like a cookie).
        Agents never sign: the engine records their decisions as proposals or attestations, whatever they send. In
        dev mode, sign-in has no credentials: a signer who has set no passphrase signs with none; one who has set a
        passphrase gives it, as in use."""
        given = str(f.get("passphrase", "") or "")
        if not given and req["path"].startswith("/api/") and self._bearer(req.get("headers", {})):
            return  # an API call: this very request was authenticated by the signer's token (nova_ or the identity provider's)
        if self.tapas:  # Tapas signed this person in: their Tapas name is recorded, and no passphrase asked
            return self.tapas_confirm_signer(req, given)
        if self.gateway:  # likewise, with who they are at Keycloak
            return self.gateway_confirm_signer(req)
        if self.dev and not given and not self.hub.has_passphrase(req["me"]["id"]):
            return
        self.hub.reauthenticate(req["me"], given)

    def _alone_reason(self, req, f) -> str:
        """The reason an organization owner gives to approve a change alone (``alone`` in the form or body), or "" for a plain
        approval. Only a person at a page, signed in: never a bearer call (a token, the owner's own too). The signer is
        confirmed as for any signature."""
        reason = str(f.get("alone", "") or "").strip()
        if not reason:
            return ""
        if not req.get("cookie_session"):
            raise Denied("a change is approved alone from the page, by the owner signed in, never with a token")
        self._confirm_signer(req, f)
        return reason

    def alone_said(self, me) -> str:
        """What the organization's owner reads where they may approve alone: that it is not a refusal."""
        return f"A second person normally approves this. You may do it alone, {self.hub.alone_as(me)}, with a reason."

    def _alone_form(self, me, action: str, hidden: str = "", label: str = "", said: bool = True) -> str:
        """The form offering "approve alone, as the organization's owner" (or with its key): a reason, and the signer's confirmation. It
        stands only where the page has asked ``Hub.may_approve_alone``."""
        label = label or f"Approve alone, {self.hub.alone_as(me)}"
        return (f'<form method="post" action="{action}" class="card alone-form">{hidden}'
                + (f'<p class="muted">{e(self.alone_said(me))}</p>' if said else "") +
                f'<label>Reason for approving alone *<textarea name="alone" rows="2" maxlength="{self.hub.ALONE_REASON_MAX}" '
                f'required></textarea></label>{self._sign_prompt(me)}'
                f'<button class="primary">{e(label)}</button></form>')

    def _page_shown(self, req, item: dict, run: dict, kept: dict, error, back: str | None):
        """A screen an automation showed (``nova/shown.py``), as the dialog of whoever is to fill it in: what it is for, the record, the
        screen with what they had typed when they closed it, and Save. Closed, it keeps what is typed: the page's script sends it as
        it closes (``data-keep``), and without the script "Keep for later" does."""
        me, eng, iid = req["me"], self.hub.engine, item["id"]
        if (self._opens.get(me["id"]) or ("",))[0] == iid:   # it opens once by itself
            del self._opens[me["id"]]
        ok, why = eng.eligibility(me, item)
        if not ok:
            raise Denied(self.holder_refusal(me, item, why))
        if item.get("status") not in ("open", "claimed"):
            raise Invalid("this step has already been done")
        if why := shownmod.run_refusal(self.hub, me, run):
            raise Invalid(f"This can't be filled in now: {why}.")
        step = eng.step_of(item)[2]
        passed = agent_screens.as_typed((item.get("agent_draft") or {}).get("answer"))   # what an agent had when it passed this up
        screen = self._work_screen(me, run, step, "", kept or shownmod.kept(self.hub, me, iid) or {self.ON_SCREEN + n: v for n, v in passed.items()}, error)
        err = (f'<div class="flash error" role="alert">{self.refusal_html(error, "That did not go through: ")}'
               '<p>Nothing was saved. What you typed is kept below.</p></div>') if error is not None else ""
        say = str(shownmod.said(run).get("say") or "")
        cancel = back or self.about_href(run)
        body = (f'<div data-modal-body>{err}<p><a href="{e(self.about_href(run))}">{e(self.hub.run_title(me, run))}</a></p>'
                + (f'<p class="step-say">{e(say)}</p>' if say else "") +
                f'<form method="post" action="/items/{e(iid)}/complete" class="card stack" data-keep="/items/{e(iid)}/keep">'
                + (f'<input type="hidden" name="_back" value="{e(back)}">' if back else "") +
                f'<input type="hidden" name="_dialog" value="1">{screen}'
                f'<div class="filters"><button class="primary">Save</button>'
                f'<button class="secondary" formaction="/items/{e(iid)}/keep" formnovalidate data-modal-keep>Keep for later</button></div>'
                f'<p class="muted small">Until you save it, it stays in Your work, with what you typed.</p></form></div>')
        return self.layout(req, item["title"], body, crumbs=[(cancel, self.hub.run_title(me, run)), (None, item["title"])])

    def _already_done(self, req, iid: str, back: str | None, at: str | None = None) -> Rendered | None:
        """The page for a move on work that was finished already (a second click, two people or two tabs at once):
        what it was, who finished it and when, and the way back to its record. None while the work is still open, and, where the
        form says which step it was drawn for (``at``: ``drawn_for``), still at that step."""
        item = self.hub.engine.item(iid)
        over = self.hub.engine.step_over(item, at)
        if over is None and item["status"] not in ("done", "cancelled"):
            return None
        who = holder(item)["member"] or next((h["by"] for h in reversed(item.get("history") or [])
                                                 if h.get("by") and ":" not in h["by"]), None)
        word, what, when = "cancelled" if item["status"] == "cancelled" else "done", self.hub.engine.what(self.hub.engine.item_told(req["me"], item)), item["updated_at"]
        if what.endswith("."):   # a title that is a sentence of its own ("... is yours to do.")
            what = "This notice" if item["kind"] == "notice" else "This work"
        if over is not None:   # told as the item's own list of its steps has it: a step they may not see by nothing but that it is over
            viewer = Viewer(self.hub, req["me"])
            seen = over.get("by") == req["me"]["id"] or viewer.step_visible(viewer.workflow_of_run(item["run_id"]), over["step"])[0]
            word, what, when = "done", f"“{over['title']}”" if seen else "The step this was opened for", over["done_at"]
            who = over["by"] if seen and ":" not in str(over.get("by") or ":") else None
        href = self.safe_back(back) or self.run_href(item["run_id"])
        said = (f'<p>{e(what)} was already {word}'
                + (f' by {self.who(who)}' if who else "") + f' on {self._at(when)}.</p>'
                f'<p class="muted">Nothing was changed by this one.</p>')
        return Rendered(409, self.layout(req, "Already done",
                                         '<div data-modal-body>'   # (in a dialog: this and no more of the page, and it is read first)
                                         f'<div class="card" role="status" tabindex="-1" data-read-first>{said}</div>'
                                         f'<p><a class="btn" href="{e(href)}" data-modal-close>Back to the record</a></p></div>'))

    def post_item(self, req, iid, verb):
        me, eng = req["me"], self.hub.engine
        f = self.form(req)
        item = eng.item(iid)
        back, at = self.safe_back(f.get("_back")), f.get("_step")  # from the record's page (or the board): back to it
        if verb != "ack" and (done := self._already_done(req, iid, back, at)) is not None:  # finished by someone, or by this form once before
            raise done
        if verb == "claim":
            try:
                eng.claim(me, iid)
            except Denied as exc:  # the refusal names who holds it
                raise (self._already_done(req, iid, back, at)  # finished while this was on its way
                       or Denied(self.holder_refusal(me, item, str(exc)))) from None
            raise Redirect(back or f"/items/{iid}")
        if verb == "release":
            try:
                eng.release(me, iid, f.get("note", ""))
            except (Denied, Invalid) as exc:  # the dialog again, saying what went wrong, with what was typed kept
                raise Rendered(403 if isinstance(exc, Denied) else 422,
                               self.page_hand_on(req, iid, verb, kept={"note": f.get("note", ""), "_back": back}, error=exc)) from None
            raise Redirect(back or "/")
        if verb == "ask-again":
            try:
                eng.ask_agent_again(me, iid, f.get("note", ""))
            except (Denied, Invalid) as exc:  # the dialog again, saying what went wrong, with what was typed kept
                raise Rendered(403 if isinstance(exc, Denied) else 422,
                               self.page_ask_again(req, iid, kept={"note": f.get("note", ""), "_back": back},
                                                   error=exc)) from None
            raise Redirect(back or self.run_href(item["run_id"]))
        if verb == "take-over":  # from an overdue notice, the work taken opens
            to = f.get("to") or None
            try:
                if f.get("pick") and not to:  # the reassign form with nobody chosen (its "Me" is "me")
                    raise Invalid("choose who the work goes to: a named person (or, work in someone's hands, back to the queue)")
                taken = eng.take_over(me, iid, f.get('note', ''), to=None if to == "me" else to)
            except (Denied, Invalid) as exc:
                raise Rendered(403 if isinstance(exc, Denied) else 422,
                               self.page_hand_on(req, iid, verb, kept={"note": f.get("note", ""), "_back": back}, error=exc)) from None
            raise Redirect(back or f"/items/{taken['id']}")
        if verb == "keep":   # a screen that was asked for, closed: what was typed stays with it, for them alone
            shownmod.keep(self.hub, me, iid, self._to_keep(me, item, f))
            raise Redirect(back or "/")
        if verb == "ack":
            eng.acknowledge(me, iid)
            raise Redirect("/")
        # who does the work it sets going: one person each, chosen in its dialog (``_assign_fields``)
        assign = {k[len("assign:"):]: (v[-1] if isinstance(v, list) else v) for k, v in f.items() if k.startswith("assign:")}
        try:
            if verb == "decide":
                if eng.decision_signs(iid, f.get("outcome", "")):  # a decline is not signed: no passphrase asked
                    self._confirm_signer(req, f)
                eng.decide(me, iid, f.get("outcome", ""), f.get("comment", ""), seen=f.get("seen") or "-",
                           assign=assign, assign_required=True, record=self._screen_values(me, item, f.get("outcome", ""), f),
                           version=f.get("_record_version") or None, at=at)
            else:
                lists = ()
                if item["kind"] == "task":  # its list fields: every value ticked or picked, not the last
                    run, _, step = eng.step_of(item)
                    lists = {x["name"] for x in eng.fields_for(step, run, me) if x["type"] == "list"}
                typed = self._screen_values(me, item, f.get("outcome", ""), f) if item["kind"] == "task" else None
                eng.complete(me, iid, {**{k: v for k, v in self._form_output(f, lists).items()
                                          if k not in ("_dialog", "_record_version", "_step") and not k.startswith(("assign:", self.ON_SCREEN))},
                                       **({"record": typed} if typed is not None else {})},
                             assign=assign, assign_required=True, version=f.get("_record_version") or None, at=at)
        except (Denied, Invalid) as exc:  # the page again, saying what went wrong, with what was typed kept
            if (done := self._already_done(req, iid, back, at)) is not None:  # finished while this was on its way
                raise done from None
            if isinstance(exc, Denied):
                exc = Denied(self.holder_refusal(me, eng.item(iid), str(exc)))
            kept = {k: v for k, v in f.items() if k not in ("passphrase", "credential", "seen", "_back")}
            code = 403 if isinstance(exc, Denied) else 422
            if verb == "decide" and f.get("outcome"):  # a decision is made in its outcome's dialog: that again, as typed
                raise Rendered(code, self.page_decide(req, iid, kept={**kept, "_back": back}, error=exc)) from None
            if verb == "complete" and f.get("_dialog"):  # an answer is given in its dialog: that again, as typed
                raise Rendered(code, self.page_answer(req, iid, kept={**kept, "_back": back}, error=exc)) from None
            again = self._record_again(req, back, {"iid": iid, "kept": kept, "error": exc}) if back else None
            raise Rendered(code, again or self.page_item(req, iid, kept=kept, error=exc)) from None
        raise Redirect(back or self.run_href(item["run_id"]))  # where it was done: back to it

    # ------------------------------------------------------------------------------------------ subjects
    def subject_link(self, ref: str, text: str | None = None) -> str:
        sc = self.subject_cfg(ref) or self.main
        if sc is None:  # the organization names no subject: the record's own page
            return f'<a href="{e(self.record_href(ref))}">{e(text or ref)}</a>'
        return f'<a href="/{e(sc["path"])}/{e(ref.split("/", 1)[-1])}">{e(text or ref)}</a>'

    def page_subjects(self, req, sp):
        sc = self._subject_at(sp)
        me, st, label = req["me"], sc["type"], sc["label"].lower()
        found = self.hub.find_listed(me, req["query"].get("q", ""))  # the search box takes a key too: ENG-12 opens it
        if found:
            raise Redirect(self._key_href(found))
        if not self.hub.may_read(me, st):
            raise Denied(f"{me['name']} may not read {self.hub.records_words(st)}")
        q = req["query"].get("q", "").lower()
        subs = self.hub.search_records(me, st, limit=SHOWN + 1, text=q or None)  # in the store: none is missed
        more = len(subs) > SHOWN
        subs = subs[:SHOWN]
        self.hub.note_list(me, subs, how="search" if q else "list", what=f"records:{st}", text=q or None)
        facts = [self.hub.facts(p) for p in subs]
        heads = list(dict.fromkeys(k for fs in facts for k in fs))  # kinds may say different things: each once
        kinds = len(self.hub.family(st)) > 1  # subjects of several kinds (individuals and businesses): which, shown

        def kind(p):
            k = self.hub.record_type(p.get("resourceType") or st)
            return f"<td>{e(k.label if k else '')}</td>" if kinds else ""
        rows = "".join(f'<tr><td>{self.subject_link(f"{p.get("resourceType") or st}/{p["id"]}", self.hub.title(p))}</td>'
                       + kind(p) + "".join(f"<td>{self._fact(fs.get(h))}</td>" for h in heads) + "</tr>"
                       for p, fs in zip(subs, facts))
        reg = self._register_form(sc, me, kind=req["query"].get("kind")) if self._may_create(me, st) else ""
        body = (f'<form class="inline"><input name="q" value="{e(q)}" placeholder="search"><button class="secondary">'
                f'Search</button></form><table><tr><th>{e(sc["label"])}</th>' + ("<th>Type</th>" if kinds else "")
                + "".join(f"<th>{e(self.fact_label(h))}</th>" for h in heads) + f"</tr>{rows}</table>"
                + (f"<p class='muted'>The {SHOWN} most recently changed are shown. Search by {e(sc['search_hint'])} or a "
                   f"key to find any other.</p>" if more else "")
                + ("<p class='muted'>Nothing matches. Check the spelling, or search by another detail.</p>"
                   if q and not subs else "") + reg)
        return self.layout(req, sc["plural"], body,
                           crumbs=[("/records", "Records"), (None, sc["plural"])] if self.of_setup(me, f"/{sp}") else ())   # (there begun at Setup)

    def _fact(self, v) -> str:
        if isinstance(v, str) and v.startswith("member:"):
            return e(self.member_name(v[7:]))
        return e("" if v is None else str(v))

    def _register_form(self, sc: dict, me, rec: dict | None = None, form: dict | None = None, same: list | None = None,
                       kind: str | None = None) -> str:
        """The subject type's own create form (its type extends the core's Subject), with the intake box. ``same``:
        who this may already be; registering anyway is a choice made on purpose. A subject type with kinds under it
        (individuals and businesses) asks which kind first; ``kind`` is the one chosen, whose form it is."""
        st, label = sc["type"], sc["label"].lower()
        kinds = [t for t in self.hub.concrete([st]) if self.hub.record_type(t) and self._may_create(me, t)]
        if kind not in kinds:
            kind = kinds[0] if len(kinds) == 1 else None
        if kind is None:
            if not kinds:
                return ""
            picks = "".join(f'<a class="btn secondary" href="/{e(sc["path"])}?kind={e(t)}#register">'
                            f'{e(self.hub.record_type(t).label)}</a>' for t in kinds)
            return (f'<h2 id="register">Register {e(a_an(label))}</h2><p class="muted">Which type of {e(label)}?</p>'
                    f'<div class="filters" id="kinds" role="group" aria-label="Which type">{picks}</div>')
        rt = self.hub.record_type(kind)
        tabs = self._on_screen(rt, "create", self._kept_in(rt, ""))  # the type's create screen, when it has one
        fields = self._tabbed(tabs, lambda f: self._input(f, rec or {}, me), f"register-{kind.lower()}") if tabs is not None else \
            "".join(self._input(f, rec or {}, me) for f in self._editable(rt) if not f.get("advanced"))
        if kind != st:
            fields = f'<input type="hidden" name="_kind" value="{e(kind)}">' + fields
            label = self._lower(rt.label)
        intake = (f'<label class="switch-row"><input type="checkbox" class="switch" name="intake" value="1"'
                  f'{" checked" if form is None or form.get("intake") else ""}> {e(sc["register_label"])}</label>'
                  if sc["registered_event"] else "")
        warn = ""
        if same:
            rows = "".join(f'<li>{self.subject_link(f"{r.get("resourceType") or st}/{r["id"]}", self.hub.title(r))}</li>'
                           for r in same)
            warn = (f'<div class="warn" role="alert"><strong>This may be {e(a_an(label))} already registered.</strong>'
                    f'<ul>{rows}</ul><p>Open that file instead, or, if this is a different {e(label)}, say so:</p>'
                    f'<label class="switch-row"><input type="checkbox" class="switch" name="_different" value="1" required> This is a '
                    f'different {e(label)}: register anyway</label></div>')
        return (f'<h2 id="register">Register {e(a_an(label))}</h2>{self._req_note(fields)}{warn}'
                f'<form method="post" action="/{e(sc["path"])}" class="card grid">{fields}{intake}{warn and "<input type=hidden name=_checked value=1>"}'
                f'<button>Register</button></form>')

    def post_subject(self, req, sp):
        sc = self._subject_at(sp)
        me, f, st = req["me"], self.form(req), sc["type"]
        kind = str(f.get("_kind") or st)  # the kind chosen, for a subject type with kinds under it
        rt = self.hub.record_type(kind) if self.is_subject_type(kind) else None
        if rt is None:
            raise Invalid(f"there is no record type {kind}")
        rec = self._from_form(rt, f, partial=False, op="create")
        same = [] if f.get("_different") else self.hub.duplicates(kind, rec, me)
        if same:
            body = self._register_form(sc, me, rec, f, same, kind=kind)
            return self.layout(req, f"Register {a_an(sc['label'].lower())}", body)
        p = self.hub.create_record(me, kind, rec)
        if f.get("intake") and sc["registered_event"]:
            self.hub.engine.emit(me, sc["registered_event"], record=f"{kind}/{p['id']}")
        if self._unseen_by_maker(me, f"{kind}/{p['id']}"):
            return self._made_unseen(req, rt, p["id"])
        raise Redirect(f"/{sc['path']}/{p['id']}")

    def page_subject(self, req, sp, pid):
        """A subject's page: their banner (facts and alerts), then what is part of them (allergies, problems), each
        kind a section with its own Add, then what links to them (visits, results), then the work about them."""
        sc = self._subject_at(sp)
        me = req["me"]
        ref = self.subject_ref(pid, sp)  # of its own type: a subject type's kinds are found by the id alone
        st = ref.split("/", 1)[0]
        from .. import keep
        p = keep.framed_for(self.hub, me, self.hub.read_record(me, ref))  # an agent: a kept-outside page's text framed
        of_views = {v.id: v for v in self.hub.record_views(me, st)}  # the views of one of them: a tab each
        shown = of_views.get(req["query"].get("view") or "")
        here = f"/{sc['path']}/{pid}"
        listed = [v for v in of_views.values() if v is shown or not v.generated]  # (one Nova makes up is of a list of the file)
        tabs = ('<nav class="tabs" aria-label="Views">' + f'<a href="{e(here)}"{"" if shown else " aria-current=page"}>'
                f'File</a>' + "".join(f'<a href="?view={e(v.id)}"{" aria-current=page" if v is shown else ""}>'
                                      f'{e(v.title)}</a>' for v in listed) + "</nav>") if listed else ""
        if shown:  # a view of them, over its period, in place of the file (which is not opened)
            body = (self.subject_banner(me, ref, heading=True) + tabs + f"<h2>{e(shown.title)}</h2>"
                    + (f"<p class='muted'>{e(shown.summary)}</p>" if shown.summary else "")
                    + self.view_of_html(req, me, shown, ref, keep={"view": shown.id}) + self.picture_scripts(req))
            return self.pictured(req, self.layout(req, f"{shown.title}: {self.hub.short_title(p)}", body, heading=False,
                                                  crumbs=[(f"/{sc['path']}", sc["plural"]),
                                                          (here, self.hub.short_title(p)), (None, shown.title)]))
        chart = self.hub.file_of(me, ref)  # the view of the whole file, as the access report counts it
        sections, rail, hidden, adds, _, held = self.owner_sections(me, ref)
        parts = [self.subject_banner(me, ref, heading=True), self.upcoming_section(me, ref), sections]
        if not sections:
            parts.append("<p class='muted'>Nothing recorded yet.</p>")
        if chart["hidden"] or hidden:
            parts.append('<p class="muted">Some records are kept from you and are not shown.</p>')
        word = sc["label"].lower()
        # its own record (every field, its moves, signatures and history): no other page links there, as a subject's
        # ref opens this page
        tools = (f'<a class="btn secondary" href="/records/{e(ref)}">Open this {e(word)}\'s '
                 f'record</a><a class="btn secondary" href="/{e(sc["path"])}/{e(pid)}/export" data-modal>'
                 f'Export this {e(word)}\'s file</a>')
        if self.hub.is_policy_owner(me):
            tools += (f'<a class="btn secondary" href="/access?subject={urllib.parse.quote(ref)}">'
                      f'Who opened or changed this file</a>')
        parts.insert(1, f'<div class="file-tools" role="group" aria-label="This file">{self.add_control([*adds, *self.booking_adds(me, ref)], said=self.type_origin_of)}{tools}</div>')
        parts.append(self.comments_section(req, me, self.hub.record_type(st), p, ref))
        runs = self.hub.engine.runs(record=ref, member=me, work=True)
        if runs:
            parts.append(f"<h2 id='work'>Work about this {e(word)}</h2><table>" + "".join(f'<tr><td><a href="{e(self.run_href(r))}">{e(self.hub.run_title(req["me"], r))}</a></td><td>{self._loz(self.RUN_STATUS, "failed" if r.get("failed") else r["status"])}</td>'
                                f'<td class="muted">{self._at(r["created_at"])}</td></tr>' for r in runs) + "</table>")
        starts = self.start_buttons(me, st, ref)
        if starts:  # the work a person starts about this client: one button each, its form in the dialog
            parts.insert(2, f"<div id='start-work' class='starts' role='group' aria-label='Start work'>{starts}</div>")
        extra = [("work", f"About this {word}", len(runs))] if runs else []
        # urgent work about them goes directly under the banner, at every width: never below the fold of the chart
        about = self.hub.engine.runs(mentions=ref, status="running", limit=200, member=me)  # its results' reviews too
        band = self._urgent_band(me, self._record_urgent(me, ref, about), here=f"/{sc['path']}/{pid}", about=ref,
                                 records=self.urgent_records(me, ref))
        body = parts[0] + band + tabs + self.waiting_now(me, ref, held) + "".join(parts[1:]) + self.family_panel(me, ref)
        return self.layout(req, self.hub.short_title(p), body, heading=False,
                           crumbs=[(f"/{sc['path']}", sc["plural"]), (None, self.hub.short_title(p))],
                           subnav=self.owner_rail(self.hub.short_title(p), rail, extra, label=sc["label"]))

    # ------------------------------------------------------------------------------------------ runs
    def post_retry(self, req, rid, sid):
        f = self.form(req)
        given = {k[6:]: v for k, v in f.items() if k.startswith("value_")}  # (an older box: one text input each)
        names = [n for n in str(f.get("_fields") or "").split(",") if n]
        run = self.hub.engine.run(rid)
        ref = run.get("record") or ""
        rt = self.hub.record_type(ref.split("/", 1)[0]) if "/" in ref else None
        if names and rt is not None:  # what the Stuck box asked for, read as the record's own form reads it
            rec = self.hub.records.read(*ref.split("/", 1)) or {}
            rt = self.hub.type_for(rt, rec)
            data = self._from_form(rt, f, partial=True, before=rec, only=names)
            for n in names:
                fld = rt.field(n)
                if fld and fld["path"].removesuffix(".*") in data:
                    given[n] = data[fld["path"].removesuffix(".*")]
        self._run_verb(req, rid, f, lambda: self.hub.engine.retry(req["me"], rid, sid, f.get("reason", ""), given))

    def post_move_to_version(self, req, rid):
        """A policy owner moves work still on an older version of its workflow to the version in force
        (``Hub.move_run_to_version_in_force``), from its record's page."""
        f = self.form(req)
        self._run_verb(req, rid, f, lambda: self.hub.move_run_to_version_in_force(req["me"], rid, f.get("reason", "")))

    def post_cancel(self, req, rid):
        """Cancel a piece of work, from its record's page (or its own, for work about no record); refused, the
        record's page says why (``Engine.cancel_refusal``)."""
        f = self.form(req)
        run = self.hub.engine.run(rid)
        why = self.hub.engine.cancel_refusal(req["me"], run) if run["status"] == "running" else None

        def cancel():
            if why:
                raise Denied(f"you may not cancel it: {why}")
            self.hub.engine.cancel(req["me"], rid, f.get("reason", ""))
        self._run_verb(req, rid, f, cancel)

    def _run_verb(self, req, rid, f, act):
        """Do ``act`` to a run, then back to where it was asked (the record's page, at its work). Refused, from a
        record's page: that page again, saying why at its work."""
        back = self.safe_back(f.get("_back")) or self.run_href(rid)
        try:
            act()
        except (Denied, Invalid) as exc:
            again = self._record_again(req, back, {"error": exc})
            if again is None:
                raise
            raise Rendered(403 if isinstance(exc, Denied) else 422, again) from None
        raise Redirect(back)

    def _record_again(self, req, back: str, work: dict) -> str | None:
        """The record page ``back`` names, drawn again with ``work`` (a refusal, what was typed) at its work; None
        for a page that is not a record's."""
        path = self.flat_path(back.split("#", 1)[0].split("?", 1)[0])
        m = re.fullmatch(r"/records/([A-Za-z][\w]*)/([\w.-]+)", path)
        if not m:
            return None
        return self.page_record({**req, "query": {}, "_work": work}, m.group(1), m.group(2))

    def _open_words(self, run) -> str:
        """The words of a link to where a piece of work is worked on: its record (Open the visit), else the work."""
        ref = run.get("record")
        rt = self.hub.record_type(ref.split("/", 1)[0]) if ref and "/" in ref else None
        return f"Open the {schema.mid_sentence(rt.label)}" if rt else "See the request"

    def _action_name(self, action: str) -> str:
        """An event's name in words: the label its organization or module declares for it (``[[events]]`` with an ``id`` and
        a ``label``), else the key as words (``record.created`` -> Record created)."""
        pack = self.hub.pack
        return ((pack.event_label(action) if pack is not None else None) or self.EVENT_NAMES.get(action)
                or self.human(action.replace(".", " ")))

    # events whose stored name keeps an older word (history is never rewritten): said with the word on screen today
    EVENT_NAMES = {Viewer.HAPPENED: "Something happened", "member.roles_changed": "Member groups changed", "member.roles_requested": "Member groups requested",
                   "member.roles_withdrawn": "Member groups withdrawn",
                   "member.owner_at_seed": "Made the owner as this Nova was loaded",
                   "member.linked_at_seed": "Linked to the owner's sign-in as this Nova was loaded",
                   "member.sign_in_group_kept": "Group kept, though their sign-in no longer gives it"}
    # what an event about a member's groups lists (asked for, given, added or admitted with): groups by id
    GROUP_KEYS = frozenset({"added", "removed", "roles", "groups", "needs_approval", "kept"})

    def _named_ahead(self, values) -> None:
        """Before each of ``values`` that is a record's reference is named (``_ref_html``): what naming it asks about its run, read for
        all of them at once. Nothing is decided here."""
        refs = {m.group(0) for v in values if (m := self.REF_RE.fullmatch(str(v or "")))}
        self.hub.prefetch_run_versions(self.hub.records.read_many(sorted(
            ref for ref in refs if self.hub.record_type(ref.split("/", 1)[0]) is not None)).values())

    def _events(self, events, me, raw: bool = True) -> str:
        """The track as a table; ``raw`` (policy owners reading the whole track) adds each event's data as written,
        folded under Details: a member's own page tells what each event did in words, never as JSON."""
        viewer = Viewer(self.hub, me)
        told = viewer.events(events)
        # what each of them answered, and the work that was about, read in one query each for the page
        causes = [r for r in self.hub.db.events.get_many({ev["cause"] for ev in told if ev["cause"]}) if r]
        viewer.work_ahead(causes)
        self._named_ahead(ev["subject"] for ev in told)
        rows, who, memo = [], {}, {"viewer": viewer, "causes": {r["seq"]: r for r in causes}}
        for ev in told:
            if ev["actor"] not in who:  # one look-up per member on the page, not one per event
                who[ev["actor"]] = self.who(ev["actor"])
            signed = self._signed_badge(ev)
            data = {k: v for k, v in ev["data"].items() if k not in ("signed", "attested")}
            secret = ' data-chat="no"' if ev["action"].startswith(("credential.", "key.")) or "token" in ev["action"] else ""   # not for a chat
            rows.append(f'<tr{secret}><td><a href="/track/{ev["seq"]}">#{ev["seq"]}</a></td>'
                        f'<td class="muted">{self._at(ev["at"])}</td><td>{who[ev["actor"]]}</td>'
                        f'<td>{e(self._action_name(ev["action"]))}{signed}</td>'
                        f'<td>{self._event_on(me, ev["subject"], self._event_workflow(ev, me, memo), viewer)}</td>'
                        f'<td class="muted">{self._cause_words(me, ev["cause"], memo)}</td>'
                        f'<td>{self._event_words(ev, me, memo, raw=raw) if data else ""}</td></tr>')
        return ('<table><tr><th>#</th><th>at</th><th>who</th><th>what</th><th>on</th><th>because</th><th></th></tr>'
                + "".join(rows) + "</table>")

    def _what_changes(self, v: dict, versions: list[dict], diff: str) -> tuple[str, dict]:
        """A proposed workflow version against the one in force: the words above its graph, the text's diff folded
        under them, and the marks of the graph."""
        active = next((x for x in versions if x["status"] == "active"), None)
        lines, marks = flow_changes.compare(active and active["source"], v["source"], duration_text)
        said = ""
        if active and not wfmod.moves_after(active):   # the same text may move the record in another order
            try:
                lines = [*order_changes(wfmod.parse(active["source"], after=False), wfmod.parse(v["source"])), *lines]
            except wfmod.DefinitionError:
                pass
        if active:
            later = ", which was approved after this one was proposed" if active["version"] > v["version"] else ""
            said = f'<p class="muted">Compared with v{active["version"]}, the version in force{later}.</p>'
        items = [f"<li>{e(n)}</li>" for n in lines]
        more = (f'<details><summary>{len(items) - CHANGES_SHOWN} more</summary><ul>{"".join(items[CHANGES_SHOWN:])}</ul>'
                '</details>') if len(items) > CHANGES_SHOWN + 1 else ""
        first = "".join(items[:CHANGES_SHOWN] if more else items)
        return (f'<div class="wf-changes"><h3>What changes</h3>{said}<ul>{first}</ul>{more}<details><summary>The text, '
                f'line by line</summary><pre class="diff">{self._diff(diff)}</pre></details></div>', marks)

    # ------------------------------------------------------------------------------------------ workflows
    @staticmethod
    def _diff(diff: str) -> str:
        out = []
        for line in diff.splitlines():
            cls = "add" if line.startswith("+") and not line.startswith("+++") else \
                  "del" if line.startswith("-") and not line.startswith("---") else ""
            out.append(f'<span class="{cls}">{e(line)}</span>')
        return "\n".join(out)

    def post_workflow_verb(self, req, wid, ver, verb):
        if verb == "approve":
            self.hub.approve_workflow(req["me"], wid, int(ver), alone=self._alone_reason(req, f := self.form(req)), comment=f.get("comment", ""),
                                      records_seen=f.get("_records"), lists_seen=f.get("_lists", ""))
        elif verb == "send":
            self.hub.send_draft(req["me"], "workflow", wid, int(ver), self.form(req).get("note", ""))
        elif verb == "drop":
            self.hub.drop_draft(req["me"], "workflow", wid, int(ver))
        else:
            self.hub.withdraw_workflow(req["me"], wid, int(ver), self.form(req).get("reason", ""))
        raise Redirect(f"/workflows/{wid}")

    # ------------------------------------------------------------------------------------------ blocks
    RUNTIME_LABEL = {"python": "Python", "prompt": "Agent prompt", "external": "Engine"}

    def _rt(self, runtime: str) -> str:
        return f'<span class="badge rt-{e(runtime)}">{e(self.RUNTIME_LABEL.get(runtime, runtime))}</span>'

    def page_block_new(self, req):
        runtime = req["query"].get("runtime", "python")
        return self.page_block_edit(req, None, source=NEW_BLOCKS.get(runtime, NEW_BLOCKS["python"]))

    def page_block_edit(self, req, bid, *, source=None, note="", problems=None, values=None):
        """The editor: a Python block's code in the code editor with its fields beside it (``_block_editor``), any other block as
        JSON. ``values``: what a refused form held."""
        base, begun = "", self._begun(req, "block", bid)
        if source is None and values is None:
            versions = self.hub.block_versions(bid)
            if not versions:
                raise NotFound(f"there is no block {bid!r}")
            source, note, base = self._draft_opened(req, "block", bid)
            if source is None:
                try:
                    row = self.hub.block(bid)[1]
                except NotFound:
                    row = next(v for v in versions if v["status"] != "draft")
                source, base = row["source"], row["version"]
        me = req["me"]
        probs = ("<div class='error'><ul>" + "".join(f"<li>{e(p)}</li>" for p in problems) + "</ul></div>") if problems else ""
        agent_note = ("<div class='warn'>As an agent you may propose prompt blocks only. Python and engine blocks are "
                      "written by people.</div>") if me["kind"] != "person" else ""
        help_ = (
            '<details class="card"><summary>How to write a block</summary><ul>'
            '<li><code>input</code> lists the parameters a workflow fills with <code>params</code>; '
            '<code>output</code> lists what the block returns, checked like any answer. Each is a name, a type, and '
            '<code>"required": true</code> when it is always there.</li>'
            f'<li><b>Python</b>: <code>def run(input):</code> returns a dict. Imports allowed: '
            f'{e(", ".join(ALLOWED_IMPORTS))}. No files, network, processes, <code>open</code>, <code>eval</code> or '
            f'dunder attributes. <code>type</code> is only for asking the class of one value, as <code>type(x)</code>. '
            f'In a <code>match</code>, <code>case int(n)</code> and Python\'s other built-in kinds take a value; for '
            f'any other class name the attribute, as in <code>case Point(x=a)</code>. It runs in its own process with '
            f'{SANDBOX_TIMEOUT:g}s to finish.</li>'
            '<li><b>Prompt</b>: what an agent should do; <code>{{input.name}}</code> fills in an input. Values a '
            'workflow reads from the run stay data: the prompt points at them instead of quoting them. Give it '
            '<code>output</code> fields or <code>extends</code> an existing skill.</li>'
            '<li><b>Engine</b>: <code>"engine": "webhook"</code> or <code>"kestra"</code> and a <code>target</code> '
            '(for Kestra, <code>namespace/flow-id</code>). The engine receives the inputs, and what it takes of the record.</li>'
            '<li><b>The record</b>: a block may take the record a workflow is about, by the fields it must have. In Python '
            'write them as a class, <code>class Record(Protocol):</code> with a line for each, as in <code>due: date | None</code>, and '
            '<code>def run(record: Record, input):</code>. In the other two list them as <code>record</code>, as '
            '<code>input</code> is; a prompt points at one with <code>{{record.name}}</code>.</li>'
            + HELP_REMARK + '</ul></details>')
        title = f"Edit block: {bid}" if bid else "Create block"
        crumbs = [("/blocks", "Blocks")] + ([(f"/blocks/{bid}", bid)] if bid else [])
        head = (f'<p class="muted">Saving is a proposal: {self.hub.who_approves_words()} approves and signs it '
                f'before any workflow uses it.</p>{self._draft_said(me, "block", bid, begun)}{agent_note}{probs}{help_}')
        if (v := values or self._block_values(source, base)) is not None:
            return self.layout(req, title, self._block_editor(req, v, new=not bid, head=head, note=note, begun=begun), crumbs=crumbs,
                               scripts=("codemirror.js",))
        body = (f'{head}'
                f'<form method="post" action="/blocks/propose" class="card" id="bk-form">{self._begun_field(begun)}<label>Block (JSON)'
                f'<textarea name="source" id="bk-source" rows="30" class="code" spellcheck="false">{e(source)}</textarea>'
                f'</label><div class="status" id="bk-status"></div>'
                f'<label>What changes, and why<input name="note" value="{e(note)}" required></label>'
                f'<button>Propose block</button>{self._keep_button("block")}</form>'
                '<script>(function(){const t=document.getElementById("bk-source"),s=document.getElementById("bk-status");'
                'let timer;async function check(){try{const r=await fetch("/api/blocks/check",{method:"POST",'
                'credentials:"same-origin",headers:{"Content-Type":"application/json"},body:JSON.stringify({source:t.value})});'
                'const j=await r.json();s.textContent="";if(!j.problems||!j.problems.length){s.innerHTML=\'<span class="loz done">'
                'ready</span> Nova accepts this block.\';return}const ul=document.createElement("ul");ul.className="ed-problems";'
                'for(const p of j.problems){const li=document.createElement("li");li.textContent=p;ul.append(li)}'
                'const b=document.createElement("span");b.className="loz bad";b.textContent=j.problems.length+" problem"+'
                '(j.problems.length===1?"":"s");s.append(b,ul)}catch(e){s.textContent="Could not reach Nova to check."}}'
                't.addEventListener("input",()=>{clearTimeout(timer);timer=setTimeout(check,500)});check()})();</script>')
        return self.layout(req, title, body, crumbs=crumbs)

    def post_block_propose(self, req):
        f = self.form(req)
        begun, keep = self._begun(req, "block", None), bool(f.get("keep"))
        if "code" in f and "source" not in f:   # the code editor's fields
            try:
                out = self._kept_or_proposed(req["me"], "block", self._block_source(f), f.get("note", ""), begun, keep)
            except Invalid as exc:
                bid = f.get("id", "") if self.hub.block_versions(f.get("id", "")) else None
                return self.page_block_edit(req, bid, values=f, note=f.get("note", ""), problems=exc.problems)
            raise Redirect(f"/blocks/{out['block_id']}#v{out['version']}")
        try:
            out = self._kept_or_proposed(req["me"], "block", f.get("source", ""), f.get("note", ""), begun, keep)
        except Invalid as exc:
            try:
                bid = remarks.loads(f.get("source", "")).get("id")
            except remarks.TextError:
                bid = None
            bid = bid if isinstance(bid, str) and self.hub.block_versions(bid) else None
            return self.page_block_edit(req, bid, source=f.get("source", ""), note=f.get("note", ""),
                                        problems=exc.problems)
        raise Redirect(f"/blocks/{out['block_id']}#v{out['version']}")

    def _block_body(self, blk, me) -> str:
        return self._record_of(me, blk) + self._block_runs(blk)

    def _block_runs(self, blk) -> str:
        """What a block takes, gives and does, whole: the same for every reader (which record types it fits is not, ``_record_of``)."""
        io = (f'<div class="section"><h2>Inputs</h2>{self._fields_table(blk.inputs)}</div>'
              f'<div class="section"><h2>Outputs</h2>{self._fields_table(blk.outputs) if blk.outputs else "<p class=muted>The outputs of the skill " + e(blk.extends or "") + ".</p>"}</div>')
        if blk.runtime == "python":
            what = (f'<h2>Code</h2><pre class="code">{e(blk.code.strip())}</pre><p class="muted">SHA-256 {e(blk.code_sha256)}</p>'
                    f'{self._found_in(blk)}')
        elif blk.runtime == "prompt":
            what = f'<h2>Prompt given to the agent</h2><pre class="wrap">{e(blk.prompt)}</pre>'
        else:
            taken = f' and, of the record, {e(", ".join(blk.protocol.names))},' if blk.protocol else ""
            what = (f'<h2>Engine call</h2><p>Runs <code>{e(blk.target)}</code> on <b>{e(blk.engine)}</b>, which receives '
                    f'the inputs above{taken} and nothing else from the run.</p>')
        return f'{io}<div class="section">{what}</div>'

    @staticmethod
    def _found_in(blk) -> str:
        """What the type checker says of a Python block's code, on its page. One in force runs as it is, whatever is said here."""
        found = blockmod.types(blk)
        if found.unchecked:
            return f'<p class="muted">{e(found.unchecked)}</p>'
        if not found.problems:
            return '<p class="muted">The types in the code hold.</p>'
        return ('<div class="warn" role="status"><p>The checker found this in the code. A version in force keeps running; the next one '
                "can't be approved with it.</p><ul>" + "".join(f"<li>Line {n}: {e(said)}</li>" for n, said in found.problems) + "</ul></div>")

    def _fields_table(self, fields) -> str:
        if not fields:
            return "<p class='muted'>None.</p>"
        def columns(f):   # (a table an action gives: its columns, each with its kind)
            return "".join(f'<br><code>{e(c["name"])}</code> {e(schema.field_type_words(c["type"]))}' for c in f.get("columns") or ()
                           if f["type"] == "table")

        rows = "".join(f'<tr><td><code>{e(f["name"])}</code>{" *" if f.get("required") else ""}</td><td>{e(schema.field_type_words(f["type"]))}{columns(f)}'
                       f'{" (" + e(", ".join(map(str, f.get("choices") or []))) + ")" if f.get("choices") else ""}</td>'
                       f'<td>{e(str(f["default"])) if f.get("default") is not None else ""}</td>'
                       f'<td class="muted">{e(f.get("help") or "")}</td></tr>' for f in fields)
        return f'<table><tr><th>Name</th><th>Type</th><th>Default</th><th></th></tr>{rows}</table>'

    def page_block(self, req, bid):
        if not self.hub.block_versions(bid):
            raise NotFound(f"there is no block {bid!r}")
        return self.page_of_definition(req, "block", bid)

    def _block_says(self, req, bid) -> Says:
        me, hub = req["me"], self.hub
        versions = hub.block_versions(bid)
        try:
            blk, active = hub.block(bid)
        except NotFound:
            blk, active = None, None
        main, dl = [], []
        if blk:
            main.append(f'<p>{e(blk.summary)}</p>{self._block_body(blk, me)}')
            where = {"python": "the built-in sandbox", "prompt": "an agent (a task step)",
                     "external": f"{blk.engine}"}[blk.runtime]
            dl = [("Active", f"v{active['version']}"), ("Runs as", self._rt(blk.runtime)), ("Runs on", e(where))]
            if blk.runtime == "prompt":
                dl.append(("Agents need", f"<code>{e(blk.capability)}</code> in their profile"))
            dl.append(("Used by", ", ".join(f'<a href="/workflows/{e(w.id)}">{e(w.title)}</a>'
                                            for w in hub.block_users(bid)) or "no workflow yet"))
        rows, alone = [], hub.versions_approved_alone("block.approved", f"block:{bid}")
        for v in versions:
            extra = ""
            if v["status"] == "draft":
                extra = self._draft_card(me, "block", v, versions)
            elif v["status"] == "proposed" and v.get("together"):   # decided on the page of all of them, not here
                extra = self._part_of_set("block", v)
            elif v["status"] == "proposed":
                try:
                    pblk, _ = hub.block(bid, v["version"])
                    impact = hub.block_impact(bid, v["version"], me)
                except wfmod.DefinitionError as exc:
                    pblk, impact = None, exc.problems
                warn = "".join(f'<div class="warn">{e(n)}</div>' for n in impact) or \
                    "<p class='muted'>Nothing changes for workflows or agents.</p>"
                diff = "\n".join(difflib.unified_diff((active["source"] if active else "").splitlines(),
                                                      v["source"].splitlines(), "active", f"v{v['version']}", lineterm=""))
                buttons = self.decision(me, "block", v, f"/blocks/{e(bid)}/{v['version']}")
                extra = (f'<div class="card">{self.from_chat_note("block", bid, v["version"], v["author"])}<h3>Before you approve</h3>{warn}'
                         f'{self._block_body(pblk, me) if pblk and not blk else ""}<details{" open" if blk else ""}><summary>'
                         f'Changes to the text</summary><pre class="diff">{self._diff(diff)}</pre></details>{self.reach_note(me, [("block", bid)])}'
                         f'<div class="filters" style="margin-top:10px">{buttons}</div>{self._join_form(me, "block", v)}</div>')
            rows.append(f'<tr id="v{v["version"]}"><td>v{v["version"]}</td><td><span class="badge {e(v["status"])}">'
                        f'{e(v["status"])}</span></td><td>{self.who(v["author"])}</td><td>{e(v["note"])}</td>'
                        f'<td>{self._approved_by(v, alone)}</td></tr>'
                        + (f'<tr><td colspan="5">{extra}</td></tr>' if extra else ""))
        main.append(f'<div class="section"><h2>Versions</h2><table><tr><th></th><th>Status</th><th>Author</th><th>Note</th>'
                    f'<th>Approved by</th></tr>{"".join(rows)}</table></div>')
        main.append(self.retire_section(req, "blocks", bid, blk is not None))
        if blk is None and any(v["status"] == "retired" for v in versions):
            main.insert(0, '<div class="flash warning" role="status"><p>This block was retired: no workflow can '
                           'use it now. Work that began with it finishes with the version it began on.</p></div>')
        details = ('<aside class="details below"><h3>How it runs</h3><dl>'
                   + "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in dl) + "</dl></aside>") if dl else ""
        return Says(blk.title if blk else bid, f'{"".join(main)}{details}', ("/blocks", "Blocks"),
                    f'<a class="btn" href="/blocks/{e(bid)}/edit">Edit block</a>')

    def post_block_verb(self, req, bid, ver, verb):
        if verb == "approve":
            self.hub.approve_block(req["me"], bid, int(ver), alone=self._alone_reason(req, f := self.form(req)), comment=f.get("comment", ""))
        elif verb == "send":
            self.hub.send_draft(req["me"], "block", bid, int(ver), self.form(req).get("note", ""))
        elif verb == "drop":
            self.hub.drop_draft(req["me"], "block", bid, int(ver))
        else:
            self.hub.withdraw_block(req["me"], bid, int(ver), self.form(req).get("reason", ""))
        raise Redirect(f"/blocks/{bid}")

    # ------------------------------------------------------------------------------------------ team
    def page_team(self, req):
        me, hub = req["me"], self.hub
        # people choose the name they are shown by: who manages members can tell two of one name apart
        tell = self.signed_in_by and hub.can(me, "member_admin", "organization:main")
        parts = ["<p>Everyone who works here is a member: people, agents and services. Every agent and service has a "
                 "person as its owner, who answers for what it does and can switch it off.</p>"]
        parts += [self.member_table(me, kind, title, tell) for kind, title in MEMBER_KINDS.items()]
        def on_duty(r):
            if any(h["status"] == "active" for h in r["holders"]):
                return ""
            return '<div class="lozenge danger">nobody on duty</div>'
        lone = hub.member_admin_warning()
        if lone and (hub.can(me, "member_admin", "organization:main") or hub.is_policy_owner(me)):
            parts.insert(0, f'<div class="warn" role="status">{e(lone)}</div>')
        empty = hub.empty_roles()
        if empty:
            parts.insert(0, '<div class="error">Work is routed to groups that nobody switched on is in: '
                         + e(self._role_words(empty)) + ". It is raised with the escalation group or a policy owner "
                         "until someone is in the group.</div>")
        out_of_reach = getattr(hub, "sponsors_out_of_reach", None)
        if out_of_reach and (hub.can(me, "member_admin", "organization:main") or hub.is_policy_owner(me)):
            far = out_of_reach() or []
            if far:
                parts.insert(0, '<div class="warn" role="status"><p><b>Owners who no longer reach what their agent '
                             'or service does</b> (its credentials end until a member admin names an owner who '
                             'does):</p><ul>' + "".join(
                                 f'<li>{self.who(x["id"])}, owned by {self.who(x["sponsor"])}: '
                                 f'{e(", ".join(str(b) for b in x.get("beyond") or []))}</li>' for x in far)
                             + '</ul></div>')
        roles = "".join(f'<tr><td><a href="/records/UserGroup/{e(r["id"])}"><b>{e(r["name"])}</b></a><div class="muted">{e(r["description"])}</div></td>'
                        f'<td>{", ".join(self.who(h["id"]) for h in r["holders"])}{on_duty(r)}</td></tr>'
                        for r in hub.roles())
        parts.append(f"<h2>Groups</h2>{self.new_group_button(me)}<table>{roles}</table>")
        if self.signed_in_by:  # who asked to be added, and the invites
            parts.insert(1, self.tapas_team_section(me))
        add = ""
        if hub.can(me, "member_admin", "organization:main"):
            add = (f'<a class="btn primary" href="/team/new" data-modal>'
                   f'{"Add an agent or service" if self.signed_in_by else "Add people"}</a>')
        else:
            admins = hub.member_admins()
            parts.insert(0, f'<p class="muted">{"For a group you need" if self.signed_in_by else "To add someone"}, ask '
                         + (", ".join(self.who(m["id"]) for m in admins[:5]) or "a policy owner") + ".</p>")
        return self.layout(req, "Team", "".join(parts), actions=add,
                           crumbs=[("/settings", "Settings"), (None, "Team")] if self.of_setup(me, "/team") else ())   # (there begun at Setup)

    def member_kinds_added(self, me) -> list[tuple[str, str]]:
        """The kinds of member that ``me`` may add on the form of it (``page_team_new``), each with what it is: no person where a gateway signs
        people in, for they are members once they sign in."""
        if not (me and self.hub.can(me, "member_admin", "organization:main")):
            return []
        return [x for x in (("person", "Someone who works here and signs in."), ("agent", "A model that does work here, for the person who owns it."),
                            ("service", "A feed or a connector that brings records in, for the person who owns it."))
                if not (self.signed_in_by and x[0] == "person")]

    def page_team_new(self, req, kept: dict | None = None, error: Exception | None = None):
        if not self.hub.can(req["me"], "member_admin", "organization:main"):
            raise Denied(f"{req['me']['name']} may not add members")
        err = f'<div class="flash error" role="alert"><p>{e(str(error))}</p>{self._see(error)}</div>' if error else ""
        said = ""
        if kept is None and req["query"].get("from") == "chat":   # filled in by a chat (``nova/mcp_setup.py``); nothing is added until Add
            q = req["query"]
            kept = {k: q.get(k, "") for k in ("kind", "id", "name", "title", "sponsor", "model")}
            kept.update({k: [x for x in q.get(k, "").split(",") if x] for k in ("roles", "skills")})
            said = ('<div class="flash warning from-chat" role="note"><p>Filled in from the Tapas chat: a model wrote this. Read it as you '
                    'would anything a model wrote; nothing is added until you press Add.</p></div>')
        asked = (kept or {}).get("only") or req["query"].get("kind")   # by its kind, from Setup
        only = asked in dict(self.member_kinds_added(req["me"]))
        title = f"Add {a_an(asked)}" if only else "Add an agent or service" if self.signed_in_by else "Add a person, an agent or a service"
        return self.layout(req, title, f'<div data-modal-body>{err}{said}{self._add_member_form({**(kept or {}), **({"kind": asked} if only else {})}, req["me"], only)}</div>',
                           crumbs=[("/team", "Team"), (None, title)])

    def _role_reach(self, roles: set[str], actor: dict | None, many: bool = False) -> dict[str, str]:
        """What each group reaches that ``actor`` does not, in words (``Hub.role_reach``)."""
        return self.hub.role_reach(roles, actor, many)

    def _role_reasons(self, me: dict | None, kind: str = "person", sponsor: dict | None = None) -> dict[str, str]:
        """Why each group the viewer may not give at once waits for a second policy owner (``Hub.role_wait_reasons``)."""
        return self.hub.role_wait_reasons(me, kind, sponsor)

    def _role_boxes(self, have=(), pending=(), held: set[str] | None = None,
                    reasons: dict[str, str] | None = None, kind: str | None = None,
                    me: dict | None = None, fixed: dict | None = None) -> str:
        """The role checkboxes: the roles the viewer gives at once first, then those that wait, each saying why. ``fixed``:
        the ones that came with the member's sign-in, with where from: shown, and not changed here. A group
        for agents only is not offered to a person (``kind`` "person"), nor one for people only to an agent or a service;
        where the kind is not known yet (the form that adds a member) each is marked, and the page's script hides it while
        the other kind is chosen."""
        if reasons is None:
            reasons = {r: f"{second(self.hub.ask_rule(PEOPLE)[0])} approves"
                       for r in (self.hub.privileged_roles() if held is None else held)}
        reasons = {r: why for r, why in reasons.items() if r not in (fixed or {})}   # nothing of those waits
        roles = sorted(self.hub.roles(), key=lambda r: r["id"] in reasons)  # stable: the organization's order within
        if kind:
            hidden = "agents_only" if kind == "person" else "people_only"
            roles = [r for r in roles if not r.get(hidden) or r["id"] in have or r["id"] in pending]
        waiting = any(r["id"] in reasons for r in roles)
        out = []
        for i, r in enumerate(roles):
            if r["id"] in (fixed or {}):
                out.append(f'<label class="radio multi"><input type="hidden" name="roles" value="{e(r["id"])}"><input '
                           f'type="checkbox" class="opt-input" checked disabled> {e(r["name"])} <small>from their sign-in'
                           f'{e(" (" + ", ".join(fixed[r["id"]]) + ")") if fixed[r["id"]] else ""}</small></label>')
                continue
            if waiting and r["id"] in reasons and (i == 0 or roles[i - 1]["id"] not in reasons):
                out.append(f'<p class="muted role-wait-head">These wait for {second(self.hub.ask_rule(PEOPLE)[0])}'
                           + (" (or you, as the organization's owner, may approve alone)"
                              if me and self.hub.may_approve_alone(me, "you asked for it") else "") + ':</p>')
            why = reasons.get(r["id"])
            out.append(
                f'<label class="radio multi"{" data-agents-only" if r.get("agents_only") else ""}'
                f'{" data-people-only" if r.get("people_only") else ""}>'
                f'<input type="checkbox" class="opt-input" name="roles" value="{e(r["id"])}"'
                f'{" checked" if r["id"] in have or r["id"] in pending else ""}> {e(r["name"])}'
                f'{f" <small>{e(why)}</small>" if why else ""}'
                f'{" <span class=\"lozenge\">waiting for approval</span>" if r["id"] in pending and r["id"] not in have else ""}'
                f'</label>')
        return "".join(out)

    def _add_member_form(self, kept: dict, me: dict | None = None, only: bool = False) -> str:
        """The form that adds a member. ``only``: of the kind ``kept`` says, which it does not ask."""
        k = lambda n: e(str(kept.get(n, "") or ""))
        # where a gateway signs people in, a person comes by signing in: one added here could never open Nova
        offered = [x for x in (("person", "Person"), ("agent", "Agent"), ("service", "Service (a feed or connector)"))
                   if not (self.signed_in_by and x[0] == "person")]
        asked = kept.get("kind") if kept.get("kind") in dict(offered) else offered[0][0]
        kinds = "".join(f'<label class="radio"><input type="radio" class="opt-input" name="kind" value="{v}"'
                        f'{" checked" if asked == v else ""}> {t}</label>'
                        for v, t in offered)
        roles = kept.get("roles") or []
        cid, ids = self._control_id("id", True)
        sid, sids = self._control_id("sponsor", True)
        req = '<span class="req" aria-hidden="true"> *</span>'
        # the sponsor is for agents and services: the script shows it (and asks for it) only for those kinds
        able = [p for p in self.hub.members("person") if self.hub.sponsor_refusal(p) is None]
        owner = kept.get("sponsor") or (able[0]["id"] if len(able) == 1 else None)   # while one person may answer for it, it is theirs
        asks = f'<input type="hidden" name="kind" value="{e(asked)}"><input type="hidden" name="only" value="{e(asked)}">' if only else f'<fieldset class="choices options"><legend>Kind</legend>{kinds}</fieldset>'
        return ('<form method="post" action="/team" class="card stack" id="add">'
                f'{self._req_note(req)}{asks}'
                f'<label>Name{req}<input name="name" required value="{k("name")}"></label>'
                f'<div class="field"><label>Short id<input name="id"{ids} pattern="[a-z0-9][a-z0-9\\-]*" '
                f'title="Lower-case letters, digits and dashes, starting with a letter or digit" '
                f'placeholder="made from the name" value="{k("id")}"></label><small id="{cid}-help" class="help">'
                f'Lower-case letters, digits and dashes; it cannot change. Left empty, it is made from the name.'
                f'</small></div>'
                f'<label>Title<input name="title" value="{k("title")}"></label>'
                f'<label>Email<input name="email" type="email" value="{k("email")}"></label>'
                f'<div class="field" data-kinds="agent service"><label>Owner{"" if only else '<span class="kind-hint"> (agents and services)</span>'}'
                f'<span class="req" aria-hidden="true" hidden> *</span>'
                f'{self.person_picker("sponsor", able, owner, attrs=sids)}</label>'
                f'<small id="{sid}-help" class="help">{self._sponsors_said(bool(able))}</small></div>'
                f'<fieldset class="choices options"><legend>Groups</legend>{self._role_boxes(roles, reasons=self._role_reasons(me), me=me)}</fieldset>'
                f'{self._new_agent_fields(kept)}'
                '<div class="filters"><button class="primary">Add</button>'
                '<a class="btn secondary" href="/team" data-modal-close>Cancel</a></div></form>')

    def _new_agent_fields(self, kept: dict) -> str:
        """An agent's model and skills on the form that adds it. Both are asked as on its page: what needs approval waits for it."""
        titles = self.hub.skill_choices()
        have = kept.get("skills") or []
        boxes = "".join(f'<label class="radio multi"><input type="checkbox" class="opt-input" name="skills" value="{e(k)}"'
                        f'{" checked" if k in have else ""}> {e(titles[k])}</label>' for k in sorted(titles, key=lambda k: titles[k].casefold()))
        models = model_options(self.hub, self.hub.models.offered(), kept.get("model", ""), none="Nova's own")
        return (f'<div class="field" data-kinds="agent"><label>Model<select name="model">{models}</select></label></div>'
                + (f'<fieldset class="choices options" data-kinds="agent"><legend>Skills</legend>{boxes}</fieldset>' if boxes else "")
                + '<p class="muted" data-kinds="agent">Skills, and a model off the premises, take effect once they are approved on its page.</p>')

    def post_team_add(self, req):
        f = self.form(req)
        roles = f.get("roles", [])
        roles = roles if isinstance(roles, list) else [roles] if roles else []
        m = {k: str(f.get(k, "")).strip() for k in ("kind", "id", "name", "title", "email")}
        if m["kind"] != "person":
            m["sponsor"] = str(f.get("sponsor", "")) or None
        skills = f.get("skills", [])
        skills = skills if isinstance(skills, list) else [skills] if skills else []
        model = str(f.get("model", ""))
        profile = {**({"model": model} if model else {}), **({"skills": skills} if skills else {})} if m["kind"] == "agent" else {}
        try:
            if self.signed_in_by and m["kind"] == "person":
                raise Invalid("people are not added here: they are members once they sign in")
            if not m["id"]:  # made from the name: "Dr. Lee Chen" -> lee-chen, then lee-chen-2 if taken
                base = re.sub(r"[^a-z0-9]+", "-", re.sub(r"^(dr|mr|mrs|ms|mx)\.?\s+", "", m["name"].lower())).strip("-")[:56]
                base, n, m["id"] = base or m["kind"], 1, base or m["kind"]
                while self.hub.db.members.get(m["id"]):
                    n += 1
                    m["id"] = f"{base}-{n}"
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", m["id"]):
                raise Invalid("the short id is lower-case letters, digits and dashes")
            out = self.hub.add_member(req["me"], {**m, "roles": roles, **({"profile": profile} if profile else {})})
        except (Invalid, Denied) as exc:
            raise Rendered(422, self.page_team_new(req, kept={**m, "roles": roles,
                                                               "sponsor": f.get("sponsor"), "only": f.get("only"), "model": model,
                                                               "skills": skills}, error=exc)) from None
        raise Redirect(f"/team/{out['id']}")

    # what the Team page says once an approval, or a request withdrawn, has gone through (``?done=`` on the address)
    MEMBER_DONE = {"approve-roles": "Approved. The change to their groups is in force.",
                   "withdraw-roles": "Withdrawn. Their groups stay as they were.",
                   "approve-profile": "Approved. The new profile is in force.",
                   "withdraw-profile": "Withdrawn. The profile stays as it was.",
                   "approve-disable": "Approved. They are switched off.",
                   "withdraw-disable": "Withdrawn. They stay switched on.",
                   # a setup code that waited (``post_policy_verb``)
                   "approved": "Approved and signed. The setup code works now, once.", "declined": "Declined. The setup code will not work.",
                   "withdrawn": "Withdrawn. The setup code will not work."}

    def page_member(self, req, mid, **shown):
        """The page of a person, an agent or a service: their record's, with their account's parts on it (``member_parts``, given
        ``shown``). Where there is no such record (the organization's own type is called that), or the reader is an agent the
        records are not for, the account's parts alone."""
        me, m = req["me"], self.hub.member(mid)
        parts = self.member_parts(req, m, **shown)
        if self._shows_member_record(me):
            return self.page_record(req, self.hub.member_ref_of(m).partition("/")[0], mid, member=parts)
        info = {"Kind": m["kind"].capitalize(), "Title": m["title"], "Account": "Switched on" if m["status"] == "active" else "Switched off",
                "Owner": self.member_name(m["sponsor"]) if m["sponsor"] else None, **parts["info"]}
        return self.layout(req, m["name"], self.member_card("", info) + parts["told"] + self.member_section(parts, me, m),
                           crumbs=[("/team", "Team"), (None, m["name"])], actions=parts["settings"])

    def member_parts(self, req, m, *, new_token: str | None = None, empty: list | None = None,
                     setup: dict | None = None, passphrase: tuple = ("", False)) -> dict:
        """What a member's page has of their account, each part "" for a reader it is not for: ``told`` (what an action did, or shows
        this once), ``info`` (what the record does not say, by label), ``groups``, ``owns`` (the agents and services that are theirs),
        ``account`` (what may be done to it), ``track`` (what was done to them and by them) and ``settings`` (their own, a button)."""
        me, hub, mid = req["me"], self.hub, m["id"]
        info = {}
        if m["kind"] == "person" and hub.is_organization_owner(m):
            info["Organization owner"] = "Yes: may approve governance changes alone, with a reason that is kept on the track"
        if m["kind"] == "agent":
            said = kept_fields(rt) if (rt := hub.record_type(hub.member_ref_of(m).partition("/")[0])) is not None else ()
            info.update({label: m["profile"].get(k) for k, label in (("model", "Model"), ("max_risk", "Highest risk")) if k not in said})
            info["Skills"] = ", ".join(m["profile"].get("skills", []))
        actions = []
        can_admin = hub.can(me, "member_admin", "organization:main")
        off_form = ""
        if m["status"] == "active" and m["id"] != me["id"]:
            if can_admin or m["sponsor"] == me["id"]:
                off_form = self._switch_off_form(m, "disable", "Switch off", me=me)
            elif hub.is_policy_owner(me) and me["kind"] == "person" and not hub.off_request(mid):
                off_form = self._switch_off_form(m, "ask-disable", "Ask to switch off",
                                                 "Two policy owners together switch someone off: a second policy "
                                                 "owner approves.", me=me)
        if m["status"] == "disabled" and can_admin:
            actions.append(f'<form method="post" action="/team/{e(mid)}/enable" class="inline"><button>Switch on</button></form>')
        if m["status"] == "active" and (m["id"] == me["id"] if m["kind"] == "person" else m["sponsor"] == me["id"]):
            actions.append(f'<form method="post" action="/team/{e(mid)}/token" class="inline">'
                           f'<label class="visually-hidden" for="token-label">What the token is for</label>'
                           f'<input id="token-label" name="label" placeholder="what the token is for">'
                           f'<button class="secondary">Issue a token</button></form>')
        token = (f'<div class="ok" role="status">{e(self.MEMBER_DONE[req["query"]["done"]])}</div>'
                 if req["query"].get("done") in self.MEMBER_DONE else "")
        if new_token:  # shown in this response only: never put in a URL, where history and logs keep it
            token += (f'<div class="card"><p>The new token, shown once (only its hash is stored). Copy it now:</p>'
                     f'<pre>{e(new_token)}</pre></div>')
        if setup:  # shown in this response only, like a new token; only its hash is stored
            works = (f"It does nothing until {second(hub.ask_rule(PEOPLE)[0])} approves it, below; then it works once" if setup["waits"] else
                     f'It works once, until {self._at(setup["expires_at"])}')
            token += (f'<div class="card" role="status"><p>A one-time setup code for {e(m["name"])}, shown once. Give it to them in '
                      f'person or by phone, not by email. {works}, '
                      f'at <a href="/setup?member={e(urllib.parse.quote(mid))}">/setup</a>:</p>'
                      f'<pre>{e(setup["code"])}</pre><p class="muted">It is for {e(m["name"])} alone: once it is '
                      f'used, their other sessions end and their old passphrase stops working. They are told that you gave it, and when, '
                      f'and it is on the track.</p></div>')
        if empty:
            names = {r["id"]: r["name"] for r in hub.roles()}
            token += ('<div class="error">Nobody switched on is now in: ' + ", ".join(e(names.get(r, r)) for r in empty)
                      + ". Work for these groups is raised with the escalation group or a policy owner until someone "
                      "is in them. Put someone in them below, or give the agents that stopped a new owner.</div>")
        lone = hub.member_admin_warning()
        if (lone and m["status"] == "active" and (can_admin or hub.is_policy_owner(me))
                and mid in {a["id"] for a in hub.member_admins()}):
            token += f'<div class="warn" role="status">{e(lone)}</div>'
        actions += self._off_request_card(me, m) + self._member_admin_forms(me, m)
        sponsored = [x for x in hub.members() if x["sponsor"] == mid]
        sp = ("<h2>Agents and services it owns</h2><ul class='plain'>" + "".join(f"<li>{self.who(x['id'])} · {e(x['status'])}</li>"
                                                              for x in sponsored) + "</ul>") if sponsored else ""
        # what a member did, and what was done to them (groups, credentials, a switch-off and why), lists only for them and
        # for those who administer members or policy
        may_see_actions = mid == me["id"] or can_admin or hub.is_policy_owner(me)
        events = Viewer(hub, me).latest(50, actor=mid) if may_see_actions else []
        about = Viewer(hub, me).found(hub.track.list(subject=member_ref(mid), limit=50)) if may_see_actions else []
        own = ""
        if mid == me["id"] and m["kind"] == "person" and not self.signed_in_by:  # your own profile holds it
            own = self._own_passphrase(me, *passphrase)
        return {"told": token, "info": info, "groups": self._member_groups(m, told=may_see_actions), "owns": self._what_they_have(me, m) + sp,
                "account": own + "".join(actions) + off_form,
                "track": ((f'<section class="member-history"><h2>What was done to the account</h2>{self._events(about, me, raw=False)}</section>'
                           if about else "")
                          + ("<h2>Recent actions</h2>" + self._events(events, me, raw=False) if may_see_actions else "")),
                "settings": '<a class="btn secondary" href="/me/settings">Your settings</a>' if mid == me["id"] else ""}

    def _switch_off_form(self, m, verb: str, label: str, note: str = "", me: dict | None = None) -> str:
        """The off switch. For a person who sponsors agents or services it lists each one, what stops with it, and
        asks what becomes of it: handed to a new sponsor, or stopped. There is no default: someone chooses."""
        hub, mid = self.hub, m["id"]
        deps = hub.dependents(mid)
        work = hub.switch_off_work(mid, me) if m["kind"] == "person" else []
        had = hub.records_with(mid)
        if had:
            note = " ".join(x for x in (note, f"{'Each of the ' + str(had) + ' records' if had > 1 else 'The one record'} they have goes to "
                                              "whoever has the record above it, unless you give it to someone first.") if x)
        reason = (f'<label>Why{"" if deps else " (for the track)"}{REQ}<input name="reason" placeholder="reason" '
                  f'required></label>')
        if not deps and not work:
            return (f'<form method="post" action="/team/{e(mid)}/{verb}" class="inline">'
                    f'<input name="reason" placeholder="reason" required aria-label="Why"><button class="danger">'
                    f'{e(label)}</button></form>' + (f'<p class="muted">{e(note)}</p>' if note else ""))
        pieces = self._switch_off_work_rows(m, work)
        if not deps:
            return (f'<h2 id="switch-off">{e(label)}</h2><form method="post" action="/team/{e(mid)}/{verb}" '
                    f'class="card stack">{pieces}{reason}' + (f'<p class="muted">{e(note)}</p>' if note else "")
                    + f'<div class="filters"><button class="danger">{e(label)}</button></div></form>')
        rnames = {r["id"]: r["name"] for r in hub.roles()}
        rows = []
        for d in deps:
            # only someone who reaches all it reaches may take it on: say who could, or what a successor needs
            people, _ = self._sponsor_candidates(hub.member(d["id"]), leaving=mid)
            if verb == "ask-disable" and me:   # whoever asks does not take them over (``Hub._not_handed_to_asker``)
                people = [p for p in people if p["id"] != me["id"]]
            opts = ('<option value="">Choose…</option>'
                    + "".join(f'<option value="hand:{e(p["id"])}">Hand over to {e(p["name"])}</option>' for p in people)
                    + '<option value="stop">Let it stop (its credentials end for good)</option>')
            needs = self._successor_roles(d)
            who_can = (f'Could take it: {", ".join(e(p["name"]) for p in people)}' if people else
                       f"Nobody else in {e(hub._role_name(SPONSORS))} reaches what it does, so it can only stop"
                       + (f": a successor first needs {e(needs)} (a second policy owner approves)" if needs else ""))
            stops = [f'{d["credentials"]} live credential{"s" if d["credentials"] != 1 else ""}' if d["credentials"]
                     else "", ("the only one switched on in " + ", ".join(e(rnames.get(r, r)) for r in d["only_holder_of"]))
                     if d["only_holder_of"] else ""]
            what = " · ".join(x for x in stops if x)
            rows.append(f'<tr><td>{self.who(d["id"])}<div class="muted">{e(d["kind"].capitalize())}'
                        f'{" · " + what if what else ""}</div><div class="muted">{who_can}.</div></td><td><label class="visually-hidden" for="fate-{e(d["id"])}">'
                        f'What becomes of {e(d["name"])}</label><select id="fate-{e(d["id"])}" name="fate:{e(d["id"])}" '
                        f'required>{opts}</select></td></tr>')
        return (f'<h2 id="switch-off">{e(label)}</h2><form method="post" action="/team/{e(mid)}/{verb}" class="card stack">'
                f'<p>{e(m["name"])} owns {len(deps)} agent{"s" if len(deps) != 1 else ""} or service'
                f'{"s" if len(deps) != 1 else ""} that would stop with them. Choose a new owner for each, or say '
                f'that it stops: nothing stops without someone choosing it.</p>'
                f'<div class="tablewrap"><table class="fates"><thead><tr><th scope="col">Depends on {e(m["name"])}</th>'
                f'<th scope="col">What becomes of it</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
                f'{pieces}{reason}' + (f'<p class="muted">{e(note)}</p>' if note else "")
                + f'<div class="filters"><button class="danger">{e(label)}</button></div></form>')

    def _switch_off_work_rows(self, m: dict, work: list[dict]) -> str:
        """Who takes each piece of the work a person holds when they are switched off: one choice for each, required,
        a named person (only those who could do it) or back to the queue, where whoever holds its role may take it."""
        if not work:
            return ""
        rows = []
        for w in work:
            late = f' <span class="muted">· due {self._at(w["due_at"])}</span>' if w.get("due_at") else ""
            if not w["may_name"]:  # (only whoever the step names gives work to a named person)
                rows.append(f'<tr><td><b>{e(w["title"])}</b>{late}<div class="muted">{e(w["about"])}</div></td><td>'
                            f'Goes back to the queue: anyone who can does it. You may not choose who takes it.'
                            f'<input type="hidden" name="work:{e(w["id"])}" value="queue"></td></tr>')
                continue
            opts = ('<option value="">Choose…</option>'
                    + "".join(f'<option value="{e(p["id"])}">Give it to {e(p["name"])}</option>'
                              for p in sorted(w["people"], key=lambda p: p["name"]))
                    + '<option value="queue">Back to the queue (anyone who can)</option>')
            rows.append(f'<tr><td><b>{e(w["title"])}</b>{late}<div class="muted">{e(w["about"])}</div></td><td>'
                        f'<label class="visually-hidden" for="work-{e(w["id"])}">Who takes {e(w["title"])}</label>'
                        f'<select id="work-{e(w["id"])}" name="work:{e(w["id"])}" required>{opts}</select></td></tr>')
        return (f'<p>{e(m["name"])} holds {len(work)} piece{"s" if len(work) != 1 else ""} of work. Choose who takes '
                f'each one, or send it back to the queue: nothing is left with someone who is switched off.</p>'
                f'<div class="tablewrap"><table class="fates"><thead><tr><th scope="col">Work of {e(m["name"])}</th>'
                f'<th scope="col">Who takes it</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>')

    def _work_choices(self, f: dict, mid: str | None = None) -> dict:
        """The switch-off form's choices for their work: work:<item> = <person> | queue. With ``mid`` (the person going
        off), a piece of their work with no choice is refused in words: the form asks for each, and only a client that
        skips the form leaves one to the queue."""
        got = {k[5:]: v for k, v in f.items() if k.startswith("work:") and isinstance(v, str) and v}
        if mid and self.hub.member(mid)["kind"] == "person":
            left = [self.hub.engine.what(self.hub.engine.item_told(self.reader(), i)) for i in self.hub.engine.work_of(mid)
                    if i.get("role") and i["id"] not in got]
            if left:
                raise Invalid("choose who takes " + ", ".join(f"“{t}”" for t in left) + ", or send it back to the queue")
        return got

    def _fates(self, f: dict) -> tuple[dict, list]:
        """The switch-off form's choices: fate:<agent> = hand:<person> | stop."""
        hand, stop = {}, []
        for k, v in f.items():
            if k.startswith("fate:") and isinstance(v, str):
                if v.startswith("hand:"):
                    hand[k[5:]] = v[5:]
                elif v == "stop":
                    stop.append(k[5:])
        return hand, stop

    def _off_request_card(self, me, m) -> list[str]:
        hub, mid = self.hub, m["id"]
        req = hub.off_request(mid)
        if not req or m["status"] != "active":
            return []
        what = [f'{self.member_name(a)} goes to {self.member_name(p)}' for a, p in req["hand_over"].items()]
        what += [f'{self.member_name(a)} stops' for a in req["stop"]]
        what += [f'{len(req["work"])} piece{"s" if len(req["work"]) != 1 else ""} of their work: '
                 + ", ".join(f'{"back to the queue" if v == "queue" else "to " + self.member_name(v)}'
                             for v in sorted(set(req["work"].values()), key=str))] if req.get("work") else []
        btns = ""
        two, may = hub.asked_two(req)
        groups = hub.ask_refusal(me, PEOPLE)
        if not groups and hub.is_policy_owner(me) and me["kind"] == "person" and me["id"] != mid and not (two and hub.no_second_person(me["id"], req["by"])):
            btns += (f'<form method="post" action="/team/{e(mid)}/approve-disable" class="inline">'
                     f'<button class="danger">Approve: switch {e(m["name"])} off</button></form>')
        elif not groups and may and two and hub.no_second_person(me["id"], req["by"]) and me["id"] != mid and hub.may_approve_alone(me, "you asked for it"):
            btns += self._alone_form(me, f"/team/{e(mid)}/approve-disable")
        if me["id"] != mid and (me["id"] == req["by"] or hub.is_policy_owner(me)):  # never the one it is about
            btns += (f'<form method="post" action="/team/{e(mid)}/withdraw-disable" class="inline">'
                     f'<button class="secondary">{"Withdraw" if me["id"] == req["by"] else "Decline"}</button></form>')
        if two and me["id"] != mid and (held := hub.held_words(me["id"], req["by"])):
            btns = f'<p class="muted">{e(held)}</p>' + btns
        return [f'<div class="card"><p><b>Waiting for {second(two)}:</b> {self.member_name(req["by"])} asked '
                f'to switch {e(m["name"])} off: {e(req["reason"])}.' + (f' {e("; ".join(what))}.' if what else "")
                + f'</p>{btns}</div>']

    def _sponsors_said(self, some: bool, who: str = "") -> str:
        """Who may answer for an agent or a service, for a form that asks for one, with the way to the group (``who``: what else is asked
        of them); where nobody (``some`` False) is in it, that somebody is put in it first."""
        group = f'<a href="/records/{GROUP_TYPE}/{SPONSORS}">{e(self.hub._role_name(SPONSORS))}</a>'
        return (f"The person accountable for it, one of the group {group}{who}." if some else
                f"Nobody is in the group {group} yet, and the person accountable for it is one of them. Put somebody in it first, on that "
                f"person's own page.")

    def _sponsor_candidates(self, m: dict, leaving: str | None = None) -> tuple[list, list]:
        """Who may sponsor this agent or service: the people in Agent sponsors (not ``leaving``) who reach everything it reaches.
        Returns (those, [(person, why not)]) so a page can say why others of the group are missing."""
        hub, able, missing = self.hub, [], []
        for p in hub.members("person"):
            if p["id"] == leaving or hub.sponsor_refusal(p) is not None:
                continue
            beyond = hub.reach_beyond(p, m["id"])
            if beyond:
                missing.append((p, f"does not reach what it does ({', '.join(beyond)})"))
            else:
                able.append(p)
        return able, missing

    def _successor_roles(self, d: dict) -> str:
        """What someone needs to sponsor this agent or service, in words: what its roles reach of restricted
        information, and the roles of the organization that give each of it."""
        hub, rclasses = self.hub, self.hub.restricted_classes()
        needs: dict[tuple[str, str], set[str]] = {}
        for obj, rel, sub in hub.authz.read():
            if (sub.startswith("group:") and sub.endswith("#member") and rel in SCHEME_RELATIONS.values()
                    and obj.startswith("scheme:") and obj[7:] in rclasses):
                needs.setdefault(("reader" if rel == "viewer" else "writer", obj[7:]), set()).add(
                    sub.removeprefix("group:").removesuffix("#member"))
        mine = set(d.get("roles") or [])
        out = []
        for (rel, dc), roles in sorted(needs.items(), key=lambda kv: kv[0][1]):
            if roles & mine:
                givers = sorted(roles - mine) or sorted(roles)
                out.append(f'{"to read" if rel == "reader" else "to write"} {self._class_name(dc)} '
                           f'({" or ".join(self._role_words(r) for r in givers)})')
        return "; ".join(out)

    def _account_history(self, m: dict) -> str:
        """What a second policy owner weighs before approving roles: who holds the credential (how the passphrase
        was set, and with whose code), roles taken away lately, and the sessions open now. All from the track and the
        credentials store."""
        if m.get("kind") != "person":
            return ""
        hub, mid, lines = self.hub, m["id"], []
        row = hub.db.passphrases.get(mid)
        if not row:
            lines.append("No passphrase yet.")
        else:
            when = self._at(row.get("set_at", ""))
            if row.get("issued_by") and row["issued_by"] != mid:
                approved = f', approved by {self.who(row["approved_by"])}' if row.get("approved_by") else ""
                lines.append(f'Passphrase set {when} with a setup code given by {self._code_giver(row["issued_by"])}{approved}.')
                if hub.ends_with(m, (hub.role_request(mid) or {}).get("roles") or []):
                    lines.append("It ends when they get these groups, as one person alone gave the code: they get another, which a second policy "
                                 "owner approves.")
            else:
                lines.append(f"Passphrase set {when}.")
        since = (clock.real() - timedelta(days=90)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        removed = [ev for ev in hub.db.events.find({"subject": member_ref(mid), "action": "member.roles_changed",
                                                    "at": {"$gte": since}}, sort=[("_id", -1)], limit=20)
                   if (ev.get("data") or {}).get("removed")]
        for ev in removed[:5]:
            lines.append(f'{e(self._role_words(ev["data"]["removed"]))} taken away {self._at(ev["at"])} by '
                         f'{self.who(ev["actor"])}.')
        if not removed:
            lines.append("No groups taken away in the last 90 days.")
        now = clock.real().replace(microsecond=0).isoformat().replace("+00:00", "Z")
        n = hub.db.sessions.count({"member": mid, "revoked": 0, "expires_at": {"$gt": now}})
        lines.append(f'{n} open session{"s" if n != 1 else ""} now.' if n else "No open sessions now.")
        return ('<div class="account-history" data-chat="no"><p class="muted">Their account:</p><ul class="plain">'
                + "".join(f"<li>{x}</li>" for x in lines) + "</ul></div>")

    SERVERS = {"ollama": "Ollama", "litellm": "LiteLLM"}  # how a server that did not answer is named

    def _model_picks(self, mid: str, prof: dict) -> str:
        """The profile form's three model dropdowns, of the models the hub can reach now (``ModelGateway.offered``):
        any for its words, one that takes pictures for a photo or scan. What each offers is :mod:`nova.web.model_picks`."""
        hub, got = self.hub, self.hub.models.offered()
        down = ", ".join(self.SERVERS.get(b, b) for b in got["unreached"])
        model = prof.get("model", "")
        words = model_options(hub, got, model, agent=mid, none="" if model else "None named: answers by stand-in")
        seeing = model_options(hub, got, prof.get("vision_model", ""), sees=True,
                               none="None: it is told there is a picture it cannot see")
        reading = model_options(hub, got, prof.get("reading_model", ""), sees=True, none="None: a picture is not read first")
        note = (f" {e(down)} did not answer, so {'their' if ',' in down else 'its'} models are not listed."
                if down else "")
        return (f'<div class="field"><label>Model<select name="model" aria-describedby="m-{e(mid)} ask-{e(mid)}" '
                f'data-asks-note="ask-{e(mid)}">{words}</select>'
                f'</label><small id="m-{e(mid)}" class="help">The models Nova can reach now.{note}</small>'
                f'<small id="ask-{e(mid)}" class="help" role="status" hidden></small></div>'
                f'<div class="field"><label>Model for pictures<select name="vision_model" '
                f'aria-describedby="vm-{e(mid)}">{seeing}</select></label>'
                f'<small id="vm-{e(mid)}" class="help">A model that can see, shown a photo or scan a step carries.'
                f'</small></div>'
                f'<div class="field"><label>Model that reads pictures<select name="reading_model" '
                f'aria-describedby="rm-{e(mid)}">{reading}</select></label>'
                f'<small id="rm-{e(mid)}" class="help">A model made to read documents. Where a step\'s skill says how '
                f'a picture is read, this model reads its words and fields first, and the step is answered from '
                f'what it read.</small></div>')

    # an agent profile's thinking levels, as its form and a proposal show them: (key, label, what unsaid means)
    THINKING_KEYS = (("thinking", "Thinking on its work", "the model's default"),)

    def _thinking_picks(self, mid, prof) -> str:
        """How hard the agent's model thinks on its work: low, medium, high or max, or left unsaid."""
        out = ""
        for (k, label, unsaid), help_ in zip(self.THINKING_KEYS, (
                "How hard its model thinks on every step it works. A model with no thinking setting ignores it.",)):
            opts = "".join(f'<option value="{v}"{" selected" if (prof.get(k) or "") == v else ""}>{e(w)}</option>'
                           for v, w in (("", unsaid.capitalize()), ("low", "Low"), ("medium", "Medium"), ("high", "High"), ("max", "Max")))
            out += (f'<div class="field"><label>{label}<select name="{k}" aria-describedby="{k}-{e(mid)}">{opts}'
                    f'</select></label><small id="{k}-{e(mid)}" class="help">{help_}</small></div>')
        return out

    def _profile_forms(self, me, m) -> list[str]:
        """An agent's profile: the version in force, a proposed one waiting for a second person, the history."""
        hub, mid, out = self.hub, m["id"], []
        admin = hub.can(me, "member_admin", "organization:main")
        prof = {"max_risk": "low", "skills": [], **m["profile"]}
        gone = hub.model_unlisted(m)
        if gone:   # its model was stopped under Settings (or an upgrade took it away): said where the profile is shown
            out.append(f'<div class="error" role="status" id="model-unlisted">{e(gone)}</div>')
        prop = hub.agent_profile_proposal(mid)
        if prop:
            new = prop["profile"]
            rows = []
            if new.get("model", "") != prof.get("model", ""):
                rows.append(("Model", e(prof.get("model", "") or "—"), e(new.get("model", "") or "—")))
            if new.get("vision_model", "") != prof.get("vision_model", ""):
                rows.append(("Model for pictures", e(prof.get("vision_model", "") or "—"),
                             e(new.get("vision_model", "") or "—")))
            if new.get("reading_model", "") != prof.get("reading_model", ""):
                rows.append(("Model that reads pictures", e(prof.get("reading_model", "") or "—"),
                             e(new.get("reading_model", "") or "—")))
            if new.get("max_risk") != prof.get("max_risk"):
                rows.append(("Highest risk", e(prof["max_risk"].capitalize()), e(new["max_risk"].capitalize())))
            for k, label, unsaid in self.THINKING_KEYS:
                if new.get(k) != prof.get(k):
                    rows.append((label, e(str(prof.get(k) or unsaid).capitalize()), e(str(new.get(k) or unsaid).capitalize())))
            if bool(new.get("direct_writes")) != bool(prof.get("direct_writes")):
                words = lambda on: "Yes: by hand, outside its work" if on else "No: only through its work"
                rows.append(("Changes records directly", words(prof.get("direct_writes")),
                             words(new.get("direct_writes"))))
            if bool(new.get("settle")) != bool(prof.get("settle")):
                words = lambda on: ("Yes: it keeps a research list and settles it before it answers"
                                    if on else "No")
                rows.append(("Settles its questions before answering", words(prof.get("settle")),
                             words(new.get("settle"))))
            if sorted(new.get("answer_sources", [])) != sorted(prof.get("answer_sources", [])):
                rows.append(("Reads to answer a mention", e(source_words.list_words(hub, me, prof.get("answer_sources"))),
                             e(source_words.list_words(hub, me, new.get("answer_sources")))))
            if sorted(new.get("skills", [])) != sorted(prof["skills"]):
                def skills(xs, other):  # the whole list, with what the change adds or takes away marked
                    return ", ".join(f'<b>{e(self.human(x))}</b>' if x not in other else e(self.human(x))
                                     for x in xs) or "none"
                rows.append(("Skills", skills(prof["skills"], new.get("skills", [])),
                             skills(new.get("skills", []), prof["skills"])))
                if given := context_actions.gives(hub, mid, new.get("skills", [])):
                    before = context_actions.gives(hub, mid, prof["skills"])
                    rows.append(("Given what it may not open", "<br>".join(e(x) for x in before) or "none", "<br>".join(e(x) for x in given)))
            texts, read = "", ""
            if (new.get("frames") or []) != (prof.get("frames") or []):
                rows.append(("Frames of its own", e(self.frames_words(prof.get("frames") or [])),
                             e(self.frames_words(new.get("frames") or []))))
                texts, read = self._frames_to_read(me, hub.frame_changes(prof.get("frames") or [], new.get("frames") or []))
            table = "".join(f'<tr><th scope="row">{k}</th><td>{a}</td><td>{b}</td></tr>' for k, a, b in rows)
            away = new.get("model", "")
            if away and away != prof.get("model", "") and away not in hub.hosted_models(mid) and hub.off_premises(away):
                who = (getattr(hub.models, "hostable", lambda spec: None)(away) or {}).get("provider", "its provider")
                table += (f'<tr><th scope="row">Where its work goes</th><td>—</td><td>Approving lists '
                          f'{e(away.partition("/")[2])} for {e(m["name"])}: its work goes to {e(who)}, outside the '
                          f'organization.</td></tr>')
            btns = ""
            two, may = hub.asked_two(prop)
            groups = hub.ask_refusal(me, AGENTS)
            if not groups and hub.is_policy_owner(me) and me["kind"] == "person" and not (two and hub.no_second_person(me["id"], prop["author"])):
                btns += (f'<form method="post" action="/team/{e(mid)}/approve-profile" class="inline"><input '
                         f'type="hidden" name="version" value="{prop["version"]}">{read}<button>Approve version '
                         f'{prop["version"]}</button></form>')
            elif not groups and may and two and hub.no_second_person(me["id"], prop["author"]) and hub.may_approve_alone(me, "you proposed it"):
                btns += self._alone_form(me, f"/team/{e(mid)}/approve-profile",
                                         f'<input type="hidden" name="version" value="{prop["version"]}">{read}')
            if me["id"] == prop["author"] or hub.is_policy_owner(me):
                btns += (f'<form method="post" action="/team/{e(mid)}/withdraw-profile" class="inline"><input '
                         f'type="hidden" name="version" value="{prop["version"]}"><button class="secondary">'
                         f'{"Withdraw" if me["id"] == prop["author"] else "Decline"}</button></form>')
            if two and (held := hub.held_words(me["id"], prop["author"])):
                btns = f'<p class="muted">{e(held)}</p>' + btns
            said = self.from_chat_note("agent", mid, prop["version"], prop["author"], ("agent.profile_proposed", member_ref(mid)))
            out.append(f'<div class="card" id="proposed-profile">{said}<p><b>Waiting for {second(two)}:</b> '
                       f'{self.member_name(prop["author"])} proposed version {prop["version"]} of what {e(m["name"])} '
                       f'may do{": " + e(prop["note"]) if prop["note"] else ""}. Nothing changes until it is approved.'
                       f'</p><div class="tablewrap"><table><thead><tr><th scope="col"></th><th scope="col">In force'
                       f'</th><th scope="col">Proposed</th></tr></thead><tbody>{table}</tbody></table></div>{texts}'
                       f'<div class="actions">{btns}</div></div>')
        if admin or m["sponsor"] == me["id"]:
            risks = "".join(f'<label class="radio"><input type="radio" class="opt-input" name="max_risk" value="{r}"'
                            f'{" checked" if prof.get("max_risk", "low") == r else ""}> {r.capitalize()}</label>'
                            for r in ("low", "medium", "high"))
            titles = hub.skill_choices()
            boxes = "".join(f'<label class="radio multi" data-pick-row="{e(titles[k])}" data-pick-about="{e(k)}"{from_attr(hub.origin("skill", k))}>'
                            f'<input type="checkbox" class="opt-input" name="skills" value="{e(k)}"'
                            f'{" checked" if k in prof.get("skills", []) else ""}> {e(titles[k])}</label>'
                            for k in sorted(titles, key=lambda k: titles[k].casefold()))
            out.append(f'<h2>What it may do</h2><form method="post" action="/team/{e(mid)}/profile" class="card">'
                       f'<p class="muted">A change that adds (a higher risk, a skill, another model) is proposed, '
                       f'not made: it takes effect when a policy owner{" other than you" if hub.ask_rule(AGENTS)[0] else ""} approves it. Lowering the risk or '
                       f'the most thinking a person may choose, taking skills away or turning direct changes off, and nothing else, takes effect at once'
                       f'{" (a Frame taken away waits for approval too: it may hold a limit)" if hub.frames_offered() else ""}. Every version is kept, on '
                       f'the track.</p>'
                       f'{self._model_picks(mid, prof)}'
                       f'<fieldset class="choices options"><legend>Highest risk it may take</legend>{risks}</fieldset>'
                       f'{self._thinking_picks(mid, prof)}'
                       f'<fieldset class="choices options"><legend>Skills</legend><div class="pick-from" data-pick-list="Skills it has" '
                       f'data-pick-hint="Search skills">{boxes}</div></fieldset>'
                       f'<fieldset class="choices options"><legend>Records</legend><label class="radio multi">'
                       f'<input type="checkbox" class="opt-input" name="direct_writes" value="1"'
                       f'{" checked" if prof.get("direct_writes") else ""}> It may change records directly, '
                       f'outside the work it is given</label><p class="muted">Left off, the agent changes records '
                       f'only by answering the steps it is given: the workflow writes what it answers, within its '
                       f'skills, its highest risk and its owner\'s hold. Turned on, it may also create, change '
                       f'and move the records its groups may write, by the API or a tool, where none of those apply.'
                       f'</p></fieldset>'
                       f'<fieldset class="choices options"><legend>Research</legend><label class="radio multi">'
                       f'<input type="checkbox" class="opt-input" name="settle" value="1"'
                       f'{" checked" if prof.get("settle") else ""}> It settles its questions before it answers'
                       f'</label><p class="muted">It keeps a list of the questions it has to settle, shown as '
                       f'its progress, and is asked to carry on, a few times at most, while one is open.</p></fieldset>'
                       f'{source_words.form(hub, me, prof.get("answer_sources"))}{self._own_frames(me, m, prof)}'
                       f'<label>Why (for the reviewer)<input name="note" placeholder="what the change is for"></label>'
                       f'<button>Propose the change</button></form>')
        versions = hub.agent_profile_versions(mid)
        if versions:
            alone = hub.versions_approved_alone("agent.profile_approved", member_ref(mid))
            rows = "".join(
                f'<tr><td>v{v["version"]}</td><td><span class="badge {e(v["status"])}">{e(v["status"])}</span></td>'
                f'<td>{e(v["profile"].get("model", ""))}'
                f'{" (pictures: " + e(v["profile"]["vision_model"]) + ")" if v["profile"].get("vision_model") else ""}'
                f'{" (reads: " + e(v["profile"]["reading_model"]) + ")" if v["profile"].get("reading_model") else ""}'
                f' · {e(v["profile"].get("max_risk", "low"))} · '
                f'{"thinking " + e(v["profile"]["thinking"]) + " · " if v["profile"].get("thinking") else ""}'
                f'{e(", ".join(self.human(x) for x in v["profile"].get("skills", [])))}'
                f'{" · changes records directly" if v["profile"].get("direct_writes") else ""}'
                f'{" · settles its questions before answering" if v["profile"].get("settle") else ""}'
                f'{" · reads " + e(source_words.list_words(hub, me, v["profile"]["answer_sources"])) + " to answer a mention" if v["profile"].get("answer_sources") else ""}'
                f'{" · Frames: " + e(self.frames_words(v["profile"]["frames"])) if v["profile"].get("frames") else ""}</td>'
                f'<td>{self.who(v["author"]) if hub.db.members.get(v["author"]) else e(v["note"])}</td>'
                f'<td>{self._approved_by(v, alone)}</td></tr>' for v in versions)
            out.append(f'<details><summary>Profile versions ({len(versions)})</summary><div class="tablewrap"><table>'
                       f'<thead><tr><th scope="col"></th><th scope="col">Status</th><th scope="col">Profile</th>'
                       f'<th scope="col">Proposed by</th><th scope="col">Approved by</th></tr></thead><tbody>{rows}'
                       f'</tbody></table></div></details>')
        return out

    def _own_frames(self, me, m, prof) -> str:
        """The part of an agent's form that chooses the Frames of its own, with what it is given besides. Nothing where this Nova
        has no Frames."""
        hub = self.hub
        if not hub.frames_offered():
            return ""
        everyone = hub.frames_for_all()
        return (f'<fieldset class="choices options"><legend>Frames of its own</legend><input type="hidden" name="frames" value="1">'
                f'<p class="muted">{e(self.FRAMES_ARE)} Every agent is given: {e(self.frames_words(everyone))} '
                f'(<a href="/settings/frames">Frames</a>, under Settings). A Frame on both lists is given once: where the two name '
                f'different versions, this agent is given the one chosen here.</p>{self._frames_state()}'
                f'{self._frames_news(me, prof.get("frames") or [])}{self._frame_picks(prof.get("frames") or [])}</fieldset>')

    def _member_admin_forms(self, me, m) -> list[str]:
        hub, mid, out = self.hub, m["id"], []
        admin = hub.can(me, "member_admin", "organization:main")
        owner_path = not admin and me["kind"] == "person" and hub.is_policy_owner(me)  # two policy owners together
        pending = hub.role_request(mid)
        if pending:
            names = {r["id"]: r["name"] for r in hub.roles()}
            asked = ", ".join(e(names.get(r, r)) for r in pending["roles"]) or "no groups"
            btns = ""
            two, may = hub.asked_two(pending)
            groups = hub.ask_refusal(me, PEOPLE)
            asker = two and bool(hub.no_second_person(me["id"], pending["by"], *pending.get("asked_by", [])))
            if not groups and hub.is_policy_owner(me) and me["id"] != mid and not asker:
                btns += (f'<form method="post" action="/team/{e(mid)}/approve-roles" class="inline">'
                         f'<button>Approve these groups</button></form>')
            elif (not groups and hub.is_policy_owner(me) and (mid != me["id"] or hub.holds_key(me)) and (mid == me["id"] or asker)
                  and (may or not two) and hub.may_approve_alone(me, "you asked for it")):
                btns += self._alone_form(me, f"/team/{e(mid)}/approve-roles")
            if two and me["id"] != mid and (held := hub.held_words(me["id"], pending["by"], *pending.get("asked_by", []))):
                btns = f'<p class="muted">{e(held)}</p>' + btns
            if admin or hub.is_policy_owner(me):
                btns += (f'<form method="post" action="/team/{e(mid)}/withdraw-roles" class="inline">'
                         f'<button class="secondary">Withdraw the request</button></form>')
            out.append(f'<div class="card"><p><b>Waiting for {second(two)}:</b> {self.member_name(pending["by"])} '
                       f'asked that {e(m["name"])} be in {asked}.</p>{self._account_history(m)}{btns}</div>')
        if (admin or owner_path) and (mid != me["id"] or hub.holds_key(me)) and m["status"] == "active":
            note = ('<p class="muted">You do not manage members, so any change you ask for waits for a second policy '
                    'owner: two policy owners together can give someone a group that manages members.</p>'
                    if owner_path else "")
            out.append(f'<h2>Change groups</h2><form method="post" action="/team/{e(mid)}/roles" class="card">{note}'
                       f'<fieldset class="choices options"><legend>Groups {e(m["name"])} is in</legend>'
                       f'{self._role_boxes(m["roles"], pending["roles"] if pending else (), reasons=self._role_reasons(me, m["kind"], hub.db.members.get(m["sponsor"] or "") if m["kind"] != "person" else None), kind=m["kind"], me=me, fixed=hub.sign_in_from(m))}</fieldset>'
                       f'<button>{"Ask for these groups" if owner_path else "Save groups"}</button></form>')
        owner = me.get("kind") == "person" and hub.is_policy_owner(me)
        if not self.signed_in_by and (admin or owner or mid == me["id"] or (hub.policy_pending(CODE, mid) or {}).get("author") == me["id"]):
            out.append(self._waiting({"me": me}, CODE, mid))
        if ((admin or owner) and m["kind"] == "person" and mid != me["id"] and m["status"] == "active"
                and not self.signed_in_by):  # a gateway signs people in: no passphrase to issue
            has = hub.has_passphrase(mid)
            said = (f'<p>{e(m["name"])} {"has set a passphrase" if has else "has no passphrase yet"}. '
                    f'A one-time setup code lets them set {"a new one (if they forgot it)" if has else "one"}; '
                    f'an earlier unused code stops working.</p>')
            with hub.reach_memo():  # the very check the action makes, so the card never offers what is refused
                refusal = hub.setup_code_refusal(me, mid)
            if refusal and refusal["reach"]:  # whoever issues it can sign in as them: someone who reaches as far
                beyond = set(m["roles"]) & hub.beyond_roles(me)
                what = self._role_reach(beyond, me, many=True)
                words = "; ".join(f'as {self._role_words(r)} they {what[r]}' for r in sorted(beyond) if r in what)
                if refusal["beyond"]:
                    why = (f'{e(m["name"])} reaches information you do not'
                           f'{" (" + e(words) + ")" if words else ""}, so someone who does issues their setup code.')
                else:
                    why = (f'{e(m["name"])} approves changes or manages members, so a member admin issues their '
                           f'setup code.')
                if refusal["who"]:
                    who = ", ".join(e(n) for n in refusal["who"])
                    todo = f'Ask {who}: they may issue it.'
                else:
                    todo = (f'Nobody on the team may issue it, so the server holder (whoever looks after the '
                            f'computer Nova runs on) issues it there with '
                            f'<code>{e(hub.holder_setup_command(mid))}</code> and gives it to {e(m["name"])} '
                            f'in person or by phone.')
                out.append(f'<h2>Passphrase</h2><div class="card">{said}<p class="muted">{why}</p>'
                           f'<p>{todo}</p></div>')
            elif not refusal:
                two = hub.decides_here(m, coming=True)
                asked_two, may = hub.ask_rule(PEOPLE)
                others = [p["name"] for p in hub.policy_owners() if p["id"] != mid and not (asked_two and p["id"] == me["id"])
                          and not hub.ask_refusal(p, PEOPLE)] if two else []
                alone = two and asked_two and may and hub.may_approve_alone(me, "you asked for it")
                who = (f'{", ".join(e(n) for n in others)} may approve it.' if others else
                       'Nobody else here owns policy: you may approve it alone, giving a reason.' if alone else
                       f'Nobody else here owns policy, so whoever runs the server makes one with <code>{e(hub.holder_setup_command(mid))}</code>.')
                wait = (f'<p>{e(m["name"])} owns policy or manages members (or is to), so the code does nothing until {second(asked_two)} '
                        f'approves it. {who}</p>' if two else "")
                out.append(f'<h2>Passphrase</h2><div class="card">{said}{wait}<p class="muted">The code is for {e(m["name"])} alone. It ends their other '
                           f'sessions and old passphrase once they use it. They are told who gave it and when, and it goes on the track.</p>'
                           + (f'<form method="post" action="/team/{e(mid)}/setup-code" class="inline"><button class="secondary">'
                              f'{"Ask for a setup code" if two else "Issue a setup code"}</button></form>' if not two or others or alone else "")
                           + '</div>')
        if admin and m["kind"] == "service":
            chans = hub.channels_of(m)
            out.append(f'<h2>Delivers on</h2><div class="card"><p>{e(", ".join(chans) or "No outbox channel")}. A '
                       f'member admin grants or revokes one with <code>nova member channel {e(mid)} '
                       f'&lt;channel&gt; [--revoke] --as &lt;member admin&gt;</code>.</p></div>')
        if admin and m["kind"] != "person":
            able, missing = self._sponsor_candidates(m)
            opts = "".join(f'<option value="{e(p["id"])}"{" selected" if p["id"] == m["sponsor"] else ""}>'
                           f'{e(p["name"])}</option>' for p in able)
            if m["sponsor"] and m["sponsor"] not in {p["id"] for p in able}:
                why = "no longer reaches as far" if m["sponsor"] in {p["id"] for p, _ in missing} else "may not own it now"
                opts = f'<option value="" selected disabled>{e(self.member_name(m["sponsor"]))} ({why})</option>' + opts
            left_out = ("" if not missing else '<details><summary>Not offered ' f'({len(missing)})</summary>'
                        '<ul class="plain">' + "".join(f'<li>{e(p["name"])}: {e(why)}</li>' for p, why in missing)
                        + '</ul></details>')
            out.append(f'<h2>Owner</h2><form method="post" action="/team/{e(mid)}/sponsor" class="card">'
                       f'<label>The person accountable for {e(m["name"])}<select name="sponsor" required>'
                       f'{opts}</select></label>'
                       f'<small>{self._sponsors_said(bool(able or missing), f" who reaches everything {e(m["name"])} reaches")} The open '
                       f'approvals and notices about it move to the new owner.</small>{left_out}'
                       f'<button>Change the owner</button></form>')
        if m["kind"] == "agent":
            out += self._profile_forms(me, m)
        try:
            creds = hub.tokens(me, mid)
        except Denied:
            creds = []
        live = [c for c in creds if not c["revoked"]]
        if live:
            rows = "".join(f'<tr><td>{e(c["label"] or "—")}</td><td class="muted">{self._at(c["created_at"])}</td>'
                           f'<td>{self.who(c["issued_by"]) if c["issued_by"] else ""}</td><td><form method="post" '
                           f'action="/team/{e(mid)}/revoke" class="inline"><input type="hidden" name="credential" '
                           f'value="{e(c["id"])}"><button class="danger" data-confirm="Revoke this credential? Anything '
                           f'using it stops working.">Revoke</button></form></td></tr>' for c in live)
            out.append(f"<h2>Credentials</h2><div class='tablewrap'><table><thead><tr><th scope='col'>For</th>"
                       f"<th scope='col'>Issued</th><th scope='col'>By</th><th scope='col'></th></tr></thead>"
                       f"<tbody>{rows}</tbody></table></div>")
        return out

    def post_member(self, req, mid, verb):
        f, me, hub = self.form(req), req["me"], self.hub
        if verb == "token":
            tok = hub.issue_token(me, mid, f.get("label", ""))
            return self.page_member(req, mid, new_token=tok)
        if verb == "setup-code":
            return self.page_member(req, mid, setup=hub.issue_setup_code(me, mid))
        if verb in ("roles", "approve-roles", "withdraw-roles", "sponsor", "profile", "approve-profile",
                    "withdraw-profile", "ask-disable", "withdraw-disable", "revoke"):
            many = lambda k: f.get(k, []) if isinstance(f.get(k), list) else ([f[k]] if f.get(k) else [])
            if verb == "roles":
                hub.set_roles(me, mid, many("roles"))
            elif verb == "approve-roles":
                hub.approve_roles(me, mid, self._alone_reason(req, f))
            elif verb == "withdraw-roles":
                hub.withdraw_roles(me, mid)
            elif verb == "sponsor":
                hub.set_sponsor(me, mid, str(f.get("sponsor", "")))
            elif verb == "profile":
                offered = hub.skill_choices()  # a skill the form did not list (retired, say) is not lost by saving
                kept = [x for x in hub.member(mid)["profile"].get("skills", []) if x not in offered]
                hub.propose_agent_profile(me, mid, {"model": str(f.get("model", "")),
                                                    "vision_model": str(f.get("vision_model", "")),
                                                    "reading_model": str(f.get("reading_model", "")),
                                                    "max_risk": f.get("max_risk"),
                                                    "thinking": str(f.get("thinking", "")),
                                                    "skills": many("skills") + kept,  # what the form did not list stays
                                                    "direct_writes": bool(f.get("direct_writes")),
                                                    "settle": bool(f.get("settle")),
                                                    "answer_sources": source_words.from_form(
                                                        hub, me, f, hub.member(mid)["profile"].get("answer_sources")),
                                                    **({"frames": self.frame_choices(
                                                        f, hub.member(mid)["profile"].get("frames") or [])}
                                                       if f.get("frames") else {})},
                                          str(f.get("note", "")))
            elif verb == "approve-profile":
                hub.approve_agent_profile(me, mid, int(f.get("version") or 0), alone=self._alone_reason(req, f),
                                          frames_read=f.get("frames_read") or ())
            elif verb == "withdraw-profile":
                hub.withdraw_agent_profile(me, mid, int(f.get("version") or 0), str(f.get("reason", "")))
            elif verb == "ask-disable":
                hand, stop = self._fates(f)
                hub.request_switch_off(me, mid, str(f.get("reason", "")), hand_over=hand, stop=stop,
                                       work=self._work_choices(f, mid))
            elif verb == "withdraw-disable":
                hub.withdraw_switch_off(me, mid)
            else:
                hub.revoke_token(me, mid, str(f.get("credential", "")))
            done = self.MEMBER_DONE.get(verb)
            raise Redirect(f"/team/{mid}" + (f"?done={verb}" if done else ""))
        if verb == "approve-disable":
            out = hub.approve_switch_off(me, mid, self._alone_reason(req, f))
        else:
            hand, stop = self._fates(f)
            out = hub.set_status(me, mid, "active" if verb == "enable" else "disabled", f.get("reason", ""),
                                 hand_over=hand, stop=stop, work=self._work_choices(f, mid))
        if out.get("roles_left_empty"):
            return self.page_member(req, mid, empty=out["roles_left_empty"])
        raise Redirect(f"/team/{mid}" + ("?done=approve-disable" if verb == "approve-disable" else ""))

    # ------------------------------------------------------------------------------------------ track, outbox, schedule
    def page_track(self, req):
        if not self.hub.is_policy_owner(req["me"]):  # who opened what is itself personal health information
            raise Denied(f"the track is read by {self.hub.policy_owners_words()}")
        v = self.hub.verify(full=False)  # the events since the last verify; 'nova verify' checks them all
        checked = ""
        if v["ok"] and v.get("from"):
            n = v.get("checked_now", 0)
            if not n:
                checked = (f' No new events since #{v["from"]}; all {v["events"]} were checked at '
                           f'{self._at(v["earlier_at"])} (<code>nova verify</code> checks them all again).')
            else:
                before = v["events"] - n
                checked = (f' This view checked the {n} new event{"s" if n != 1 else ""} just now; the {before} '
                           f'before {"were" if before != 1 else "was"} checked at {self._at(v["earlier_at"])} '
                           f'(<code>nova verify</code> checks them all again).')
        banner = (f'<div class="ok">The track verifies: {v["events"]} events, each chained to the one before, every '
                  f'signature valid.{checked}</div>' if v["ok"] else
                  '<div class="error"><p>The track does not verify:</p><ul>'
                  + "".join(f"<li>{e(p)}</li>" for p in v["problems"]) + "</ul></div>")
        q = req["query"]
        actor = q.get("actor")
        flt: dict = {"actor": actor} if actor else {}
        before = int(q["before"]) if str(q.get("before") or "").isdigit() else None
        if before:
            flt["seq"] = {"$lt": before}
        page = self.hub.db.events.find(flt, sort=[("seq", -1)], limit=self.TRACK_PAGE + 1)  # one page, by index
        more, page = len(page) > self.TRACK_PAGE, page[:self.TRACK_PAGE]
        nav = []
        if before:
            nav.append(f'<a href="/track{"?actor=" + urllib.parse.quote(actor) if actor else ""}">Newest</a>')
        if more:
            nav.append(f'<a href="/track?{"actor=" + urllib.parse.quote(actor) + "&" if actor else ""}'
                       f'before={page[-1]["seq"]}">Older events</a>')
        nav_html = f'<p class="muted">{" · ".join(nav)}</p>' if nav else ""
        return self.layout(req, "Track", crumbs=[("/settings", "Settings"), (None, "Track")], body=banner + "<p class='muted'>Every action, by whom, and what caused it. Open an "
                           "event to see its whole chain of causes. <a href='/access'>Who accessed a file</a></p>"
                           + self._events(page, req["me"]) + nav_html)

    TRACK_PAGE = 100  # events on one page of the track

    def page_access(self, req):
        """Who saw or changed a subject's file: the privacy officer's report, on screen or as CSV."""
        q, me = req["query"], req["me"]
        typed = q.get("subject", "").strip()
        if not self.hub.is_policy_owner(me):  # before anything is looked up by what was typed
            if typed:
                self.hub.access_report(me, typed)  # refused there, and the refusal is on the track
            raise Denied(f"who accessed a file is reported by {self.hub.policy_owners_words()}")
        sts = [sd["type"] for sd in self.subjects]
        whose = self.main["label"] if len(sts) == 1 else "Whose file" if sts else "Which record"
        crumbs = [("/settings", "Settings"), (None, "Access report")]
        # suggestions; any file is found by typing
        opts = "".join(f'<option value="{e(self._reported_name(r))}"></option>' for r in self._reported_recent(me, sts, SHOWN))
        subject, found = self._reported(me, typed) if typed else ("", [])
        picked = typed
        if subject == typed and subject:  # come by a link: its name, not its address
            rec = None if self._reported_closed(me, subject) else self.hub.records.read(*subject.split("/", 1))
            picked = self._reported_name(rec) if rec else subject
        form = (f'<form method="get" action="/access" class="card"><label>{e(whose)}'
                f'<input name="subject" value="{e(picked)}" list="subjects" required autocomplete="off" '
                f'placeholder="A key or a title"><small>{e(self.REPORTED_HELP)}</small></label>'
                f'<datalist id="subjects">{opts}</datalist><button>Report</button></form>')
        if not subject:
            return self.layout(req, "Access report", (form + self._reported_none(me, typed, found)) if typed else
                               self._unreviewed_html() + form, crumbs=crumbs)
        rows, line = self.hub.access_report(me, subject), exportmod.limits_line(self.hub, me, "report")
        if q.get("format") == "csv":
            import csv
            import io
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["when", "who", "name", "kind", "action", "record", "how", "event"])
            from ..export import csv_cell as cell  # a spreadsheet must not read a name as a formula
            for r in rows:
                if re.match(r"(work item item|run run)-", str(r["how"])) and "<a " not in (said := self._how(r["how"], me, report=True)):
                    r = {**r, "how": html.unescape(said)}   # work they may not open: in the page's words, with no id of it
                w.writerow([cell(r[k]) for k in ("at", "who", "name", "kind", "action", "record", "how", "seq")])
            if line:
                w.writerow([line])
            name = re.sub(r"[^\w.-]", "_", subject)
            return ({"Content-Type": "text/csv; charset=utf-8",
                     "Content-Disposition": f'attachment; filename="access-{name}.csv"'}, buf.getvalue().encode())
        what = {"record.viewed": "Opened", "exported": "Exported", "created": "Created", "updated": "Changed", "transitioned": "Moved on",
                "signed": "Signed"}
        trs = "".join(f'<tr><td class="muted">{self._at(r["at"])}</td><td>{self.who(r["who"])}</td>'
                      f'<td>{e(what.get(r["action"].split(".")[-1], what.get(r["action"], self.human(r["action"]))))}'
                      f'</td><td>{self.record_link(r["record"]) if r["record"] else ""}</td><td>{self._how(r["how"], me, report=True)}</td>'
                      f'<td><a href="/track/{r["seq"]}">#{r["seq"]}</a></td></tr>' for r in rows)
        table = ("<div class='tablewrap'><table><thead><tr><th scope='col'>When</th><th scope='col'>Who</th>"
                 "<th scope='col'>What</th><th scope='col'>Record</th><th scope='col'>How</th>"
                 f"<th scope='col'>Event</th></tr></thead><tbody>{trs}</tbody></table></div>" if rows
                 else "<p class='muted'>No one has opened or changed this file.</p>")
        dl = (f'<p><a class="btn secondary" href="/access?subject={urllib.parse.quote(subject)}&amp;format=csv">'
              f'Download CSV</a> <span class="muted">{schema.counted(len(rows), 'event')} across every record in the file, people '
              f'and agents alike. Running this report is itself recorded.</span></p>'
              + (f'<p class="muted" role="note">{e(line)}</p>' if line else ""))
        try:
            whose = None if self._reported_closed(me, subject) else self.hub.records.read(*subject.split("/", 1))
        except Exception:  # noqa: BLE001
            whose = None
        head = f"<h2>{e(self.hub.short_title(whose))}</h2>" if whose else ""
        return self.layout(req, "Access report", form + head + dl + table, crumbs=crumbs)

    def _unreviewed_html(self, days: int = 90) -> str:
        """Emergency access that nobody could review in full (``access.unreviewed``: the file's directive keeps it
        from every reviewer): who opened which file and when, and who was told without the reason. For policy
        owners, at the top of the access report, so it is read and not only written."""
        since = (clock.real() - timedelta(days=days)).replace(microsecond=0).isoformat().replace(
            "+00:00", "Z")
        evs = self.hub.db.events.find({"action": "access.unreviewed", "at": {"$gte": since}}, sort=[("_id", -1)],
                                      limit=50)
        if not evs:
            return ""
        rows, me = [], self.reader()
        viewer = Viewer(self.hub, me)
        viewer.work_ahead(evs)
        for ev in evs:
            data = ev.get("data") or {}
            told = [t for t in data.get("told") or [] if t]
            subj = data.get("subject") or ""
            rows.append(f'<tr><td class="muted">{self._at(ev["at"])}</td><td>{self.who(ev["actor"])}</td>'
                        f'<td>{self._event_on(me, Viewer.LIMITED) if viewer.limited(ev) else self.record_link(subj) if subj else ""}</td>'
                        f'<td>{", ".join(self.who(t) for t in told) + " (without the reason)" if told else "Nobody"}'
                        f'</td><td><a href="/track/{ev["seq"]}">#{ev["seq"]}</a></td></tr>')
        return (f'<div class="warn" role="status"><p><b>Emergency access nobody could review in full '
                f'({len(evs)} in the last {days} days).</b> The file\'s directive kept it from every reviewer, so '
                f'nobody was shown why it was opened. Ask the person who opened it; the server holder can read the '
                f'reason on the track.</p></div><div class="tablewrap"><table><thead><tr><th scope="col">When</th>'
                f'<th scope="col">Who opened it</th><th scope="col">File</th><th scope="col">Told</th>'
                f'<th scope="col">Event</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>')

    HOW_WORDS = {"opened": "Opened it", "file": "Opened its file", "history": "Read its history",
                 "whole file": "Opened the whole file", "chart": "Opened the chart",  # (older events)
                 "export": "Exported it", "office": "Opened its file to edit",
                 "withheld": "Opened it (withheld)", "chat": "In a chat", "mcp": "Through a connection (MCP)",
                 "key": "Found it by its key"}

    def _how(self, how, me: dict | None = None, *, report: bool = False) -> str:
        """How a record was reached, in words: a work item, a piece of work or a record it was reached from by its
        title and a link, never its id (``Hub.note_view``'s ``how``); one that is not theirs to open by no more than that. ``report``: for
        whoever audits who saw a record (the access report, Who viewed it), told what kind of work that was, by its workflow's name."""
        how = str(how or "")
        m = re.fullmatch(r"work item (item-[\w-]+)", how)
        if m:
            if me is None or not Viewer(self.hub, me).item_open(m.group(1)):
                return self._in_work_not_theirs((self.hub.db.items.get(m.group(1)) or {}).get("run_id") if report else None)
            row = self.hub.engine.item_told(me, self.hub.engine.item(m.group(1)))
            return f'In the work item <a href="/items/{e(m.group(1))}">{e(row["title"])}</a>'
        m = re.fullmatch(r"run (run-[\w-]+)", how)
        if m:
            run = self.hub.db.runs.get(m.group(1))
            if me is None or not run or not may_see_run(self.hub, me, run):
                return self._in_work_not_theirs(run and run["id"] if report else None)
            return f'In the work <a href="{e(self.run_href(m.group(1)))}">{e(self.hub.run_title(me, run))}</a>'
        m = re.fullmatch(r"(linked to|part of|whole file of|chart of) (\S+/\S+)", how)
        if m:
            said = {"linked to": "Linked from", "part of": "Part of", "whole file of": "In the whole file of",
                    "chart of": "In the chart of"}[m.group(1)]
            link = self._ref_html(me, m.group(2)) if me is not None else None
            return f"{said} {link or e(self._type_label(m.group(2).split('/', 1)[0]))}"
        m = re.fullmatch(r"outbox message (\S+)", how)
        if m:
            return f"In a message (outbox {e(m.group(1))})"
        m = re.fullmatch(r"mcp (\S+)/resource", how)
        if m:
            return f"Through the connection {e(m.group(1))} (MCP)"
        return e(self.HOW_WORDS.get(how) or self.human(how)) if how else ""

    def _in_work_not_theirs(self, run_id: str | None) -> str:
        """Work they may not open: by its workflow's name where a run is given, and never by its own title, its record or an id."""
        run = self.hub.db.runs.get(run_id) if run_id else None
        try:
            return f"In the work “{e(self.hub.workflow(run['workflow_id'], run['version'])[0].title)}”, which you may not open" if run \
                else f"In {self.NOT_THEIRS}"
        except NotFound:   # the workflow is no longer known here
            return f"In {self.NOT_THEIRS}"

    def page_chain(self, req, seq):
        chain = self._chain_of(req["me"], seq)
        last = Viewer(self.hub, req["me"]).event(chain[-1])   # (its words as they are told; whether its signature is good is asked of the event itself)
        sig = ""
        att = (last.get("data") or {}).get("attested")
        if att and not last.get("signature"):
            sig = (f'<div class="muted">Decided by {self.who(att.get("agent") or last["actor"])} (an agent) at '
                   f'{e(last["at"])}: “{e(str(att.get("meaning", "")))}”. This is the agent\'s attested decision, '
                   f'not a signature: agents never sign.</div>')
        if last.get("signature"):
            okay = self.hub.track.verify_signature(chain[-1])
            meaning = (last["data"].get("signed") or {}).get("meaning")
            sig = (f'<div class="{"ok" if okay else "error"}">Signed by {self.who(last["actor"])} at {e(last["at"])}'
                   + (f': “{e(str(meaning))}”' if meaning else "") + f' — signature {"valid" if okay else "INVALID"}</div>')
        return self.layout(req, f"Event #{seq} and what caused it", crumbs=[("/settings", "Settings"), ("/track" if "track" in self.setup_pages(req["me"]) else None, "Track"), (None, f"#{seq}")], body=
                           sig + "<p class='muted'>From the first cause down to this event.</p>" + self._events(chain, req["me"]))

    def _class_name(self, cid: str) -> str:
        return self._class_title(cid).lower()

    def _class_in_a_sentence(self, cid: str) -> str:
        """A data class's name in the middle of a sentence: each word whose only capital is its first letter is
        lowercased ("Project work" -> "project work"); a word with any other capital stays ("McKay", "RFQ")."""
        return " ".join(w.lower() if w[:1].isupper() and w[1:] == w[1:].lower() else w
                        for w in self._class_title(cid).split(" "))

    def _class_title(self, cid: str) -> str:
        """A data class as it names itself (its ``name``, else its id as written), not lowercased."""
        dcs = self.hub.pack.all_data_classes() if self.hub.pack else []
        return next((d.get("name") or cid for d in dcs if d["id"] == cid), cid)

    def _may_open_outbox(self, me) -> bool:
        return self.hub.may_open_outbox(me)

    def _message_about(self, r) -> str | None:
        """Whose message it is (a client's record), for the record of who saw their information."""
        return self.hub.message_about(r)

    def _message_kept(self, me, r) -> str | None:
        """The words shown in place of a message a subject's directive keeps from the reader: neither its subject
        line nor its body, both of which may quote the file."""
        if not self.hub.message_restricted(me, r):
            return None
        return f'<span class="muted">{e(self.hub.message_kept_note(r, me))}.</span>'

    OUTBOX_STATUS = {"queued": "Waiting for the connector", "sending": "Being sent", "sent": "Sent",
                     "failed": "Failed", "delivered": "Delivered by hand",
                     "refused": "Refused: no consent", "held": "Held: not sent", "dropped": "Dropped: not sent",
                     "withdrawn": "Withdrawn (a sign-in code, used or expired)"}

    def _recipient_html(self, me, r) -> str:
        """Whom a message is to, named: a member, a role, or the record it is sent to by its title (linked for whoever
        reads its type; a restricted record, and one they may not open, is named neutrally). The stored recipient when none of these
        reads."""
        to = str(r.get("recipient") or "")
        kind, _, rest = to.partition(":")
        if kind == "member" and rest:
            return e(self.member_name(rest))
        if kind == "role" and rest:
            try:
                return "anyone in " + e(self.hub.role(rest).get("name") or rest)
            except Exception:  # noqa: BLE001 - a role since removed
                return e(to)
        rt = self.hub.record_type(kind.split("/", 1)[0]) if "/" in to else None
        if rt is not None and self._record_closed(me, to):
            return f'<span class="muted">{e(rt.label)} you may not open</span>'
        if rt is not None:
            own = self.hub.resolve_ref(to)
            rec = self.hub.face_of(me, self.hub.records.read(*own.split("/", 1))) if own else None
            if rec is not None:
                return self._family_link(own, rec)
        return e(to)

    def _message_status(self, r) -> str:
        cls = {"sent": "done", "delivered": "done", "withdrawn": "done", "dropped": "done", "failed": "overdue",
               "refused": "overdue", "held": "overdue"}.get(r["status"], "due")
        out = f'<span class="badge {cls}">{e(self.OUTBOX_STATUS.get(r["status"], r["status"]))}</span>'
        if r["status"] in ("queued", "sending") and r.get("escalated"):
            out += ' <span class="badge overdue">Late</span>'
        by = r.get("done_by") or (r.get("claimed_by") if r["status"] == "sending" else None)
        if by:
            out += f'<div class="muted">{e(self.member_name(by))}{" · " + self._at(r["done_at"]) if r.get("done_at") else ""}</div>'
        return out

    def _deliver_form(self, me, r) -> str:
        if r["status"] == "held":
            return self._held_form(me, r)
        if not self.hub.may_deliver_by_hand(me, r):
            return ""
        return (f'<form method="post" action="/outbox/{r["id"]}/delivered" class="inline deliver">'
                f'<input name="note" required maxlength="2000" placeholder="how: who you reached, and when" '
                f'aria-label="How it was delivered"><button class="secondary">Mark delivered by hand</button></form>')

    def _held_form(self, me, r) -> str:
        """The way on for a message that is held: to send it, once no limit holds for what it is about, or to drop it."""
        if not self.hub.may_decide_held(me, r):
            return ""
        def button(verb, word, cls=""):
            return f'<form method="post" action="/outbox/{r["id"]}/{verb}" class="inline"><button{cls}>{word}</button></form>'
        still = bool(self.hub.messages_limited([r]))
        says = "Once that record is not limited any more, it can be sent here." if still else "That record is not limited any more: it can be sent."
        return (f'<p class="muted">{says}</p><div class="form-actions">{"" if still else button("send", "Send it")}'
                f'{button("drop", "Drop it", " class=secondary")}</div>')

    def _message_carries(self, me, r, readable: bool) -> str:
        """Where a message to an outside party goes (the address copied onto it), and the files it carries, linked
        for a person who may deliver it by hand: shown with its words, to whoever reads them."""
        if not readable:
            return ""
        out = f'<div class="muted">To {e(r["address"])}</div>' if r.get("address") else ""
        files = r.get("files") or []
        if files:
            hand = self.hub.may_deliver_by_hand(me, r)
            out += "<div>With " + ", ".join(
                f'<a href="/outbox/{r["id"]}/files/{e(f["blob"])}">{e(f.get("name") or "a file")}</a>' if hand
                else e(f.get("name") or "a file") for f in files) + "</div>"
        return out

    def _message_card(self, me, oid) -> str:
        """The message a notice is about, with the way to mark it delivered by hand (for whoever reads it)."""
        try:
            r = self.hub._message(oid, me)
        except NotFound:
            return '<div class="card"><p class="muted">The message is gone.</p></div>'
        readable = self.hub.may_read_message(me, r)
        if readable and self._message_about(r):
            self.hub.note_view(me, self._message_about(r), how=f"outbox message {r['id']}")
        kept = self._message_kept(me, r)
        words = (f'<p><b>{e(r["subject"])}</b></p><p>{e(r["body"])}</p>{self._message_carries(me, r, True)}'
                 if readable else
                 f'<p>The message is not shown. {kept}</p>' if kept else
                 '<p class="muted">The message is not shown: it holds information you do not read.</p>')
        why = f'<p class="muted">{e(r["note"])}</p>' if r.get("note") and readable else ""
        return (f'<div class="card"><p>{e(r["channel"].capitalize())} message #{r["id"]} to {self._recipient_html(me, r)}: '
                f'{self._message_status(r)}</p>{words}{why}{self._deliver_form(me, r)}'
                f'<p class="muted"><a href="/outbox#msg-{r["id"]}">In the outbox</a></p></div>')

    def _outbox_to(self) -> str:
        """Whom the outbox's messages are to, in the organization's words (people, when it names no subject)."""
        return self.main["plural"].lower() if self.main else "people"

    def page_outbox(self, req):
        me = req["me"]
        if not self._may_open_outbox(me):
            raise Denied(f"the outbox holds messages to {self._outbox_to()}: it is read by members who read "
                         f"{self._class_name(self.hub.message_class)}")
        reach = self.reach_of(me)
        there = lambda rows: self.hub.messages_there(me, rows, reach)  # noqa: E731
        rows = there(self.hub.db.outbox.find({}, sort=[("id", -1)], limit=1000 if reach.limited_somewhere() else 200))[:200]
        flash = ""
        q = req.get("query") or {}
        try:
            gone = int(q.get("refused") or 0)
            asked = int(q.get("msg") or 0)  # a message linked to from its work: shown even if older than the rest
        except (TypeError, ValueError):
            gone = asked = 0
        if asked and not any(r["id"] == asked for r in rows):
            rows += there([r for r in [self.hub.db.outbox.get(asked)] if r is not None])
        if acting.is_model(me):   # nothing about a record that is not the chat's to see
            rows = [r for r in rows if acting.may_see_ref(self.hub, me, self._message_about(r))]
        refused = next(iter(there([r for r in [self.hub.db.outbox.get(gone) if gone else None] if r is not None])), None)
        if refused is not None and refused.get("status") in ("refused", "held"):
            # the stored refusal, never words from the address: who may read the message reads why it was refused
            why = (f': {e(refused["note"])}' if refused.get("note") and self.hub.may_read_message(me, refused)
                   else "")
            flash = (f'<div class="flash error" role="alert"><p>Message #{refused["id"]} was not delivered: it is '
                     f'{refused["status"]}{why.rstrip(".")}.</p></div>')
        body = []
        for r in rows:
            readable = self.hub.may_read_message(me, r)
            about = self._message_about(r)
            if readable and about:
                self.hub.note_view(me, about, how="outbox")
            kept = self._message_kept(me, r)
            words = (f'<b>{e(r["subject"])}</b><div>{e(r["body"])}</div>{self._message_carries(me, r, True)}'
                     if readable else
                     f'<div>Not shown. {kept}</div>' if kept else
                     f'<div class="muted">Not shown: it holds '
                     f'{e(", ".join(self._class_name(c) for c in self.hub.message_missing(me, r)))} '
                     f'information you do not read.</div>')
            note = (f'<div class="muted">{"Why" if r["status"] in ("failed", "refused", "held", "dropped") else "Note"}: {e(r["note"])}</div>'
                    if r.get("note") and readable else "")
            body.append(f'<tr id="msg-{r["id"]}"><td class="muted">{self._at(r["at"])}</td>'
                        f'<td>{e(r["channel"])}</td><td>{self._recipient_html(me, r)}</td><td>{words}</td>'
                        f'<td>{"<a href=" + e(self.run_href(r["run_id"])) + ">the work</a>" if r["run_id"] and not kept else ""}</td>'
                        f'<td>{self._message_status(r)}{note}{self._deliver_form(me, r)}</td></tr>')
        body = "".join(body)
        return self.layout(req, "Outbox", crumbs=[("/settings", "Settings"), (None, "Outbox")], body=flash + "<p class='muted'>Messages the organization has queued to send (portal, "
                           "fax, pages). A delivery connector sends each one and reports it sent or failed; one still "
                           "waiting past its channel's deadline is escalated, and a page is given to a person to phone. "
                           "Whoever reads a message may mark it delivered by hand, saying how. "
                           "One to somebody outside the organization "
                           "about a record that is limited to some people is held, and is here for whoever may open that record.</p>"
                           f"<table><tr><th>When</th><th>Channel</th><th>To</th><th>Message</th><th></th>"
                           f"<th>Status</th></tr>{body}</table>")

    def post_outbox_delivered(self, req, oid):
        me = req["me"]
        if not self._may_open_outbox(me):
            raise Denied(self.hub.outbox_words())
        try:
            self.hub.outbox_delivered_by_hand(me, oid, str(self.form(req).get("note", "")))
        except Invalid:
            row = self.hub.db.outbox.get(int(oid))
            if row is None or row.get("status") not in ("refused", "held"):
                raise  # not said how, or no longer open: the form's own refusal
            # refused or held at delivery (it is commercial, or its record is limited since): the outbox again at that row, saying so
            raise Redirect(f"/outbox?refused={int(oid)}#msg-{int(oid)}")
        raise Redirect(f"/outbox#msg-{int(oid)}")

    def post_outbox_held(self, req, oid, verb):
        """Send a message that was held, or drop it."""
        me = req["me"]
        if not self._may_open_outbox(me):
            raise Denied(self.hub.outbox_words())
        (self.hub.outbox_send_held if verb == "send" else self.hub.outbox_drop)(me, oid)
        raise Redirect(f"/outbox#msg-{int(oid)}")

    # ---- the delivery connector's API
    def api_outbox(self, req):
        me = req["me"]
        if me["kind"] != "service":
            raise Denied("the outbox API is for delivery connectors (services); people use the outbox page")
        return {"channels": self.hub.channels_of(me), "messages": self.hub.outbox_pending(me)}

    def api_outbox_file(self, req, oid, blob):
        """A file the message carries, for the connector that claimed it (``Hub.outbox_file``)."""
        me = req["me"]
        if me["kind"] != "service":
            raise Denied("the outbox API is for delivery connectors (services); people use the outbox page")
        return file_response(*self.hub.outbox_file(me, oid, blob))

    def get_outbox_file(self, req, oid, blob):
        """A file a message carries, for a person who may deliver it by hand."""
        me = req["me"]
        if not self._may_open_outbox(me):
            raise Denied(f"the outbox holds messages to {self._outbox_to()}: it is read by members who read "
                         f"{self._class_name(self.hub.message_class)}")
        return file_response(*self.hub.outbox_file(me, oid, blob))

    def api_outbox_verb(self, req, oid, verb):
        me = req["me"]
        if me["kind"] != "service":
            raise Denied("the outbox API is for delivery connectors (services); people use the outbox page")
        d = self.body_json(req) if req["body"] else {}
        if verb == "claim":
            return self.hub.outbox_claim(me, oid)
        if verb == "sent":
            return self.hub.outbox_sent(me, oid, str(d.get("reference", "") or ""))
        return self.hub.outbox_failed(me, oid, str(d.get("reason", "") or ""))

# The blocks a new one starts from, as JSON (what the editor reads and saves).
NEW_BLOCKS = {
    "python": r'''{
  "id": "my-block",
  "title": "My block",
  "runtime": "python",
  "summary": "What it decides, in a sentence.",
  "code": [
    "def run(input):",
    "    total = input[\"amount\"] * (1 + input[\"rate\"] / 100)",
    "    return {\"total\": round(total, 2)}",
    ""
  ],
  "input": [
    {
      "name": "amount",
      "type": "number",
      "required": true
    },
    {
      "name": "rate",
      "type": "number",
      "default": 15,
      "help": "percent"
    }
  ],
  "output": [
    {
      "name": "total",
      "type": "number",
      "required": true
    }
  ]
}
''',
    "prompt": r'''{
  "id": "my-prompt",
  "title": "My prompt",
  "runtime": "prompt",
  "summary": "What the agent does, in a sentence.",
  "prompt": [
    "Summarise {{input.text}} in a {{input.style}} way, for the person who reviews it next.",
    ""
  ],
  "input": [
    {
      "name": "text",
      "type": "text",
      "required": true
    },
    {
      "name": "style",
      "type": "choice",
      "choices": ["short", "detailed"],
      "default": "short"
    }
  ],
  "output": [
    {
      "name": "summary",
      "type": "text",
      "required": true
    }
  ]
}
''',
    "external": r'''{
  "id": "my-engine-step",
  "title": "My engine step",
  "runtime": "external",
  "engine": "webhook",
  "target": "my-flow",
  "summary": "What the engine does, in a sentence.",
  "input": [
    {
      "name": "reference",
      "type": "string",
      "required": true
    }
  ],
  "output": [
    {
      "name": "result",
      "type": "string",
      "required": true
    }
  ]
}
''',
}

# what the editor reads of a declared parameter (``fields.check_param_spec``'s keys it draws a control from)
PARAM_KEYS = {"name", "label", "type", "required", "help", "choices", "labels", "of", "by_name", "columns", "key", "value", "fields_of", "one", "tick", "states_of", "made_from", "named_by"}

# A workflow to start from, as JSON: only its start, the states are the author's. SUBJECT is the organization's own (App._new_workflow). Who may start it and
# who takes each way out are lists of groups in the organization's access (the workflow's Access tab), not written here.
NEW_WORKFLOW = r'''{
  "id": "my-workflow",
  "title": "My workflow",
  "record": "SUBJECT",
  "summary": "What this workflow is for, in a sentence or two.",
  "start": {},
  "state": [],
  "edge": []
}
'''



# a hub with no pack (a test of one page): a subject in the core's own words
NO_SUBJECT = {"type": "Subject", "label": "Subject", "plural": "Subjects", "path": "subjects", "icon": "people",
              "registered_event": "", "register_label": "", "search_hint": "name or number"}


# ================================================================================================== server
class _Any:
    """The pattern of a route that was matched by its address already (a module's: ``nova/hooks.py``)."""

    @staticmethod
    def match(path):
        return _Any

    @staticmethod
    def groupdict():
        return {}


def make_handler(app, only: bool = False, *, max_body=MAX_BODY, timeout: float | None = 60,
                 client=client_address):
    """``only``: this listener serves the routes a module marks ``side`` and nothing else (what a document editor
    reaches on a docker bridge, say).
    ``max_body``: the largest request, refused before it is read: a number of bytes, or what one request may send,
    ``max_body(method, path, headers)``, from its line and headers alone. ``timeout``: seconds a connection may sit
    idle (a slow client holds no thread for ever). ``client``: where a request came from, from its peer and
    headers."""
    class Handler(BaseHTTPRequestHandler):
        server_version = "Nova"

        def setup(self):
            self.timeout = timeout
            super().setup()

        # A browser that stopped waiting (it gave up on a slow move, the person closed the tab) has nobody to read the
        # answer: writing it fails with a broken pipe or a reset. That is the client's doing, not a fault of Nova's, so
        # it is not a traceback in the log; the connection is simply dropped.
        def handle(self):
            try:
                super().handle()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                self.close_connection = True

        def finish(self):
            try:
                super().finish()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass  # the last bytes of the answer were never read either

        def _chunked(self, limit: int) -> bytes | None:
            out = b""
            while True:
                line = self.rfile.readline(64)
                try:
                    size = int(line.split(b";", 1)[0].strip(), 16)
                except ValueError:
                    return None
                if size == 0:
                    while self.rfile.readline(1024) not in (b"\r\n", b"\n", b""):
                        pass
                    return out
                if len(out) + size > limit:
                    return None
                out += self.rfile.read(size)
                self.rfile.readline(4)

        def _do(self):
            if only and not hooks.on_side(getattr(getattr(app, "hub", None), "pack", None), self.path.split("?", 1)[0]):
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            pack = getattr(getattr(app, "hub", None), "pack", None)  # the portal's app has no hub of its own
            passed = hooks.pass_route(pack, self.path.split("?", 1)[0])
            if passed and (not only or passed.get("side")):  # a module's own connection handling, a websocket's say (nova/hooks.py)
                self.app = app
                return passed["handle"](self)
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            limit = max_body(self.command, self.path, {k.lower(): v for k, v in self.headers.items()}) \
                if callable(max_body) else max_body
            chunked = "chunked" in (self.headers.get("Transfer-Encoding") or "").lower()
            body = self._chunked(limit) if chunked else None
            if chunked and body is None:
                n = limit + 1
            if n < 0 or n > limit:  # refused before it is read: a request is never larger than a file and a form
                code, page, page_type = (413, None, "text/html; charset=utf-8") if n > 0 else (400, None, "")
                if code == 413 and hasattr(app, "too_large") and not only:  # a page in words, with the way back
                    try:
                        _, page_headers, page = app.too_large(self.command, self.path, {k.lower(): v for k, v in
                                                                                         self.headers.items()},
                                                              None if chunked else n, limit)
                        page_type = page_headers.get("Content-Type") or page_type
                    except Exception:
                        page = None
                    if page and not chunked and n <= DRAIN_MAX:  # what was sent is read and dropped, or the browser sees a reset
                        left = n
                        while left > 0:
                            got = self.rfile.read(min(left, 1 << 20))
                            if not got:
                                break
                            left -= len(got)
                self.send_response(code)
                self.send_header("Content-Length", str(len(page or b"")))
                if page:
                    self.send_header("Content-Type", page_type)
                self.send_header("Connection", "close")
                self.end_headers()
                if page and self.command != "HEAD":
                    self.wfile.write(page)
                self.close_connection = True
                return
            if not chunked:
                body = self.rfile.read(n) if n else b""
            headers = {k.lower(): v for k, v in self.headers.items()}
            headers[CLIENT_HEADER] = client(self.client_address[0], headers)  # set here, never by the client
            headers[PROXIED_HEADER] = "1" if _near(self.client_address[0]) else ""  # likewise: who may be believed
            headers[prefixmod.PEER_HEADER] = self.client_address[0]  # likewise: whose connection this is
            status, h, payload = app.handle(self.command, self.path, headers, body, **({"side": True} if only else {}))
            self.send_response(status)
            for k, v in h.items():
                for one in (v if isinstance(v, list) else [v]):  # Set-Cookie may be several: one header each
                    self.send_header(k, one)
            self.send_header("Content-Length", str(len(payload)))
            sent = {k.lower() for k in h}
            if "x-content-type-options" not in sent:
                self.send_header("X-Content-Type-Options", "nosniff")
            if "cache-control" not in sent:  # unless the route says how it may be kept (the logo: no-cache, with an ETag)
                self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

        do_GET = do_POST = do_PATCH = do_DELETE = _do

        def log_message(self, fmt, *args):  # no request lines with tokens or record ids in logs
            pass

    return Handler


def serve(hub, host: str = "127.0.0.1", port: int = 8200, *, dev: bool = False, oidc=None,
          route_hosts: tuple[str, ...] = ()) -> None:
    """``route_hosts``: more addresses to listen on, on the same port, for the routes
    a module marks ``side`` only (a docker bridge address, say): nothing else, dev sign-in included, is served there."""
    if port in FORBIDDEN_PORTS:
        raise SystemExit(f"port {port} is reserved on this machine; pick another (default 8200)")
    app = App(hub, dev=dev, oidc=oidc)
    httpd = ThreadingHTTPServer((host, port), make_handler(app, max_body=app.body_limit))
    for extra in route_hosts:
        side = ThreadingHTTPServer((extra, port), make_handler(app, only=True))
        threading.Thread(target=side.serve_forever, daemon=True).start()
        print(f"Routes marked side on http://{extra}:{port}/")
    from ..live import live_of
    live_of(hub).start_sweeper()  # saves idle live sessions and lets go of editors who closed their tab
    print(f"Nova on http://{host}:{port}/" + (" (dev sign-in on)" if dev else ""))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


# ------------------------------------------------------------------------------------------ time, in words
_UNITS = {"m": "minute", "h": "hour", "d": "day", "w": "week"}
_DAY_NAMES = {"mon": "Monday", "tue": "Tuesday", "wed": "Wednesday", "thu": "Thursday", "fri": "Friday",
              "sat": "Saturday", "sun": "Sunday"}


def duration_text(d: str | None) -> str:
    """``3d`` as "3 days"."""
    m = wfmod.DURATION.fullmatch(str(d or "").strip())
    if not m:
        return str(d or "")
    n, unit = int(m.group(1)), _UNITS[m.group(2)]
    return f"{n} {unit}{'' if n == 1 else 's'}"


def schedule_text(sch: str) -> str:
    """A trigger.schedule as a person says it: "every Monday, Wednesday and Friday at 08:00"."""
    parts = str(sch).split()
    if parts == ["hourly"]:
        return "every hour"
    if parts[0] == "every" and len(parts) == 2:
        return f"every {duration_text(parts[1])}"
    at = parts[-1]
    if parts[0] == "daily":
        return f"every day at {at}"
    if parts[0] == "weekdays":
        return f"Monday to Friday at {at}"
    if parts[0] == "weekly" and len(parts) == 3:
        days = [_DAY_NAMES.get(d, d) for d in parts[1].split(",")]
        listed = days[0] if len(days) == 1 else ", ".join(days[:-1]) + " and " + days[-1]
        return f"every {listed} at {at}"
    if parts[0] == "monthly" and len(parts) == 3:
        day = "the last day" if parts[1] == "last" else f"day {parts[1]}"
        return f"on {day} of each month at {at}"
    return str(sch)


def cond_words(wf, src: str | None, types=None, step=None) -> str:
    """A step's condition as people read it ("when urgency is urgent"), never as code: inputs, step fields and the
    record's fields by their labels, the record's state by the record ("the document is not Draft"), a step's outcome as
    the decision on it, and each value as its field says it (a state's name, a choice's label, an edge's label).
    ``types(id)``: a record type, for the run's record (``wf.record``) and, when ``step`` goes over a list of the
    record's references (``for_each = "{{record.documents}}"``), for each one's (``each_record``)."""
    if not src:
        return ""

    def lower(lab):  # mid-sentence: "lead auditor", but "PDF copy" and "Head Office address" as written
        two = (lab or "").split()
        return lab if not lab or lab[:2].isupper() or len(two) > 1 and two[1][:1].isupper() else lab[:1].lower() + lab[1:]

    names, said = {}, {}  # path -> its words; path -> (the field whose choices say its values, the record type)
    for i in wf.inputs:
        names[f"input.{i['name']}"] = lower(i.get("label"))
        said[f"input.{i['name']}"] = (i, None)
    for st in wf.steps:
        for f in st.fields:
            names[f"{st.id}.{f['name']}"] = lower(f.get("label"))
            said[f"{st.id}.{f['name']}"] = (f, None)
        names[f"{st.id}.outcome"] = f"the decision on {st.title}"
        said[f"{st.id}.outcome"] = ({"labels": getattr(st, "outcome_labels", None) or {}}, None)
    shape = getattr(wf, "shape", None) or {}  # written as states and edges: the way out an automated state chose
    edges = {x["id"]: x.get("label") for x in shape.get("edges") or [] if x.get("id")}
    for x in shape.get("states") or []:
        names[f"{x['id']}--route.edge"] = f"the way out of {x.get('label') or x['id']}"
        said[f"{x['id']}--route.edge"] = ({"labels": edges}, None)

    def of_type(rt, prefix, whose):
        for f in rt.fields:
            for path in {f["name"], f.get("path") or f["name"]}:
                if (rt.lifecycle or {}).get("field") == f["name"]:
                    names[f"{prefix}.{path}"] = f"{whose} {lower(rt.label)}"  # its state: the record itself
                else:
                    names[f"{prefix}.{path}"] = (f"{whose} {lower(rt.label)}'s {lower(f['label'])}" if whose == "each"
                                                 else lower(f.get("label")))
                said[f"{prefix}.{path}"] = (f, rt)

    rt = types(wf.record) if types and wf.record else None
    if rt is not None:
        of_type(rt, "record", "the")
        try:   # whom it reaches through the people it names: "the reporter's manager"
            names.update({p: w for p in expr.paths(src) if p.startswith("record.") and (w := person_paths.words(rt, p[7:], types))})
        except expr.ExprError:
            pass
        if rt.lifecycle:  # the state the record was in when the work began
            names["run.start_state"] = "the stage it began in"
            said["run.start_state"] = (rt.field(rt.lifecycle.get("field")) or {"name": None}, rt)
        over = re.fullmatch(r"\{\{\s*record\.([\w.]+)\s*\}\}", (getattr(step, "for_each", None) or "").strip())
        over = over and over.group(1).removesuffix(".*")  # a list of references: its items' field (reports.*)
        f = next((x for x in rt.fields if over and x.get("target")
                  and over in (x["name"], x.get("path"), (x.get("path") or "").removesuffix(".*"))), None)
        each = types(f["target"][0]) if f and len(f["target"]) == 1 else None
        if each is not None:
            of_type(each, "each_record", "each")

    def value(path, v):
        f, of = said.get(path, (None, None))
        if f is None:
            return None
        if of is not None and f["name"] and (of.lifecycle or {}).get("field") == f["name"]:
            return of.state_label(v)
        return (f.get("labels") or {}).get(v)

    def given(path):  # a field that holds a value (a reference, a text), not a yes or no
        f, of = said.get(path, (None, None))
        return of is not None and f.get("type") not in (None, "boolean")

    return "when " + expr.words(src, lambda p: names.get(p), value, given)


def step_wires(steps) -> dict[str, list[str]]:
    """``{step: [the steps a wire comes into it from]}``: its ``after``, without those already said by the way through
    another of them (``a`` comes before ``b``, ``x`` comes after both: only ``b`` -> ``x`` is drawn). What comes before
    what stays the same (the transitive reduction). An ``after`` that names no step is no wire."""
    ids = {s.id for s in steps}
    after = {s.id: [a for a in dict.fromkeys(s.after) if a in ids] for s in steps}

    @functools.cache
    def before(sid: str) -> frozenset:  # every step that comes before this one (a checked workflow has no rings)
        return frozenset(after[sid]).union(*map(before, after[sid]))

    return {sid: [a for a in names if not any(a in before(b) for b in names)] for sid, names in after.items()}


def step_timing(s) -> str:
    """A step's time settings in a few words, for the diagram: how long a wait waits, when it gives up, when work
    is due."""
    out = []
    if getattr(s, "wait_for", None):
        out.append(f"waits {duration_text(s.wait_for)}")
    if getattr(s, "at", None):
        out.append("waits until a set time")
    if getattr(s, "timeout", None):
        out.append(f"gives up after {duration_text(s.timeout)}")
    if getattr(s, "due", None):
        out.append(f"due {wfmod.due_words(s.due)}")
    return "; ".join(out)
