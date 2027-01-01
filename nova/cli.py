"""nova: set up an organization, serve it, run its agents, check its track.

    nova init --name "Name" --timezone America/Halifax --owner "Name"   one with nothing in it yet, and its first owner
    nova init --overlay <name or path>          an overlay by example name or path
    nova init --overlay <name or path> --owner "Name"   the same, with the first owner named (installs without Tapas)
    nova overlay status|review|upgrade           the installed overlay, under change control
    nova serve --dev                             web + API on http://127.0.0.1:8200/
    nova portal serve --dev --token-file portal.token   the booking portal on http://127.0.0.1:8210/,
                                                        a client of the hub on 8200 (docs/portal.md)
    nova serve --dev --agents                    serve, and let the agents work as soon as work appears
    nova agents run                              every active agent works its inbox (in-process)
    nova agents run --agent <agent-id> --url http://127.0.0.1:8200 --token-file agent.token
    nova token <agent-id> --as sophie          issue an API token (an agent's comes from its sponsor)
    nova verify                                  check the hash chain and signatures of the track
    nova analytics --as daniel --days 30        where time goes in each workflow (a policy owner)
    nova backup /backups/2026-11-21              a consistent copy of the database, its files and the anchors (not the secret)
    nova restore /backups/2026-11-21 --force     put a backup back; then `track restored` records what was lost
    nova seed save /seeds/org                   the whole state as a seed: no secret, no anchors, a manifest of versions
    nova seed save --hdf5 /seeds/org.h5         the same seed as one HDF5 file
    nova seed load /seeds/org --database org   a seed into a new, empty database; the track is sealed under this hub's secret
    nova init --overlay <name or path> --seed /seeds/org   init from a seed
    nova seed check /seeds/org.h5               show a seed is whole, without a database
    nova seed convert /seeds/org /seeds/org.h5   a directory seed into an HDF5 file, or back
    nova module build modules/notes --out dist --key publisher.pem --publisher acme   a module as one signed file (no database)
    nova module check dist/notes-6.nova-module   what a module file is, who signed it and whether this Nova takes it
    nova export --as daniel --type Client --format csv --out clients.csv  every record of a type (a policy owner)
    nova export --as daniel --all --out /exports/2026-11-21  the whole hub: one .ndjson per type and a manifest
    nova owners recover --grant sophie           the server holder grants policy_owner when too few are left
    nova owners approve-switch-off --member daniel the server holder approves a switch-off nobody else can
    nova owners key --give daniel                the server holder gives one person the organization's key (Settings, Organization)
    nova workflow export-bpmn referral > referral.bpmn   a workflow as BPMN 2.0, for BPMN tools
    nova workflow import-bpmn referral.bpmn --propose --as daniel  a BPMN file as a proposed workflow change
    nova openfga init --url http://localhost:8081
    nova keycloak realm > realm.json

Configuration is by environment, so secrets never sit in files the hub writes:

    NOVA_STATE       state directory (default ./state): the secret and the anchors; the data is in MongoDB
    NOVA_DATABASE    MongoDB URI, a replica set (default mongodb://127.0.0.1:27017/?replicaSet=rs0&directConnection=true)
    NOVA_DATABASE_NAME   the database (default: the one the URI names, else nova)
    NOVA_SECRET      HMAC key for signatures (default: generated into state/.secret; required as a Tapas app)
    NOVA_ANCHORS     the track's anchors: a file (default: state/track.anchors), or a mongodb:// address of an anchors
                     database written by a user that may only insert and find (required as a Tapas app)
    OPENFGA_URL, OPENFGA_TOKEN                      use OpenFGA (after ``openfga init``)
    KEYCLOAK_URL, KEYCLOAK_REALM, KEYCLOAK_CLIENT_SECRET    accept Keycloak tokens (client ``nova``)
    (the variables a module reads are listed under `nova --help`: ``ENV`` in its pack.py)
    NOVA_OVERLAYS    where custom overlays live: a path list (default: overlays/ next to the source, the examples)
    NOVA_MODULE_PUBLISHERS   a file of publishers whose signed modules this Nova also takes (docs/customizing.md, section 5)
    OLLAMA_URL, LITELLM_URL, LITELLM_API_KEY, ANTHROPIC_API_KEY, NOVA_ALLOW_EXTERNAL_MODELS   model backends
    NOVA_DEFAULT_MODEL   the model a new agent is given when it names none (default ollama/qwen3.5:4b)
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shlex
import stat
import sys
import tempfile
from pathlib import Path

from .anchors import SetupError
from .credentials import CODE
from .setup_flow import AGENTS, MODULES, PEOPLE, another, second
from .store import Shut
from .hub import Hub, HubError, LockOutNeeded
from .store import LOAD_MARK
from . import definitions
from . import pack as packmod
from . import remarks
from . import web_access
from . import decimals
from . import overlay_store


def state_dir(args) -> Path:
    return Path(getattr(args, "state", None) or os.environ.get("NOVA_STATE") or "state")


@contextlib.contextmanager
def database(read_only: bool = False):
    """The hub's database (``NOVA_DATABASE``, ``NOVA_DATABASE_NAME``), closed afterwards. ``read_only``: opened with no
    index made and nothing written (``nova backup``)."""
    from .db import open_database
    store = open_database(read_only=read_only)
    try:
        yield store
    finally:
        store.close()


def _has_hub(store) -> bool:
    """Whether a hub was set up in this database: it has settings or a track."""
    return store.settings.exists() or store.events.exists()


def _is_empty(store) -> bool:
    return not store.file_ids() and not any(store[c].exists() for c in store.collections())


def say_access_warnings(hub: Hub) -> None:
    """What the organization's access lists get wrong, and a workflow whose stages are not its record's states, said on stderr
    (only meaningful once the organization is installed: on an empty database no workflow is in force yet)."""
    for why in hub.access_warnings():
        print(f"warning: access: {why}", file=sys.stderr)
    for why in hub.stage_warnings():
        print(f"warning: workflow: {why}", file=sys.stderr)


def build_hub(args, pack: str | None = None, access_warnings: bool = True) -> Hub:
    """The hub on the database. ``access_warnings=False``: the caller says them itself, once it has installed
    (``nova init``: before the install nothing is in force and every list would be warned of). ``args.reads_only``: a
    command that only reads, so no copy of the overlay or of a module is kept for a database that has none yet.
    ``args.overlay_source``: the folder about to be reviewed."""
    sd = state_dir(args)
    authorizer = records = None
    if os.environ.get("OPENFGA_URL"):
        from .authz import OpenFGAAuthorizer
        with database() as store:
            cfg = store.get_setting("openfga")
        if not cfg:
            raise SystemExit("OPENFGA_URL is set but this database has no OpenFGA store; run `nova openfga init`")
        authorizer = OpenFGAAuthorizer(os.environ["OPENFGA_URL"], cfg["store_id"], cfg["model_id"],
                                       os.environ.get("OPENFGA_TOKEN"))
    hub = Hub(sd, pack=pack, authorizer=authorizer, records=records,
              keep_overlay=not getattr(args, "reads_only", False), overlay_source=_source_asked(args))
    if hub.overlay_not_kept:
        print(f"warning: no copy of the overlay is kept in the database, so its folder must stay where it is: "
              f"{hub.overlay_not_kept}", file=sys.stderr)
    for mid, why in hub.modules_not_kept.items():
        print(f"warning: no copy of the {mid} module is kept in the database, so only the files that came with Nova run: "
              f"{why}", file=sys.stderr)
    for what, why in ([("the organization pack", hub.pack_problem)] if hub.pack_problem else []) + \
            [(f"the {m} module", w) for m, w in hub.module_problems.items()]:
        # its code is not run, so its actions, guards and data providers are not loaded: said where it is seen first
        print(f"warning: {what} is not running: {why}", file=sys.stderr)
    for why in hub.pack_warnings:
        print(f"warning: the organization pack: {why}", file=sys.stderr)
    if hub.upgrade_note:
        print(f"note: {hub.upgrade_note}", file=sys.stderr)
    if missing := hub.names_not_given():
        print(f"warning: {hub.NAMES_NOT_GIVEN}: {'; '.join(missing)}", file=sys.stderr)
    if types := hub.permissions_not_said():
        print(f"warning: {hub.PERMISSIONS_NOT_SAID}: {', '.join(types)}", file=sys.stderr)
    if access_warnings:
        say_access_warnings(hub)
    return hub


def _say_unread(lines) -> None:
    """What the code lets send an agent's words unread, and whose text it takes as strangers': said at install and
    upgrade, for whoever signs."""
    for line in lines or []:
        print(f"  {line}")


def _resolve_overlay(what: str) -> str:
    """An overlay by path (any directory holding one) or by example name (a directory of the repo's overlays/)."""
    p = Path(what)
    if p.is_dir():
        return str(p.resolve())
    for top in packmod.OVERLAYS_DIRS:
        if (top / what).is_dir():
            return str((top / what).resolve())
    raise SystemExit(f"no overlay at {what}, and none named {what} in {', '.join(map(str, packmod.OVERLAYS_DIRS))}")


def _own_overlay(args, top: Path) -> Path:
    """The overlay of an organization that starts with none: a folder made in ``top`` that says its name and its time zone and stands on
    the base organization. It is kept, changed and exported as any other overlay is."""
    from .tapas_people import _slug
    name, timezone = " ".join((args.name or "").split()), (args.timezone or "").strip()
    if not name or not timezone:
        print('say what to set up: --name "<the organization\'s name>" --timezone <a name like America/Halifax>, for one that starts '
              "with nothing in it yet (or --overlay <path or example name>, or --seed)", file=sys.stderr)
        raise SystemExit(2)
    folder = top / (_slug(name) or "organization")
    folder.mkdir()
    (folder / "pack.json").write_text(remarks.dumps({
        "version": "1", "base": "base", "organization": {"id": folder.name, "name": name, "timezone": timezone}}))
    return folder


def cmd_init(args):
    if args.overlay or args.seed:
        if args.name or args.timezone:
            raise SystemExit("--name and --timezone are for an organization that starts without an overlay: an overlay or a seed says its own")
        return _init(args)
    with tempfile.TemporaryDirectory() as top:
        return _init(args, own=Path(top))


def _init(args, own: Path | None = None):
    sd = state_dir(args)
    overlay = args.overlay
    if getattr(args, "if_new", False) and not args.force:
        # before anything is read: a hub that is there runs the copy it keeps, so no overlay folder has to be there
        with database() as store:
            if _has_hub(store) and not store.load_mark():
                print(f"the database {store.name} already holds an organization: nothing to set up")
                return
    seed_dir, manifest, path, pin = getattr(args, "seed", None), None, None, None
    if own is not None:
        overlay = str(_own_overlay(args, own))
    if getattr(args, "sha256", None) and not seed_dir:
        raise SystemExit("--sha256 pins a seed: it goes with --seed")
    if overlay:
        path = _resolve_overlay(overlay)
        try:
            if not seed_dir:  # (a seed's modules may be ones that do not come with this Nova: it is read on those, below)
                packmod.load(path, run_code=False)  # refused (not an overlay on the base, unreadable) before anything is dropped
            overlay_store.read_folder(path)     # and one whose files cannot be kept in the database
        except (FileNotFoundError, ValueError) as exc:
            raise SystemExit(str(exc)) from None
    if seed_dir:
        from . import seed as seedmod
        if getattr(args, "owner", None):
            raise SystemExit("a seed holds its own people: pass --seed or --owner, not both (`nova seed load --owner` links one)")
        pin = seedmod.pin_asked(args)
        if pin is not None:
            seedmod.verify_pin(Path(seed_dir), pin)
        manifest = seedmod.read(Path(seed_dir), path, pinned=pin is not None)  # refused before anything is dropped
    with database() as store:
        if store.load_mark() and not args.force:  # half a seed is neither there already nor to be replaced unasked
            raise SystemExit(store.unfinished_load())
        if _has_hub(store) and getattr(args, "if_new", False) and not args.force:
            print(f"the database {store.name} already holds an organization: nothing to set up")
            return
        if _has_hub(store) and not args.force:
            raise SystemExit(f"the database {store.name} already holds an organization; pass --force to replace it")
        kept = None
        if args.force:
            kept = _set_aside_anchors(store, sd)  # the dropped track's: the new hub's start afresh
            store.drop_database()
        name = store.name
    if manifest:
        if kept:
            print(f"The anchors of the track it replaced are kept in {kept}.")
        seedmod.load(args, Path(seed_dir), manifest, path, pinned=pin is not None)
        return
    hub = build_hub(args, pack=path, access_warnings=False)
    hub.install(path)
    if own is not None:   # the folder goes: the copy in the database is the only one
        hub.db.set_setting("pack", overlay_store.KEPT + Path(path).name)
    hub.db.set_setting("overlay", hub.db.get_setting("pack"))  # alongside `pack`: later commands know the overlay
    if getattr(args, "owner", None):  # an install without Tapas: the first owner is named here, by the installer
        try:
            if hub.make_first_owner(args.owner, how="nova init --owner") is None:
                raise SystemExit("--owner was not used: the overlay already names a policy owner, so name none here")
        except HubError as exc:
            raise SystemExit(str(exc)) from None
    say_access_warnings(hub)  # now that its workflows are in force
    p = hub.organization
    print(f"{p.get('name')} is set up in the database {name} (state in {sd}/) "
          f"{f'with the {overlay} overlay' if own is None else 'with nothing in it yet'}: "
          f"{len(hub.members())} members, "
          f"{len(hub.workflows())} workflows.")
    anchors = hub.track.anchors
    if kept:
        print(f"The anchors of the track it replaced are kept in {kept}; the new track's start afresh in {anchors}.")
    elif anchors and hub.track.has_anchors():
        print(f"warning: {anchors} holds the anchors of a track this database does not have (another database's, or "
              f"one lost or replaced before), so the track here will not verify against them. If that track is gone "
              f"for good, move them aside.")
    if web_access.unread_list(hub.pack):
        print("This organization's code names text strangers wrote, and what may send an agent's words unread:")
        _say_unread(web_access.unread_list(hub.pack))


def cmd_serve(args):
    from .web.server import serve
    hub = _once_open(lambda: build_hub(args))
    if not hub.pack:
        raise SystemExit("no organization here yet; run `nova init` first")
    oidc = None
    if os.environ.get("KEYCLOAK_URL"):
        from .integrations.keycloak import HUB_CLIENT, KeycloakAuth
        oidc = KeycloakAuth(os.environ["KEYCLOAK_URL"], os.environ.get("KEYCLOAK_REALM", "organization"), HUB_CLIENT,
                            os.environ.get("KEYCLOAK_CLIENT_SECRET", ""))
    from .integrations import gateway, tapas
    from .integrations import oidc as oidc_mcp
    try:  # as a Tapas app it needs its public address
        gateway.check_start()  # who signs people in: all of its settings
        tapas.check_start(hub)
        oidc_mcp.config()  # sign-in for MCP: all of its settings, or none
    except (tapas.StartupError, oidc_mcp.StartupError) as exc:
        raise SystemExit(str(exc)) from None
    if args.dev and (who := gateway.signs_people_in()):
        raise SystemExit(f"--dev signs anyone in without a password; in {'Tapas' if tapas.enabled() else 'gateway'} mode "
                         f"{who} signs people in")
    if args.dev and args.host not in ("127.0.0.1", "localhost"):
        raise SystemExit("dev sign-in (no password) only listens on 127.0.0.1")
    if not args.dev and not os.environ.get("NOVA_SECRET"):
        print("warning: NOVA_SECRET is not set, so the key that seals the track and signatures is the file "
              ".secret in the state directory. Set NOVA_SECRET from a secret store.")
    try:  # an image with a newer overlay would else look as if it had taken effect
        if words := _folder_not_used(hub.overlay_state()):
            print(f"warning: overlay: {words}")
        for mid, words in hub.modules_waiting().items():  # the same for a newer module, and one added as a file
            print(f"the {mid} module: {words}")
    except Exception:  # noqa: BLE001 - only lines to the log: they never stop the start
        pass
    # a hub set up before a rule, or grants widened by a reviewed upgrade, can hold a credential whose issuer or
    # sponsor does not reach as far as its holder: end it now, and say which agents need a new sponsor
    reach = hub.reach_sweep(None, "Nova started")
    if reach["credentials_ended"]:
        print(f"credentials ended because whoever issued them does not reach as far: "
              f"{', '.join(reach['credentials_ended'])}")
    for row in reach["sponsors_out_of_reach"]:
        print(f"warning: {hub.member(row['id'])['name']}'s sponsor does not reach what it does "
              f"({', '.join(row['beyond'])}): a member admin names a sponsor who does (nova member sponsor)")
    hub.track.anchor()
    if args.job_workers > 0:  # blocks run outside the requests that make them ready (0: where they become ready)
        start_job_loop(hub, args.job_workers, delay=args.job_delay if args.dev else 0.0)
    start_clock(hub, args.tick_interval)
    if args.agents:
        start_agent_loop(hub, args.agent_interval)
        from . import selfcheck  # the read-only checks again every hour, the same lines to the log
        selfcheck.start_hourly(args.port, args.selfcheck_interval)
    route_hosts = tuple(args.route_host or ())
    if any(h in ("0.0.0.0", "::", "") for h in route_hosts):
        raise SystemExit("--route-host names one address (the docker bridge, say), never every address")
    serve(hub, args.host, args.port, dev=args.dev, oidc=oidc, route_hosts=route_hosts)


def cmd_portal_serve(args):
    """The portal for the people the organization serves: its own process, apart from the staff hub. It opens no
    database and holds no hub secret: it asks the hub (``--hub``, its private address) with a portal-scoped token of
    the organization's ``[portal] member`` (``nova token <member> --as <sponsor> --portal``)."""
    from .web.portal_app import serve as serve_portal
    token = os.environ.get("NOVA_PORTAL_TOKEN") or (
        Path(args.token_file).read_text().strip() if args.token_file else "")
    if not token:
        raise SystemExit("give the portal's token in NOVA_PORTAL_TOKEN or --token-file (a token of the "
                         "[portal] member with --portal; see docs/portal.md)")
    serve_portal(args.hub, token, args.host, args.port, dev=args.dev, public_origin=args.public_origin)


def portal_sweep(hub) -> dict:
    """The portal's spent codes (their messages withdrawn), ended sessions, old counts and answers, cleared."""
    from .portal import Portal, config
    if not (hub.pack and config(hub.pack)):
        return {}
    try:
        return Portal(hub).sweep()
    except ValueError:  # a [portal] the hub refuses: nothing of it to sweep but what is there
        return {}


def start_clock(hub, interval: float = 60.0):
    """While serving, run what time makes due (scheduled work, overdue items) and anchor the track, every
    ``interval`` seconds. ``nova tick`` from cron does the same for a hub that is not served."""
    import threading
    import time

    def loop():
        while True:
            time.sleep(interval)
            try:
                hub.sync_modules()  # what the command line changed meanwhile: modules, definitions in force
                hub.engine.tick()
                hub.outbox_tick()
                portal_sweep(hub)
                hub.track.anchor()
            except Exception as exc:  # noqa: BLE001 - the clock keeps going; the problem is reported
                print(f"tick failed: {exc}")

    if interval > 0:
        threading.Thread(target=loop, name="nova-clock", daemon=True).start()


def start_agent_loop(hub, interval: float = 30.0):
    """Run every active agent in this process, as soon as new work appears (an injected prompt, a new step) and every
    ``interval`` seconds. The agents act as themselves, through the same calls the API makes."""
    import threading
    import time

    from .agents.runner import run_all_local

    def loop():
        while True:
            hub.agents_wanted.wait(interval)
            hub.agents_wanted.clear()
            time.sleep(0.2)  # let the request that made the work finish its transaction
            try:
                n = run_all_local(hub, rounds=10, log=lambda m: print(f"[agents] {m}", flush=True), interval=interval)
                if n:
                    print(f"[agents] handled {n} item(s)", flush=True)
            except Exception as exc:  # noqa: BLE001 - keep the loop alive; the hub has already refused what it should
                print(f"[agents] stopped a round: {exc}", flush=True)

    t = threading.Thread(target=loop, name="agents", daemon=True)
    t.start()
    return t


def start_job_loop(hub, workers: int = 3, interval: float = 5.0, delay: float = 0.0):
    """Run block automations in this process, outside the requests that make them ready (``Engine.jobs``): from now
    on the hub queues them (``Hub.jobs_async``), and ``workers`` threads take them as they are queued and every
    ``interval`` seconds. The first worker takes only python blocks (the sandbox: quick), so a screen that decides
    whether someone is paged never waits behind a slow engine. ``delay``: seconds each job waits before it runs,
    to watch one go by in ``--dev``."""
    import threading
    import time

    hub.jobs_async = True
    hub.engine.job_delay = delay
    try:
        hub.engine.rewait_work()
        cut = hub.engine.recover_jobs(startup=True)
        if cut:
            print(f"[jobs] {cut} job(s) were cut short when Nova last stopped", flush=True)
    except Exception as exc:  # noqa: BLE001 - the hub still serves; the tick tries again
        print(f"[jobs] could not look for jobs cut short: {exc}", flush=True)

    def loop(lane):
        while True:
            hub.jobs_wanted.wait(interval)
            hub.jobs_wanted.clear()
            try:
                hub.sync_modules()
                hub.engine.run_jobs(lane)
            except Shut:   # Nova is being upgraded: what is queued waits
                time.sleep(interval)
                continue
            except Exception as exc:  # noqa: BLE001 - keep the worker alive; a job cut short is found by the tick
                print(f"[jobs] a worker stopped a round: {exc}", flush=True)
            if hub.engine.jobs(lane):
                hub.jobs_wanted.set()  # more came in meanwhile (another worker cleared the flag)

    threads = [threading.Thread(target=loop, args=("local" if n == 0 and workers > 1 else None,),
                                name=f"jobs-{n}", daemon=True) for n in range(max(1, workers))]
    for t in threads:
        t.start()
    return threads


def cmd_agents_run(args):
    from . import hooks
    from .agent_workers import APART
    from .agents.runner import AgentRunner, HttpClient, LocalClient, Refused, run_all_local
    from .models import ModelGateway

    def log(msg):
        print(msg, flush=True)

    if args.url:
        if not args.agent:
            raise SystemExit("--url needs --agent (each agent runs with its own token)")
        token = os.environ.get("NOVA_TOKEN") or (Path(args.token_file).read_text().strip() if args.token_file else "")
        if not token:
            raise SystemExit("give the agent's token in NOVA_TOKEN or --token-file")
        hub = build_hub(args) if _local_hub() else None
        gateway = ModelGateway(hub)
        runner = AgentRunner(HttpClient(args.url, token, interval=args.interval), gateway, log)
        if args.once:
            log(f"handled {runner.work_once()} item(s)")
        else:
            runner.run_forever(args.interval)
        return
    hub = build_hub(args)
    hooks.open_editor(hub)  # as the web server does: without it an answer to a comment inside a file goes to the record's page
    if args.agent:
        runner = AgentRunner(LocalClient(hub, args.agent, where=APART, interval=args.interval), hub.models, log)
        try:
            if args.once:
                log(f"handled {runner.work_once()} item(s)")
            else:
                runner.run_forever(args.interval)
        except Refused as exc:
            raise SystemExit(f"stopped: {exc}") from None
        return
    if args.once:
        n = run_all_local(hub, rounds=10, log=log, where=APART, interval=args.interval)
        log(f"agents handled {n} item(s); what is left is for people")
        return
    import time
    while True:
        try:
            run_all_local(hub, rounds=10, log=log, where=APART, interval=args.interval)
        except Shut as exc:
            log(f"waiting: {exc}")
        time.sleep(args.interval)


def cmd_token(args):
    hub = build_hub(args)
    actor = hub.member(args.as_member)
    if args.mcp:
        from . import mcp
        if not args.client:
            raise SystemExit("an MCP token names its client (--client), one the policy owners named for the servers")
        print(mcp.issue_token(hub, actor, args.member, servers_=[x for x in args.mcp.split(",") if x],
                              client=args.client, runs_in=args.runs_in, label=args.label or ""))
        return
    print(hub.issue_token(actor, args.member, args.label or "cli", scope="portal" if args.portal else "api"))


OR_ALONE = "the organization's owner may approve it alone instead, with --alone \"<reason>\""


def _alone(hub, args) -> str:
    """``--alone "<reason>"``: the organization's owner (``--as``) approves alone; the track says it was the command line."""
    reason = getattr(args, "alone", None) or ""
    if reason:
        hub.alone_via = "command line"
    return reason


def _lock_out_option(p) -> None:
    p.add_argument("--lock-out", action="store_true", help="lock everyone out of Nova while it runs: for a change to more records than "
                                                           "are changed while people work, which is refused without this and says so")


def _once_open(build, every: float = 2.0):
    """``build()``, which opens the database: once an upgrade under way there, with everyone locked out, has ended."""
    import time
    told = False
    while True:
        try:
            return build()
        except Shut as exc:
            if not told:
                print(f"waiting: {exc}", flush=True)
            told = True
            time.sleep(every)


def _read_first(hub, before, after, args, command: str) -> list[str]:
    """The text of each Frame a change brings, printed whole for whoever approves it. Approving takes a second run, with
    ``--frames-read``: what is approved is what was read."""
    changes = [c for c in hub.frame_changes(before or [], after or []) if c["new"]]
    if not changes or args.frames_read:
        return [c["new"]["sha256"] for c in changes]
    for c in changes:
        print(hub.frame_change_words(c, "The agent" if args.cmd == "member" else "Every agent"))
        if c.get("unseen"):
            print(f"Nova took {c['unseen']:,} characters out of it that nobody reading it would have seen.")
        print(c.get("broken") or f"\n{c['text']}")
        if c.get("diff"):
            print(f"What changed:\n{c['diff']}\n")
    raise SystemExit(f"Nothing is approved yet. Once you have read the text above: {command} --frames-read")


def cmd_frames(args):
    """The Frames agents are given: what is in force, what the registry has, and changes to what every agent is given."""
    hub = build_hub(args)
    actor = hub.member(args.as_member)
    if args.sub == "list":
        for r in hub.frames_for_all():
            print(f"every agent: {r['name']}@{r['version']}")
        for m in hub.members("agent"):
            for r in (m["profile"] or {}).get("frames") or []:
                print(f"{m['id']}: {r['name']}@{r['version']}")
        for w in hub.policy_waiting("frames"):
            print(f"waiting, version {w['version']}, proposed by {w['author']}: " + " ".join(hub.policy_words(w)["lines"]))
    elif args.sub == "look":
        seen = hub.look_at_frames(actor)
        if seen["error"]:
            raise SystemExit(seen["error"])
        for name, new in sorted((seen.get("newer") or {}).items()):
            print(f"agents are given another version of {name} than the registry's {new['version']}"
                  + (f": {new['error']}" if new.get("error") else "; propose it to change that"))
        for f in seen["frames"]:
            print(f"{f['name']}@{f['version']}: {f['description']}")
    elif args.sub == "propose":
        row = hub.propose_frames(actor, args.frame, args.note or "")
        print(f"proposed version {row['version']}: {another(hub.ask_rule(AGENTS)[0])} approves it with nova frames approve {row['version']} "
              f"--as <policy owner>; {OR_ALONE}")
    elif args.sub == "approve":
        row = hub.db.policy_changes.get(f"frames|everyone@{args.version}")
        if not row:
            raise SystemExit("there is no such proposal")
        read = _read_first(hub, row["payload"].get("was"), row["payload"]["frames"], args,
                           f"nova frames approve {args.version} --as {args.as_member}")
        hub.approve_policy(actor, "frames", "everyone", args.version, alone=_alone(hub, args), frames_read=read)
        print("the Frames every agent is given are in force: " + (", ".join(
            f"{r['name']}@{r['version']}" for r in hub.frames_for_all()) or "none"))
    elif args.sub == "withdraw":
        hub.withdraw_policy(actor, "frames", "everyone", args.version, args.reason or "")
        print("withdrawn")


def cmd_member(args):
    """Add members and change groups, sponsors, profiles and credentials, as a member admin would on the Team page."""
    hub = build_hub(args)
    actor = hub.member(args.as_member)
    if args.sub == "add":
        out = hub.add_member(actor, {"kind": args.kind, "id": args.id, "name": args.name, "title": args.title or "",
                                     "email": args.email or "", "sponsor": args.sponsor, "roles": args.group or []})
        print(f"added {out['name']} ({out['id']}) in groups: {', '.join(out['roles']) or 'none'}")
    elif args.sub == "groups":
        out = hub.set_roles(actor, args.id, args.group or [])
        print(f"{out['name']} is in: {', '.join(out['roles']) or 'no groups'}")
    elif args.sub == "approve-groups":
        out = hub.approve_roles(actor, args.id, _alone(hub, args))
        print(f"{out['name']} is in: {', '.join(out['roles'])}")
    elif args.sub == "sponsor":
        out = hub.set_sponsor(actor, args.id, args.sponsor)
        print(f"{out['name']} is now sponsored by {out['sponsor']}")
    elif args.sub == "revoke":
        hub.revoke_token(actor, args.id, args.credential)
        print("revoked")
    elif args.sub == "passphrase-link":
        if args.id == args.as_member:  # the first member admin, before anyone else can issue them one
            actor = {"id": f"cli:{args.as_member}", "kind": "installer", "name": f"{actor['name']} (command line)"}
        out = hub.issue_setup_code(actor, args.id)
        works = f"does nothing until {second(hub.ask_rule(PEOPLE)[0])} approves it" if out["waits"] else f"works once, until {out['expires_at']}"
        print(f"one-time passphrase setup code for {args.id} ({works}; give it to them "
              f"in person or by phone, not by email):\n  {out['code']}\n"
              f"they open /setup in Nova, enter their member id, this code and a passphrase of their own")
        if out["waits"]:
            print(f"{another(hub.ask_rule(PEOPLE)[0])} approves it on their page, or with nova member approve-code {args.id} --as <policy owner>; {OR_ALONE}")
    elif args.sub in ("approve-code", "withdraw-code"):
        row = hub.policy_pending(CODE, args.id)
        if not row:
            raise SystemExit("no setup code for them waits for approval")
        if args.sub == "approve-code":
            hub.approve_policy(actor, CODE, args.id, row["version"], alone=_alone(hub, args))
            print(f"approved: the code {hub.member_name_of(row['author'])} has for {args.id} works now, once")
        else:
            hub.withdraw_policy(actor, CODE, args.id, row["version"])
            print("withdrawn: the code will not work")
    elif args.sub == "channel":
        hub.grant_channel(actor, args.id, args.channel, revoke=args.revoke)
        print(f"{args.id} {'no longer delivers' if args.revoke else 'delivers'} {args.channel} messages")
    elif args.sub == "tokens":
        for t in hub.tokens(actor, args.id):
            print(f"{t['id']}  {'revoked' if t['revoked'] else 'live   '}  {t['created_at'][:16]}  {t['label']}")
    elif args.sub == "list":
        for m in hub.members():
            print(f"{m['id']:22} {m['kind']:8} {m['status']:9} {', '.join(m['roles'])}"
                  + (f"  (sponsor {m['sponsor']})" if m["sponsor"] else ""))
    elif args.sub == "withdraw-groups":
        hub.withdraw_roles(actor, args.id)
        print("withdrawn")
    elif args.sub == "dependents":
        deps = hub.dependents(args.id)
        for d in deps:
            print(f"{d['id']:22} {d['kind']:8} {d['credentials']} live credential(s)"
                  + (f"; nobody else holds {', '.join(d['only_holder_of'])}" if d["only_holder_of"] else ""))
        if not deps:
            print("nothing depends on them")
    elif args.sub in ("disable", "ask-disable"):
        hand = {}
        for pair in args.hand_over or []:
            agent, _, person = pair.partition("=")
            if not person:
                raise SystemExit(f"--hand-over takes agent=person, not {pair!r}")
            hand[agent] = person
        stop = "all" if args.stop_all else (args.stop or [])
        if args.sub == "disable":
            out = hub.set_status(actor, args.id, "disabled", args.reason, hand_over=hand, stop=stop)
            print(f"{out['name']} is switched off")
            if out["roles_left_empty"]:
                print(f"nobody switched on now holds: {', '.join(out['roles_left_empty'])}")
        else:
            hub.request_switch_off(actor, args.id, args.reason, hand_over=hand, stop=stop)
            two = hub.ask_rule(PEOPLE)[0]
            print(f"asked: {second(two)} approves with nova member approve-disable {args.id} "
                  f"--as <{'another ' if two else ''}policy owner>; {OR_ALONE}")
    elif args.sub == "approve-disable":
        out = hub.approve_switch_off(actor, args.id, _alone(hub, args))
        print(f"{out['name']} is switched off")
    elif args.sub == "withdraw-disable":
        hub.withdraw_switch_off(actor, args.id)
        print("withdrawn")
    elif args.sub == "enable":
        out = hub.set_status(actor, args.id, "active")
        print(f"{out['name']} is switched on")
    elif args.sub == "profile":
        changes = {k: v for k, v in (("model", args.model), ("vision_model", args.vision_model),
                                     ("reading_model", args.reading_model), ("max_risk", args.max_risk))
                   if v is not None}
        if args.direct_writes is not None:
            changes["direct_writes"] = args.direct_writes == "yes"
        if args.skill is not None:
            changes["skills"] = args.skill
        if args.frame is not None or args.no_frames:
            changes["frames"] = args.frame or []
        out = hub.propose_agent_profile(actor, args.id, changes, args.note or "")
        if out["status"] == "active":  # a pure reduction: it only lets the agent do less
            print(f"version {out['version']} of {args.id}'s profile is in force: it only takes away, so it needs no "
                  f"approval (it is on the track)")
        else:
            print(f"proposed version {out['version']} of {args.id}'s profile; it takes effect when "
                  f"{another(hub.ask_rule(AGENTS)[0])} approves it: nova member approve-profile {args.id} {out['version']} --as <policy owner>; "
                  f"{OR_ALONE}")
    elif args.sub == "approve-profile":
        row = next((v for v in hub.agent_profile_versions(args.id) if v["version"] == args.version), {"profile": {}})
        read = _read_first(hub, hub.member(args.id)["profile"].get("frames"), row["profile"].get("frames"), args,
                           f"nova member approve-profile {args.id} {args.version} --as {args.as_member}")
        out = hub.approve_agent_profile(actor, args.id, args.version, alone=_alone(hub, args), frames_read=read)
        print(f"version {args.version} of {out['name']}'s profile is in force")
    elif args.sub == "withdraw-profile":
        hub.withdraw_agent_profile(actor, args.id, args.version, args.reason or "")
        print("withdrawn")
    elif args.sub == "profile-versions":
        for v in hub.agent_profile_versions(args.id):
            pr = v["profile"]
            print(f"v{v['version']:<3} {v['status']:9} {pr.get('model', ''):14} {pr.get('max_risk', 'low'):6} "
                  f"{', '.join(pr.get('skills', []))}  by {v['author']}"
                  + (f", Frames {', '.join(r['name'] + '@' + r['version'] for r in pr['frames'])}" if pr.get("frames") else "")
                  + (f", approved by {v['approved_by']}" if v["approved_by"] else ""))
    warn = hub.member_admin_warning()
    if warn and args.sub in ("list", "groups", "approve-groups", "disable", "approve-disable"):
        print("warning:", warn)
    req = hub.role_request(args.id) if args.sub in ("add", "groups") else None
    if req:
        target = hub.member(args.id)
        reasons = hub.role_wait_reasons(actor, target["kind"], hub.db.members.get(target["sponsor"] or "")
                                        if target["kind"] != "person" else None)
        two = hub.asked_two(req)[0]
        waiting = [r for r in req.get("roles") or [] if r in reasons and r not in target["roles"]]
        for r in waiting:   # the same reasons the Team page gives, one for each group that waits
            why = reasons[r].split(": ", 1)[1] if ": " in reasons[r] else ""
            print(f"{hub.group_words(r)} waits for {second(two)}" + (f": {why}" if why else ""))
        if not waiting:
            print(f"this change waits for {second(two)}")
        print(f"nova member approve-groups {args.id} --as <{'another ' if two else ''}policy owner>; {OR_ALONE}")


def cmd_selfcheck(args):
    from . import selfcheck
    raise SystemExit(selfcheck.main(port=args.port))


def cmd_verify(args):
    hub = build_hub(args)
    v = hub.verify()
    if v["ok"]:
        hub.track.anchor()
        print(f"track verifies: {v['events']} events, chain, seals and signatures intact; head {v['head']['seq']} "
              f"{v['head']['hash'][:16]} (keep a copy of the head, or of {hub.track.anchors or 'the anchors'}, "
              f"off this machine)")
        return
    print(f"track does NOT verify ({v['events']} events):")
    for p in v["problems"]:
        print("  -", p)
    raise SystemExit(1)


def _anchor_store(sd: Path):
    """Where this hub's anchors are (``NOVA_ANCHORS``, else a file in the state folder): the hub's own choice."""
    from .anchors import choose
    return choose(sd)


def _set_aside_anchors(store, sd: Path):
    """Before ``init --force`` drops ``store``: the anchors of its track, set aside (``Track.set_aside``): a file is
    moved, in a database a marker is added. The anchors database itself is never dropped."""
    from .track import Track, hub_secret
    anchors = _anchor_store(sd)
    return Track(store, hub_secret(sd), anchors).set_aside() if anchors.exists() else None


def _local_hub() -> bool:
    """Whether this machine reaches a hub's database (an agent working through the API may have none)."""
    try:
        with database() as store:
            return _has_hub(store)
    except Exception:  # noqa: BLE001 - no database here: the agent works without the hub's model settings
        return False


BACKUP_FORMAT = "nova-mongodb/1"
_SAFE_NAME = re.compile(r"[A-Za-z0-9_-]{1,128}")


def _json_options():
    from bson import json_util
    return json_util.CANONICAL_JSON_OPTIONS


def _index_text(index: list) -> str:
    """``files/index.json`` as it is written: the same words in every form of a seed, so their digest is the same."""
    from bson import json_util
    return json_util.dumps(index, json_options=_json_options(), indent=2)


class _DirSink:
    """Where ``_dump_to`` writes, as a directory: ``<collection>.jsonl``, ``files/<name>``, ``files/index.json``.
    ``nova/seed_h5.py`` has the other one, a single HDF5 file."""

    def __init__(self, dest: Path):
        self.dest = dest
        dest.mkdir(parents=True, exist_ok=True)

    def collection(self, name: str, rows) -> int:
        n = 0
        with open(self.dest / f"{name}.jsonl", "w", encoding="utf-8") as fh:
            for row in rows:
                fh.write(row + "\n")
                n += 1
        return n

    def file(self, number: int, entry: dict, data: bytes) -> None:
        (self.dest / "files").mkdir(exist_ok=True)
        (self.dest / "files" / entry["file"]).write_bytes(data)

    def index(self, index: list) -> None:
        (self.dest / "files").mkdir(exist_ok=True)
        (self.dest / "files" / "index.json").write_text(_index_text(index))


class _DirSource:
    """What ``_load_from`` reads, from a directory ``_DirSink`` wrote."""

    def __init__(self, src: Path):
        self.src = src

    def lines(self, name: str):
        with open(self.src / f"{name}.jsonl", encoding="utf-8") as fh:
            yield from fh

    def index(self) -> list:
        from bson import json_util
        path = self.src / "files" / "index.json"
        return json_util.loads(path.read_text(), json_options=_json_options()) if path.exists() else []

    def file_bytes(self, entry: dict) -> bytes:
        with open(self.src / "files" / entry["file"], "rb") as fh:
            data = fh.read(entry["size"] + 1)  # never more than it is listed with, whatever is there
        if len(data) > entry["size"]:
            raise SystemExit(f"file {entry['id']} is longer than the {entry['size']} bytes it is listed with")
        return data


def _dump(store, dest: Path) -> dict:
    """Write the whole database into the directory ``dest``: each collection as JSON Lines (MongoDB canonical extended
    JSON, so every type comes back as it was), every file under ``files/`` with ``files/index.json``. The caller writes
    ``backup.json`` (or a seed's manifest) last, so a copy that stopped half way has none and is never loaded. Returns
    the manifest."""
    return _dump_to(store, _DirSink(dest))


def _dump_to(store, sink, keep=None) -> dict:
    """``_dump`` into any sink. The collections and the stored files are read from one snapshot, so a hub that is
    serving is copied consistently (MongoDB keeps a snapshot for some five minutes by default). ``keep(collection,
    document)``: the document as it is to be written, or None to leave it out."""
    from bson import json_util
    from .db import utcnow
    opts = _json_options()
    counts, head = {}, None
    raw = store.client.get_database(store.name)  # exact numbers read as Decimal128: written as $numberDecimal
    with store.client.start_session(snapshot=True) as s:
        for name in store.collections():
            docs = raw[name].find({}, session=s).sort("_id", 1)
            if keep:
                docs = (kept for doc in docs if (kept := keep(name, doc)) is not None)
            counts[name] = sink.collection(name, (json_util.dumps(doc, json_options=opts) for doc in docs))
        head = store.db["events"].find_one({}, {"seq": 1, "hash": 1}, sort=[("seq", -1)], session=s)
        index = []
        for i, (fid, data, meta) in enumerate(store.files_at(s)):
            fname = _file_name(i, fid)
            entry = {"id": fid, "file": fname, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                     "metadata": meta}
            sink.file(i, entry, data)
            index.append(entry)
    sink.index(index)
    manifest = {"format": BACKUP_FORMAT, "at": utcnow(), "database": store.name,
                "head": {"seq": head["seq"], "hash": head["hash"]} if head else {"seq": 0, "hash": ""},
                "collections": counts, "files": len(index)}
    return manifest


def _file_name(number: int, fid) -> str:
    """The name a stored file has under ``files/``: its id where that is safe as a file name, else its number."""
    return fid if isinstance(fid, str) and _SAFE_NAME.fullmatch(fid) else f"file-{number:06d}"


MAX_STORED = 1 << 30  # no stored file of a seed or a backup is read beyond this


def _name_problem(entry: dict) -> str | None:
    """What is wrong with a stored file's entry in ``files/index.json``, or None. It has one right name (``_file_name``:
    its id, or ``file-<number>``), so no other, a path out of the folder included, is ever opened; and it says its size,
    which is all that is read."""
    fid, name, size = entry.get("id"), entry.get("file"), entry.get("size")
    safe = isinstance(fid, str) and _SAFE_NAME.fullmatch(fid)
    if not (isinstance(name, str) and (name == fid if safe else re.fullmatch(r"file-[0-9]{6,}", name))):
        return f"file {fid} is listed under the name {name!r}, which is not its own"
    if type(size) is not int or not 0 <= size <= MAX_STORED:
        return f"file {fid} is listed with a size of {size!r}, which no stored file has"
    return None


def _collection_problem(name) -> str | None:
    """What is wrong with the name a seed or a backup gives a collection, or None. Its rows are read from a file of that
    name, so it is a plain name."""
    if isinstance(name, str) and name != "locks" and re.fullmatch(r"[a-z][a-z0-9_]*", name):
        return None
    return f"it names a collection {name!r} Nova does not have"


def _irregular(src: Path) -> list[str]:
    """What in the folder ``src`` is neither a folder nor a regular file (a link, a device, a pipe), each in words.
    Nothing is opened. ``src`` itself may be named through a link."""
    out = []
    for top, folders, names in os.walk(src):  # a link to a folder is listed, never gone into
        for name in folders + names:
            p = Path(top) / name
            mode = os.lstat(p).st_mode
            if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                what = "a link" if stat.S_ISLNK(mode) else "not a regular file"
                out.append(f"{p.relative_to(src).as_posix()} is {what}")
    return sorted(out)


def _refuse_outside(src: Path) -> None:
    """Refuse a folder to be loaded (a directory seed, a backup) that would have Nova read anything but its own regular
    files. Called before anything in it is parsed and before anything is written."""
    problems = _irregular(src)
    if not problems:
        problems = [bad for e in _DirSource(src).index() if (bad := _name_problem(e))]
    if problems:
        raise SystemExit(f"{src}/ is not loaded:\n  - " + "\n  - ".join(problems))


def _load(store, src: Path, manifest: dict) -> dict:
    """Load a backup written by ``_dump`` into an empty database. Returns the restored head of the track."""
    return _load_from(store, _DirSource(src), manifest)


def _load_from(store, source, manifest: dict) -> dict:
    """``_load`` from any source."""
    from bson import json_util
    opts = _json_options()
    for name, want in sorted((manifest.get("collections") or {}).items()):
        if bad := _collection_problem(name):
            raise SystemExit(f"the backup cannot be loaded: {bad}")
        coll, batch, n = store.db[name], [], 0
        for line in source.lines(name):
            if not line.strip():
                continue
            batch.append(json_util.loads(line, json_options=opts))
            if len(batch) >= 1000:
                coll.insert_many(batch, ordered=True)
                n, batch = n + len(batch), []
        if batch:
            coll.insert_many(batch, ordered=True)
            n += len(batch)
        if n != want:
            raise SystemExit(f"the backup's {name} has {n} documents, its manifest says {want}: it is damaged")
    store.bumped(sorted(manifest.get("collections") or {}))  # written around the store: its counters (a process that kept rows) move
    for e in source.index():
        data = source.file_bytes(e)
        if hashlib.sha256(data).hexdigest() != e.get("sha256"):
            raise SystemExit(f"the backup's file {e['id']} does not match its checksum: it is damaged")
        store.put_file(e["id"], data, e.get("metadata") or {})
    head = store.events.find_one(sort=[("seq", -1)], fields=["seq", "hash"])
    got = {"seq": head["seq"], "hash": head["hash"]} if head else {"seq": 0, "hash": ""}
    if got != manifest.get("head"):
        raise SystemExit(f"the restored track ends at event {got['seq']}, the backup's manifest at "
                         f"{(manifest.get('head') or {}).get('seq')}: the backup is damaged")
    return got


def _refuse_half_a_load(store) -> None:
    """Before a database is saved: what a seed load left half done, saved as whole, would load cleanly elsewhere."""
    if store.load_mark():
        raise SystemExit(f"{store.unfinished_load()} Nothing is saved.")


def cmd_backup(args):
    """A consistent copy of the hub's database (every collection and file) and of the anchors, from wherever they are
    kept (a file, or the anchors database). The secret is not copied: keep it in your secret store. A backup without
    the anchors of the hub that wrote it cannot show that nothing was taken out.

    It only reads: it opens the database with no index made and writes no event, so the user it runs as may hold MongoDB's
    ``backup`` role alone (the pod's backup user, ``NOVA_BACKUP_DATABASE``). A backup is put on the track by the server
    that asked for it (the scheduled tick, Phase 4E of docs/plans/nova-in-tapas.md), which writes as the app's own user."""
    sd, dest = state_dir(args), Path(args.dest)
    if dest.exists() and any(dest.iterdir()):
        raise SystemExit(f"{dest}/ is not empty; back up into a new directory")
    with database(read_only=True) as store:  # as MongoDB's `backup` role may be: nothing is made or written
        _refuse_half_a_load(store)
        if not _has_hub(store):
            raise SystemExit(f"there is no organization in the database {store.name}")
        manifest = _dump(store, dest)
    anchors = _anchor_store(sd)
    saved = _save_anchors(anchors, dest / "track.anchors")
    manifest["anchors"] = saved
    (dest / "backup.json").write_text(json.dumps(manifest, indent=2, default=decimals.jsonable))
    head = manifest["head"]
    print(f"backed up to {dest}/: the track up to event {head['seq']}, {sum(manifest['collections'].values())} "
          f"documents and {manifest['files']} file(s)" + (" and its anchors" if saved else "")
          + ". The secret is not in it: keep NOVA_SECRET (or state/.secret) in your secret store.")


def _save_anchors(anchors, dest: Path) -> bool:
    """Copy the anchors in force to ``dest``, one line of JSON each. A file is copied as it is; from a database, the
    lines after its last marker (the ones before it belong to a track that was dropped on purpose)."""
    import shutil
    from .anchors import FileAnchors
    if not anchors or not anchors.exists():
        return False
    if isinstance(anchors, FileAnchors):
        shutil.copyfile(anchors.path, dest)
        return True
    lines = anchors.lines()
    lines = lines[max([i for i, line in enumerate(lines) if "aside" in line], default=-1) + 1:]
    dest.write_text("".join(json.dumps(line, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"
                            for line in lines if "bad" not in line))
    return bool(lines)


def _restore_anchors(anchors, src: Path) -> bool:
    """Put a backup's anchors back where there are none (a new machine, or an anchors database made again). Where
    there are some they stay as they are, whatever the backup holds."""
    from .anchors import FileAnchors
    saved = src / "track.anchors"
    if not anchors or anchors.exists() or not saved.exists():
        return False
    if isinstance(anchors, FileAnchors):
        anchors.path.parent.mkdir(parents=True, exist_ok=True)
        anchors.path.write_text(saved.read_text())
        return True
    for raw in saved.read_text().splitlines():
        anchors.append(json.loads(raw))
    return True


def cmd_restore(args):
    """Put a backup's database back. The anchors and the secret stay as they are (the anchors come back from the backup
    only where there are none): the anchors still name the events the backup does not have, so verify reports them
    until a policy owner records the loss with ``track restored``."""
    import time
    sd, src = state_dir(args), Path(args.src)
    if not (src / "backup.json").exists():
        raise SystemExit(f"there is no backup in {src}/ (no backup.json)")
    _refuse_outside(src)  # before any of it is read, and before the database is dropped or written
    manifest = json.loads((src / "backup.json").read_text())
    if manifest.get("format") != BACKUP_FORMAT:
        raise SystemExit(f"{src}/ is not a backup this version of Nova can restore (format {manifest.get('format')!r})")
    with database() as store:
        half = store.load_mark()
        if half and not args.force:
            raise SystemExit(store.unfinished_load())
        store.db["locks"].delete_one({"_id": LOAD_MARK})  # --force: what a stopped load left is replaced
        if not _is_empty(store):
            if not args.force:
                raise SystemExit(f"the database {store.name} is not empty; stop Nova, then pass --force (the "
                                 f"current one is backed up beside the state first)")
            kept = sd / f"before-restore-{time.strftime('%Y%m%d-%H%M%S')}"
            before = _dump(store, kept)
            before["anchors"] = False
            # part of a seed is kept as it is, under a name `restore` does not take for a whole backup
            (kept / ("half-a-load.json" if half else "backup.json")).write_text(
                json.dumps(before, indent=2, default=decimals.jsonable))
            print(f"the current database, which holds a seed load that did not finish, is kept in {kept}/ for looking "
                  f"at; it is not a backup to restore" if half else
                  f"the current database is kept in {kept}/ (restore it like any backup)")
            store.drop_database()
    sd.mkdir(parents=True, exist_ok=True)
    with database() as store:  # opened again: its indexes are made before the documents go in
        head = _load(store, src, manifest)
        name = store.name
    if _restore_anchors(_anchor_store(sd), src):
        print("the backup's anchors are put back: there were none here")
    print(f"restored the database {name} from {src}/: the track up to event {head['seq']}. Next, a policy owner "
          f"records what was lost: nova track restored --as <policy owner>, then nova verify.")


def cmd_seed_save(args):
    from . import seed
    seed.cmd_seed_save(args)


def cmd_seed_load(args):
    from . import seed
    seed.cmd_seed_load(args)


def cmd_seed_check(args):
    from . import seed
    seed.cmd_seed_check(args)


def cmd_seed_convert(args):
    from . import seed
    seed.cmd_seed_convert(args)


def cmd_track_restored(args):
    sd = state_dir(args)
    if not os.environ.get("NOVA_SECRET") and not (sd / ".secret").exists():
        raise SystemExit("recording a restore needs the secret that sealed the track: set NOVA_SECRET")
    hub = build_hub(args)
    seq = hub.record_restore(_person(hub, args.as_member), args.note or "")
    ev = hub.track.get(seq)
    lost = ev["data"].get("lost_through")
    print(f"recorded in the track (event {seq}): the anchors vouch for events up to {ev['data']['lost_after']}; "
          f"the ones after it that the backup did not have were lost"
          + (f", up to event {lost} at least" if lost else "") + "; the anchors hold the track from here.")


def cmd_owners_recover(args):
    sd = state_dir(args)
    if not os.environ.get("NOVA_SECRET") and not (sd / ".secret").exists():
        raise SystemExit("recovering a policy owner needs the secret that sealed the track: set NOVA_SECRET")
    hub = build_hub(args)
    out = hub.recover_policy_owner(args.grant, args.reason or "")
    print(f"{out['name']} is a policy owner again (group {out['role']}); the track records that the server holder did it")
    _say_code_needed(hub, out)


def _say_code_needed(hub, member: dict) -> None:
    """What to do next for somebody who was given a power and has no passphrase to sign in with (it ends where one person gave the code)."""
    from .integrations import gateway
    if not gateway.signs_people_in() and not hub.has_passphrase(member["id"]):
        print(f"they have no passphrase, so give them a code to set one: {hub.holder_setup_command(member['id'])}")


def cmd_owners_key(args):
    sd = state_dir(args)
    if not os.environ.get("NOVA_SECRET") and not (sd / ".secret").exists():
        raise SystemExit("giving the organization's key needs the secret that sealed the track: set NOVA_SECRET")
    hub = build_hub(args)
    had = hub.key_holder()
    out = hub.give_key(args.give)
    print(f"{out['name']} holds the organization's key" + (f", which {had['name']} had" if had else "")
          + "; the track records that the server holder gave it")
    _say_code_needed(hub, out)


def cmd_owners_approve_switch_off(args):
    sd = state_dir(args)
    if not os.environ.get("NOVA_SECRET") and not (sd / ".secret").exists():
        raise SystemExit("approving as the server holder needs the secret that sealed the track: set NOVA_SECRET")
    hub = build_hub(args)
    asked = hub.db.members.get((hub.off_request(args.member) or {}).get("by") or "")
    out = hub.holder_approves_switch_off(args.member)
    print(f"{out['name']} is switched off; the track records that the server holder approved it")
    if asked and hub.is_organization_owner(asked):
        print(f"{asked['name']}, who asked, is the organization's owner and may approve one alone, without the server "
              f"holder: on the member's page, or nova member approve-disable <member> --as {asked['id']} --alone \"<reason>\"")
    if hub.policy_owner_count() < hub.MIN_POLICY_OWNERS:
        if hub.organization_owners():
            print("Fewer than two policy owners are left: the organization's owner approves changes alone, giving a reason, "
                  "until there is a second")
        else:
            print("Fewer than two policy owners are left, so nothing can be approved: "
                  "nova owners recover --grant <person>")
    if not hub.member_admins():
        print("Nobody switched on manages members now (adds people, changes groups, switches someone off) until two "
              "policy owners put someone in that group: one asks, the other approves (or the organization's owner does "
              "both, alone).")
    if out.get("roles_left_empty"):
        names = [hub.role(r)["name"] if hub._role_known(r) else r for r in out["roles_left_empty"]]
        print(f"Nobody switched on now holds: {', '.join(names)}")
    for aid in out.get("stopped") or []:
        print(f"{hub.member(aid)['name']} stopped with them: it needs a new sponsor (nova member sponsor) and "
              f"new credentials from that sponsor before it runs again")
    for aid, sp in (out.get("handed_over") or {}).items():
        print(f"{hub.member(aid)['name']} is now sponsored by {hub.member(sp)['name']}")


def cmd_module_list(args):
    from . import pack as packmod
    hub = build_hub(args)
    for mid, why in hub.module_problems.items():
        print(f"{mid:12} {'refused':10} {why}")
    for mid in hub.modules_here():
        st = hub.module_status(mid)
        try:
            m = hub.module_read(mid)
        except (FileNotFoundError, ValueError) as exc:
            if not st["installed"]:
                print(f"{mid:12} {'unreadable':10} {exc}")
            _say_other_version(hub, mid)
            continue  # (an installed one: said above)
        mark = {"running": "installed", "not_running": "not run"}.get(st["state"], "available")
        needs = f" (needs {', '.join(packmod.needs_words(m))})" if m.requires else ""
        version = hub.module_version(mid) if st["installed"] else m.version
        print(f"{mid:12} {mark:10} {m.organization.get('name', mid)} {version}: {m.organization.get('summary', '')}{needs}")
        _say_other_version(hub, mid)


def _say_other_version(hub, mid: str) -> None:
    """The package of the module that waits, or what came with this Nova where that is not the version in force
    (``Hub.module_other_version``)."""
    if other := hub.module_other_version(mid):
        print(f"  {other['words']}")


def _say_other_publisher(hub, mid: str) -> None:
    if stranger := hub.module_other_publisher(mid):
        print(f"  check who made it: {stranger}")


RUNS_NOW = "A Nova that runs on this database takes it up at its next request."
LIVE_HINT = ("Nova, running on this database, picks the change up on its next request (no restart needed); its modules "
             "page says if it could not")


def cmd_module_install(args):
    hub = build_hub(args)
    actor = hub.member(args.as_member)
    if not actor:
        raise SystemExit(f"there is no member {args.as_member}")
    out = hub.install_module(actor, args.name, _alone(hub, args), lock_out=args.lock_out)
    print(f"installed {out['module']} version {out['version']}")
    _say_unread(out.get("unread"))
    print(LIVE_HINT)


def _person(hub, mid):
    try:
        return hub.member(mid)
    except Exception:
        raise SystemExit(f"there is no member {mid}") from None


def cmd_import(args):
    """Records from a file (CSV or NDJSON) as a mapping (TOML) says, as a person or service: every row is checked as a
    form's write is, and if any row has a problem nothing is written (``importer``). ``--dry-run``: the same run,
    undone, to see what it would do."""
    from . import importer
    hub = build_hub(args)
    me = _person(hub, args.as_member)
    got = importer.run(hub, me, Path(args.mapping).read_text(encoding="utf-8"), Path(args.file).read_bytes(),
                       name=Path(args.file).name, dry_run=args.dry_run, agreed=args.confirm)
    counts = ", ".join(f"{len(got[k])} {k}" for k in ("created", "updated", "unchanged", "skipped") if got[k])
    rows = f"{got['rows']} row{'' if got['rows'] == 1 else 's'}"
    if got["problems"]:
        raise SystemExit("\n".join([f"nothing was imported: {len(got['problems'])} of {got['records']} "
                                     f"{got['type']} records have problems", *("  " + x for x in got["problems"])]))
    if got["asks"] and not got["written"]:
        asks = [f"  {a['rows']}: {a['title']} {' '.join(a['says'])}" for a in got["asks"]]
        print("\n".join([f"nothing was written yet: {rows} would make {counts}, and move records to another space:", *asks,
                         f"to go on, run it again with --confirm {got['confirm']}"]))
        raise SystemExit(0 if got["dry_run"] else 1)
    if got["dry_run"]:
        print(f"a dry run, so nothing was written: {rows} would make {counts or 'no change'}")
        return
    print(f"import {got['import']}: {rows} of {Path(args.file).name}: {counts or 'no change'} "
          f"(the file is kept, {got['file']['blob'][:12]})")


def cmd_export(args):
    """A bulk export, for a policy owner: every record of one type (``--type``), or of every type (``--all``), into
    files. Each record is a read on the track (how=export) and the export is an event (records.exported)."""
    from . import export
    hub = build_hub(args)
    me = _person(hub, args.as_member)
    out = Path(args.out)
    if args.all:
        files, manifest = export.everything(hub, me, args.format or "ndjson")
        out.mkdir(parents=True, exist_ok=False)
        for name, body in files.items():
            (out / name).write_bytes(body)
        n = sum(x["count"] for x in manifest["output"])
        left = sum(x["count"] for x in manifest["left_out"])
        print(f"exported {n} records of {len(manifest['output'])} types into {out}/ (manifest.json lists them)"
              + (f"; {left} records you may not read were left out" if left else ""))
        _say_of_limits(hub, me)
        return
    ext = out.suffix.lstrip(".").lower()  # the format the file's name says, else CSV
    fmt = args.format or (ext if ext in ("csv", "ods", "xlsx") else "csv")
    x = export.records_list(hub, me, args.type, fmt, every=True)
    if out.is_dir():
        out = out / x.filename
    if out.exists():
        raise SystemExit(f"{out} exists; name a new file")
    out.write_bytes(x.body)
    print(f"exported {x.count} {args.type} records as {fmt} into {out}")
    _say_of_limits(hub, me)


def _say_of_limits(hub, me) -> None:
    from . import export
    if line := export.limits_line(hub, me):
        print(line)


def cmd_module_review(args):
    hub = build_hub(args)
    me = _person(hub, args.as_member)
    # said before the signature, not after: what the code lets send an agent's words unread is what the reviewer signs for
    try:
        plan = hub.module_plan(args.name)
        unread, asks = plan["unread"], plan["asks"]
    except (FileNotFoundError, ValueError):
        unread = asks = None  # approve_module_code says what is wrong with the name or the files
    _say_other_publisher(hub, args.name)
    if unread:
        print(f"{args.name} names text strangers wrote, or may send an agent's words unread:")
        _say_unread(unread)
    if asks:
        print(f"{args.name} asks to reach these (no agent does until the organization approves it, on Settings under Where data goes):")
        _say_unread(asks)
    out = hub.approve_module_code(me, args.name)
    print(f"reviewed {out['module']} {out['version']} ({out['digest'][:12]}): " + (
          "another policy owner can install or upgrade it now; the organization's owner may on their own review, with --alone \"<reason>\""
          if hub.ask_rule(MODULES)[0] else "a policy owner can install or upgrade it now"))


def _need_overlay(args) -> None:
    with database() as store:
        if not store.get_setting("overlay"):
            raise SystemExit("no overlay is installed here; set one up with `nova init`")


# phase 1: the overlay is the installed pack (its required modules are the pack's modules), so these are the same
# change-controlled steps; they ask that an overlay was installed.
def cmd_overlay_status(args):
    _need_overlay(args)
    cmd_pack_status(args)
    hub = build_hub(args)
    for c in hub.connector_status():  # what the overlay attaches from outside: reviewed by digest as a module is
        line = f"connector {c['id']} {c.get('version', '?')}: " + \
            (f"on disk {c['digest'][:12]}, in force {(c.get('in_force') or '?')[:12]}" if c.get("digest") else "")
        print(line.rstrip())
        if c.get("problem"):
            print("  " + c["problem"])
        if c["changed"] and c.get("digest"):
            print("  reviewed by " + ", ".join(c["reviewed_by"]) if c["reviewed_by"] else "  not reviewed yet")


def cmd_overlay_convert(args):
    """An overlay's, module's or connector's definitions from TOML (and its comments) to JSON (and its remarks), the TOML
    deleted only when every file is written and reads back as it did (``nova/convert.py``). Needs no organization."""
    from . import convert
    path = Path(args.dir)
    if not path.is_dir():
        raise SystemExit(f"error: {path} is not a directory")
    rep = convert.convert(path, dry_run=args.dry_run, flat=args.flat)
    for line in rep.lines(args.report):
        print(line)
    if not rep.files:
        raise SystemExit("error: no overlay, module or connector with TOML definitions is there (--flat: a directory of "
                         "type files)")
    if rep.failed:
        raise SystemExit(1)
    if args.dry_run:
        print("dry run: nothing was written")


def cmd_schema_export(args):
    """JSON Schemas of the definitions, for an editor (``nova/schema_export.py``). Needs no organization."""
    from . import schema_export
    for p in schema_export.export(Path(args.out)):
        print(p)


def cmd_overlay_review(args):
    _need_overlay(args)
    cmd_pack_review(args)
    hub = build_hub(args)
    me = _person(hub, args.as_member)
    for c in hub.connector_status():
        if c["changed"] and c.get("digest"):
            out = hub.approve_connector_code(me, c["id"])
            print(f"reviewed the {out['connector']} connector {out['version']} ({out['digest'][:12]}): another "
                  f"policy owner can upgrade to it now; the organization's owner may on their own review, with "
                  f"--alone \"<reason>\"")


def cmd_upgrade(args):
    """What waits to be put into force, or, with ``--as``, all of it put into force in one step (``Hub.upgrade_all_that_waits``)."""
    hub = build_hub(args)
    waits = hub.what_waits()
    if not args.as_member:
        for x in waits["parts"]:
            print(f"{x['what']}: version {x['version']}, {x['have'] or 'none'} in force; "
                  + (f"reviewed by {', '.join(x['reviewed_by'])}" if x["reviewed_by"] else "not reviewed yet"))
            if x["kind"] == "module":
                _say_other_publisher(hub, x["id"])
        for why in waits["left"]:
            print(f"no part of it: {why}")
        if waits["first"]:
            print(f"First: {hub.said_first(waits['first'])} (nova module review --as <one> {waits['first'][0]}, then nova module install "
                  f"--as <the other> {waits['first'][0]}).")
        print("A policy owner puts all of it into force together with `nova upgrade --as <them>`, once another has reviewed each."
              if waits["parts"] else "There is nothing to upgrade.")
        return
    done = hub.upgrade_all_that_waits(_person(hub, args.as_member), _alone(hub, args), lock_out=args.lock_out)
    for out in done["modules"]:
        print(f"the {out['module']} module {out['version']} is in force.")
        _say_unread(out.get("unread"))
        _say_changed(out)
        for p in out["proposed"]:
            print(f"  proposed {p['kind']} {p['id']} v{p['version']}: another policy owner approves it")
    _say_overlay_upgraded(hub, done)
    for why in waits["left"]:
        print(f"no part of it: {why}")
    print(LIVE_HINT)


def cmd_overlay_upgrade(args):
    _need_overlay(args)
    hub = build_hub(args)
    _say_overlay_upgraded(hub, hub.upgrade_overlay(_person(hub, args.as_member), _alone(hub, args), lock_out=args.lock_out))


def _say_overlay_upgraded(hub, done: dict) -> None:
    if done["overlay"]:
        _say_pack_upgraded(hub, done["overlay"])
    for out in done["connectors"]:
        print(f"the {out['connector']} connector {out['version']} is in force. {RUNS_NOW}")
        _say_unread(out.get("unread"))
        for label in out.get("added", []):
            print(f"  added, active: {label}")
        _say_changed(out)
        for new, n in (out.get("retyped") or {}).items():
            print(f"  kept as {new}: {n} record(s) of the type it had before")
        for d in out.get("proposed", []):
            print(f"  proposed: {d['kind']} {d['id']} version {d['version']} (the organization's own stays until a policy "
                  f"owner other than you compares and approves it)")
    if done["waiting"]:
        print(f"{hub.connectors_wait(done['waiting'])}, then upgrade the overlay again")


def _source_asked(args) -> str | None:
    """The folder ``nova overlay review <folder or name>`` names, or None."""
    what = getattr(args, "overlay_source", None)
    return _resolve_overlay(what) if what else None


def cmd_pack_status(args):
    hub = build_hub(args)
    force = hub._pack_in_force() or {}
    state = hub.overlay_state()
    try:
        target = hub.overlay_to_review(in_force=True)
    except (HubError, ValueError, OSError) as exc:
        target = None
        print(f"the organization pack: {exc}")
    if target:
        p = target.pack
        where = "reviewed and waiting" if target.origin == "candidate" else "on disk"
        print(f"organization pack {p.id} {p.version}: {where} {p.digest[:12]}, in force {(force.get('digest') or '?')[:12]}")
    if hub.pack_problem:
        print("  " + hub.pack_problem)
    for why in hub.pack_warnings:
        print("  " + why)
    if missing := hub.names_not_given():
        print(f"  {hub.NAMES_NOT_GIVEN}: {'; '.join(missing)}")
    if types := hub.permissions_not_said():
        print(f"  {hub.PERMISSIONS_NOT_SAID}: {', '.join(types)}")
    _say_overlay_state(state)
    for mid in hub.installed_modules():
        st = hub.module_status(mid)
        print(f"module {mid} {hub.module_version(mid)}: {'running' if st['running'] else 'not running: ' + st['why']}")
        _say_other_version(hub, mid)
    for mid in hub.packages_waiting():
        if mid not in hub.installed_modules():
            print(f"module {mid}: not installed")
            _say_other_version(hub, mid)
    if not target:
        return
    reviewers = hub.pack_reviewers(p)
    if not hub._digest_ok(force.get("digest"), p):
        print("  reviewed by " + ", ".join(reviewers) if reviewers else "  not reviewed yet")
        _say_unread(web_access.unread_declared(p))  # what the files name, for whoever reviews or upgrades
        for r in hub.leave_out_plan(p):  # what the upgrade would retire: left out of the modules, still in force here
            print(f"  would {r['words']}")
        plan = hub.overlay_plan(p)
        for line in hub.standard_would(p):
            print(f"  {line}")
        _say_impact("  would put into force, changed: ", hub.upgrade_impact(p, plan.get("changed", [])))
        for line in hub.shipped_plan(p, ""):
            print(f"  would change a record it ships: {line}")
        refused, left = hub.overlay_records_refused(p)
        for line in refused:
            print(f"  would not bring in a record it ships, so nobody signs for it: {line}")
        for line in left:
            print(f"  would leave out a record it ships, which somebody may make by hand: {line}")
        for label in plan.get("kept", []):
            print(f"  would leave the organization's own {label} as it is, and propose this version's")


def _say_impact(before: str, impact: dict[str, list[str]]) -> None:
    """What each changed definition of a version changes (``Hub.upgrade_impact``)."""
    for label, notes in impact.items():
        print(f"{before}{label}")
        for note in notes:
            print(f"      {note}")


def _folder_not_used(state: dict) -> str:
    """The words for a folder the overlay came from that is there and is not what runs: it differs from the copy in force,
    or does not read. "" when it is equal or gone, or no copy is kept (the folder is then what is read)."""
    source = state["source"]
    if not (source and state["kept"] and state["source_exists"]):
        return ""
    if state["why"]:
        return f"the folder it came from, {source}, does not read: {state['why']}"
    if not state["differs"]:
        return ""
    changed = f" ({', '.join(state['changed'])})" if state["changed"] else ""
    return (f"the folder it came from, {source}, differs from what is in force{changed}: nothing of it is used until a "
            f"policy owner reviews it (nova overlay review) and another upgrades to it")


def _say_overlay_state(state: dict) -> None:
    """Where the overlay's files are: the copy in force, the folder it came from and whether that one differs."""
    if state["kept"]:
        print(f"  kept in the database: files {state['kept'][:12]}")
    elif not state["named"]:
        print("  no copy is kept in the database yet: the folder below is what is read")
    source = state["source"]
    if source and state["kept"]:
        if not state["source_exists"]:
            print(f"  it came from {source}, which holds no overlay now: Nova runs the copy in force")
        elif _folder_not_used(state):
            print(f"  {_folder_not_used(state)}")
    elif source:
        print(f"  folder: {source}")
    if state["candidate"]:
        print(f"  reviewed files wait to be upgraded to: {state['candidate'][:12]}")


def cmd_pack_review(args):
    source = _source_asked(args)
    hub = build_hub(args)
    me = _person(hub, args.as_member)
    hub.require(me, "policy_owner", "organization:main", "review the organization pack")
    target = hub.overlay_for_review(source)  # one snapshot: what is said here is what is signed for
    unread = web_access.unread_declared(target.pack)
    if unread:  # said before the signature: it is what the reviewer signs for
        print("The organization pack names text strangers wrote, or may send an agent's words unread:")
        _say_unread(unread)
    out = hub.review_pack(me, target=target)
    read = {"copy": "the copy in force"}.get(out["origin"], f"the files in {out['source']}")
    print(f"reviewed the organization pack {out['pack']} {out['version']} ({out['digest'][:12]}), {read}: "
          f"{another(hub.ask_rule(MODULES)[0])} can upgrade to it now")


def cmd_pack_upgrade(args):
    hub = build_hub(args)
    _say_pack_upgraded(hub, hub.upgrade_pack(_person(hub, args.as_member), _alone(hub, args), lock_out=args.lock_out))


def _say_changed(out: dict) -> None:
    for label in out.get("changed", []):
        print(f"  changed, in force: {label}")
    for line in out.get("records_left_out", []):
        print(f"  left out, somebody may make it by hand: {line}")


def _say_pack_upgraded(hub, out: dict) -> None:
    print(f"the organization pack {out['pack']} {out['version']} is in force. {RUNS_NOW}")
    if hub.overlay_state()["differs"]:
        print("  the folder it came from has changed since the review: what was reviewed is in force; review again for "
              "the newer files")
    for line in out.get("standard") or []:
        print(f"  {line}")
    _say_unread(out.get("unread"))
    given = out.get("handed_over") or {}
    for mid, got in (given.get("modules") or {}).items():
        if got["took"]:
            print(f"  handed over to the {mid} module: {', '.join(got['took'])}")
        if got["back"]:
            print(f"  the {mid} module's own again: {', '.join(got['back'])}")
    if given.get("retired"):
        print(f"  still retired, as they were here: {', '.join(given['retired'])}")
    if given.get("renamed"):
        print(f"  {given['renamed']} renamed; {given.get('runs', 0)} run(s), {given.get('lists', 0)} access list(s) and "
              f"{given.get('agents', 0)} agent(s) now say the new names")
    for label in out.get("added", []):
        print(f"  added, active: {label}")
    _say_changed(out)
    for d in out.get("proposed", []):
        print(f"  proposed: {d['kind']} {d['id']} version {d['version']} (the organization's own stays until a policy owner "
              f"other than you compares and approves it)")
    for label in out.get("retired", []):
        print(f"  retired: {label} (the organization leaves it out)")
    for r in out.get("in_flight", []):
        print(f"  still under way: {r['words'].removeprefix('retire ')}")


def cmd_overlay_export(args):
    """The copy of the overlay in force, written to a folder (``Hub.export_overlay``)."""
    _need_overlay(args)
    hub = build_hub(args)
    out = hub.export_overlay(Path(args.dir))
    print(f"wrote the overlay in force ({out['count']} files, {out['files'][:12]}) to {args.dir}: "
          f"`nova init --overlay {args.dir}` installs it. These are the files as they were reviewed; definitions changed "
          f"in the web since are not in them.")


def cmd_module_plan(args):
    hub = build_hub(args)
    plan = hub.module_plan(args.name)
    print(f"{plan['module']} {plan['version']}: pack.py {'changed' if plan['code_changed'] else 'unchanged'}; "
          + (f"reviewed by {', '.join(plan['reviewed_by'])}" if plan["reviewed_by"] else
             "needs a review by a policy owner" if plan["needs_review"] else "as installed"))
    _say_other_version(hub, args.name)
    _say_other_publisher(hub, args.name)
    _say_unread(plan.get("unread"))
    for key, what in (("code_says", "what its actions may read and write, and for whom"), ("clashes", "refused: not this module's"), ("handed_over", "handed over"),
                      ("along", "upgraded with it: review it too"), ("code_names", "your code names what is handed over"),
                      ("new", "added, active"),
                      ("remarked", "remarks only: put in force, no approval"),
                      ("changed", "changed, in force with the upgrade"), ("kept", "stays the organization's own; proposed"),
                      ("pending", "already proposed, waiting"), ("removed", "retired: no longer in the module"), ("records", "a record it ships"),
                      ("records_refused", "refused: nobody signs for this version"), ("records_left_out", "left out: somebody may make it by hand"),
                      ("roles", "new group"), ("data_classes", "new scheme"),
                      ("grants_added", "grant added"), ("grants_removed", "grant taken back"), ("standard", "who may do what"), ("asks", "asks to reach"),
                      ("unnamed", "no workflow of it names this action")):
        if key == "changed":
            _say_impact(f"  {what:40} ", hub.upgrade_impact(hub.module_looked_at(args.name), plan[key]))
            continue
        for x in plan[key]:
            print(f"  {what:40} {' '.join(x) if isinstance(x, list) else x}")
    for other, label, notes in plan["held"]:   # in force with this upgrade, or neither is
        _say_impact(f"  changed in the {other} module, with it: ", {label: notes})


def cmd_module_upgrade(args):
    hub = build_hub(args)
    out = hub.upgrade_module(_person(hub, args.as_member), args.name, _alone(hub, args), lock_out=args.lock_out)
    print(f"upgraded {out['module']} to {out['version']}")
    for mid in out["along"]:
        print(f"  and with it {mid} to {hub.module_version(mid)}")
    _say_unread(out.get("unread"))
    print(LIVE_HINT)
    for new, n in (out.get("retyped") or {}).items():
        print(f"  kept as {new}: {n} record(s) of the type it had before")
    _say_changed(out)
    for p in out["proposed"]:
        print(f"  proposed {p['kind']} {p['id']} v{p['version']}: the organization's own stays until another policy owner approves this")


def cmd_module_remove(args):
    hub = build_hub(args)
    who = _person(hub, args.as_member)
    if args.withdraw:
        hub.withdraw_module_removal(who, args.name)
        print(f"withdrew the ask to remove {args.name}")
        return
    if args.approve:
        out = hub.approve_module_removal(who, args.name, _alone(hub, args), lock_out=args.lock_out)
        print(f"removed {out['module']}; its records stay, readable")
        print(LIVE_HINT)
        return
    out = hub.uninstall_module(who, args.name, args.reason or "")
    print(f"asked to remove {out['module']}: {another(out['rule'][0])} approves it (nova module remove {args.name} "
          f"--approve --as <them>)")


def cmd_module_build(args):
    """A module's folder as one file (``nova/module_package.py``). No database, and none of the module's code runs."""
    from . import module_package
    try:
        name, data = module_package.build(args.folder, key=args.key, publisher=args.publisher, source=args.source)
        out = Path(args.out) / name
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
    except module_package.Refused as exc:
        raise SystemExit(f"error: {exc}") from None
    except OSError as exc:
        raise SystemExit(f"error: {exc.filename} cannot be written ({exc.strerror})") from None
    print(f"wrote {out}")
    _say_package(module_package.look(data))
    if not args.key:
        print("It is not signed, so no Nova will take it: sign it with --key <private key file> --publisher <id>.")
        return
    try:
        _say_signer(module_package.read(data).publisher)
    except module_package.Refused as exc:   # built and signed all the same: another Nova may trust the key
        print(f"signed by  {args.publisher}\nThis Nova would not take it: {exc}.")


def _module_file(path: str) -> bytes:
    """The bytes of a module file, no more than are looked at."""
    from . import module_package
    try:
        with open(path, "rb") as fh:
            return fh.read(module_package.MAX_PACKAGE + 1)      # one more than is taken is enough to refuse it
    except OSError as exc:
        raise SystemExit(f"error: {path} cannot be read ({exc.strerror})") from None


def cmd_module_add(args):
    """A module's file into this organization, where it waits to be reviewed and put in force (``Hub.add_module_package``)."""
    from . import module_package
    data = _module_file(args.file)
    hub = build_hub(args)
    me = _person(hub, args.as_member)
    try:
        package = module_package.look(data)
    except module_package.Refused as exc:
        raise SystemExit(f"This Nova does not take it: {exc}.") from None
    _say_package(package)
    out = hub.add_module_package(me, data)
    by, mid = out["publisher"], out["module"]
    print(f"signed by  {by['name']} ({by['id']}), key {by['key']}")
    if out["restored"]:
        print(f"These are the files of {mid} in force here, whose kept copy was lost: they are kept again, and the module runs.")
        return
    print(f"added {mid} {out['version']}: it waits, and nothing of it runs yet.")
    _say_other_version(hub, mid)
    _say_other_publisher(hub, mid)
    verb = "upgrade" if mid in hub.installed_modules() else "install"
    print(f"Next: one policy owner reviews it (nova module plan {mid}, then nova module review {mid} --as <them>), and another "
          f"puts it in force (nova module {verb} {mid} --as <them>). Or take it back: nova module drop {mid} --as <policy owner>")


def cmd_module_drop(args):
    hub = build_hub(args)
    out = hub.drop_module_package(_person(hub, args.as_member), args.name)
    print(f"dropped version {out['version']} of {out['module']}: it waits no more, and what is in force goes on running")


def cmd_module_check(args):
    """What a module file is and whether this Nova would take it: exit 1 when it would not."""
    from . import module_package
    data = _module_file(args.file)
    try:
        _say_package(module_package.look(data))
        package = module_package.read(data)
    except module_package.Refused as exc:
        raise SystemExit(f"This Nova would not take it: {exc}.") from None
    from .pack import GONE_TABLES, declares_gone
    if (code := dict(package.files).get("pack.py")) and (gone := declares_gone(code)):
        raise SystemExit(f"This Nova would not take it: {gone[0]} is no longer read: {GONE_TABLES[gone[0]]}.")
    _say_signer(package.publisher)


def _say_signer(by) -> None:
    print(f"signed by  {by.name} ({by.id}), key {by.key}\nThis Nova would take it.")


def _say_package(package) -> None:
    said = package.manifest
    modules = [packmod.parse_require("", r) for r in said["requires"]]
    needs = [f"core {said['requires_core']} or later", *(f"the module {m}{f' {v} or later' if v else ''}" for m, v in modules),
             *(f"the library {x}" for x in said["libraries"])]
    rows = {"module": f"{said['name']} ({said['module']})", "version": said["version"], "needs": ", ".join(needs),
            "files": f"{said['count']}, {said['size']} bytes, digest {package.digest}",
            "commit": said.get("source", "not said"), "sha256": package.sha256}
    for what, value in rows.items():
        print(f"{what:10} {value}")
    texts = {where: data.decode() for where, data in package.files if where.endswith(".json")}
    brought = [str(remarks.loads(text).get("id")) for where, text in texts.items() if where.startswith("actions/")]
    for aid in packmod.unnamed_actions(brought, [text for where, text in texts.items() if where.startswith(("workflows/", "extends/workflows/"))]):
        print(f"{'look at':10} no workflow in it names the action {aid}, so nothing runs it")


def cmd_tick(args):
    hub = build_hub(args)
    out = hub.engine.tick()
    hub.engine.run_jobs()  # a job still in the queue (no served hub took it) runs now
    late = hub.outbox_tick()
    swept = portal_sweep(hub)
    hub.track.anchor()
    print(f"started {len(out['started'])} scheduled run(s); flagged {len(out['overdue'])} overdue item(s); "
          f"escalated {len(late)} undelivered message(s)"
          + (f"; cleared {sum(swept.values())} spent portal code(s), session(s) and count(s)" if swept else ""))


def cmd_analytics(args):
    """Process analytics for a policy owner: counts and times per workflow and step, never who the work is about."""
    from . import analytics
    hub = build_hub(args)
    rep = analytics.report(hub, _person(hub, args.as_member), days=args.days)
    print(json.dumps(rep, indent=1, default=decimals.jsonable) if args.json else "\n".join(analytics.lines(rep)))


def cmd_workflow_export_bpmn(args):
    """The workflow in force as BPMN 2.0 XML (with a diagram), for Camunda Modeler, bpmn.io and other BPMN tools."""
    from . import bpmn
    hub = build_hub(args)
    wf, _ = hub.workflow(args.id)
    xml = bpmn.export_bpmn(wf)
    if args.out:
        Path(args.out).write_text(xml, encoding="utf-8")
        print(f"wrote {args.id} as BPMN to {args.out}")
    else:
        sys.stdout.write(xml)


def cmd_workflow_import_bpmn(args):
    """A BPMN file exported from Nova as workflow JSON on stdout (what its diagram holds that is not imported
    on stderr); with --propose, proposed as a change for a policy owner who did not write it to approve. A diagram
    from another tool is refused, with the tasks it holds listed by lane. Nothing is installed directly."""
    from . import bpmn
    path = Path(args.file)
    if path.stat().st_size > bpmn.MAX_BYTES:
        raise SystemExit(f"error: {path} is too large for a workflow")
    hub = build_hub(args) if args.propose else None
    try:
        out = bpmn.import_bpmn(path.read_bytes(), hub.pack if hub else None)
    except bpmn.BpmnError as exc:
        raise SystemExit("error: " + "\n".join(exc.problems)) from None  # a refusal is several lines: one each
    if hub is not None:   # over the workflow that is in force: its remarks stay
        try:
            wid = remarks.loads(out.source).get("id")
            out = bpmn.keeping_remarks(out, hub.workflow(wid)[1]["source"])
        except Exception:  # noqa: BLE001 - a new workflow has none to keep
            pass
    for p in out.problems:
        print(f"note: {p}", file=sys.stderr)
    if not args.propose:
        sys.stdout.write(out.source)
        return
    if not args.as_member:
        raise SystemExit("error: --propose needs --as <member>, who proposes it")
    res = hub.propose_workflow(_person(hub, args.as_member), out.source, args.note or f"Imported from {path.name}")
    print(f"proposed {res['workflow_id']} v{res['version']}: a policy owner other than {args.as_member} approves it "
          f"before it is used")


def cmd_openfga_init(args):
    import urllib.request
    from .authz import OpenFGAAuthorizer, model_json
    url = args.url.rstrip("/")
    tok = os.environ.get("OPENFGA_TOKEN")
    headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {tok}"} if tok else {})}

    def post(path, body):
        req = urllib.request.Request(url + path, data=json.dumps(body, default=decimals.jsonable).encode(), method="POST", headers=headers)
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read())

    local = Hub(state_dir(args))
    if not local.pack:
        raise SystemExit("run `nova init` first; the local tuples are copied into the new store")
    name = local.organization.get("id", "organization")
    store = post("/stores", {"name": f"nova-{name}"})
    model = post(f"/stores/{store['id']}/authorization-models", model_json())
    fga = OpenFGAAuthorizer(url, store["id"], model["authorization_model_id"], tok)
    tuples = local.authz.read()
    fga.write(tuples)
    local.db.set_setting("openfga", {"store_id": store["id"], "model_id": model["authorization_model_id"]})
    print(f"OpenFGA store {store['id']} with {len(tuples)} tuples. Set OPENFGA_URL={url} to use it.")


def cmd_keycloak_realm(args):
    from .integrations.keycloak import realm_export
    hub = build_hub(args)
    print(json.dumps(realm_export(hub, args.realm, args.redirect), indent=2, default=decimals.jsonable))


def cmd_contract_export(args):
    """The core's data contract (Avro), and, given an overlay or module, how its types extend the core's."""
    from . import contract, schema
    from .pack import find
    types = []
    if args.overlay or args.module:
        d = find(args.overlay, "organization") if args.overlay else find(args.module, "module")
        types = list(schema.parse_all({f.name: remarks.read(f) for f in definitions.files(d / "types")}).values())
    print(json.dumps(contract.export(types), indent=2, default=decimals.jsonable))


def cmd_mcp(args):
    """A stdio bridge to one of the hub's MCP servers, for clients that start a command: JSON-RPC lines in on stdin,
    POSTed to ``<url>/mcp/<server>`` with the member's token (from an environment variable, never an argument), and
    the replies out on stdout. It keeps nothing but the session id the hub gave it."""
    from . import mcp_bridge
    token = os.environ.get(args.token_env, "")
    if not token:
        raise SystemExit(f"set {args.token_env} to a member's token (nova_...)")
    raise SystemExit(mcp_bridge.run(f"{args.url.rstrip('/')}/mcp/{args.server}", token, sys.stdin, sys.stdout,
                                    ping=args.ping))


def _env_help(argv) -> str:
    """What ``nova --help`` ends with: the environment variables the core's converter and the shipped modules and connectors read
    (``ENV`` in a pack.py, ``nova/hooks.py``). The modules are read only when help is asked for."""
    if not any(a in ("-h", "--help") for a in (sys.argv[1:] if argv is None else argv)):
        return ""
    from . import connectors, hooks
    from . import pack as packmod
    parts = []
    for cid in connectors.shipped():
        try:
            parts.append(packmod.load_module(str(connectors.SHIPPED_DIR / cid)))
        except Exception:  # noqa: BLE001 - help is never refused for a connector that does not load
            continue
    for d in sorted(packmod.MODULES_DIR.iterdir()) if packmod.MODULES_DIR.is_dir() else []:
        try:
            parts.append(packmod.load_module(d.name))
        except Exception:  # noqa: BLE001 - help is never refused for a module that does not load
            continue
    rows = hooks.env_help(parts)
    return "environment a module or the core reads:\n" + "\n".join(f"  {k}  {v}" for k, v in rows.items())


def main(argv=None):
    ap = argparse.ArgumentParser(prog="nova", description="An organization platform where agents are members.",
                                 epilog=_env_help(argv), formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--state", help="state directory (default $NOVA_STATE or ./state)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init", help="set up an organization: one with nothing in it yet, or from an overlay or a seed")
    p.add_argument("--name", help="the organization's name, for one that starts with nothing in it yet: modules, groups and people are "
                                  "added from its own pages")
    p.add_argument("--timezone", metavar="ZONE", help="with --name: its time zone (America/Halifax)")
    p.add_argument("--overlay", help="the overlay to set up, in place of --name: a directory holding one, or the name of an example "
                                     "under overlays/ (with --seed, run this one in place of the seed's own)")
    p.add_argument("--owner", metavar="NAME",
                   help="the first owner's name, for an install without Tapas (under Tapas the first visit by NOVA_TAPAS_OWNER "
                        "makes the first owner): a person who is a policy owner and member admin and holds the organization's "
                        "owner relation, with the agents the overlay sponsors by its first owner")
    p.add_argument("--force", action="store_true",
                   help="replace an existing organization: drops its database and sets its track's anchors aside")
    p.add_argument("--seed", help="start from a seed (`nova seed save`) instead of installing the overlay: its records, "
                                  "files, track and overlay, the track sealed under this hub's secret")
    p.add_argument("--sha256", help="with --seed: start only from the seed with this sha256 (else NOVA_SEED_SHA256); "
                                    "needed for a seed whose overlay holds code")
    p.add_argument("--if-new", action="store_true",
                   help="do nothing if the database already holds an organization (for a container's first start)")
    p.set_defaults(fn=cmd_init)

    p = sub.add_parser("serve", help="serve the web pages and the API")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8200)
    p.add_argument("--dev", action="store_true", help="sign in as any member without a token (local only)")
    p.add_argument("--route-host", action="append", metavar="ADDRESS",
                   help="also listen here, for the routes a module marks side only (a document editor's calls back, on "
                        "the docker bridge, say: 172.17.0.1)")
    p.add_argument("--agents", action="store_true", help="also run the agents in this process, as work appears")
    p.add_argument("--agent-interval", type=float, default=30.0, help="seconds between agent rounds when idle")
    p.add_argument("--selfcheck-interval", type=float, default=3600.0,
                   help="with --agents: seconds between the self-check's read-only checks, written to the log; 0 turns "
                        "it off")
    p.add_argument("--tick-interval", type=float, default=60.0, help="seconds between ticks (scheduled work, overdue items); 0 turns it off")
    p.add_argument("--job-workers", type=int, default=3,
                   help="threads that run block automations outside the requests that make them ready; 0 runs "
                        "each where it becomes ready")
    p.add_argument("--job-delay", type=float, default=0.0,
                   help="with --dev: seconds each job waits before it runs, to watch one go by")
    p.set_defaults(fn=cmd_serve)

    po = sub.add_parser("portal", help="the online booking portal for the people the organization serves"
                        ).add_subparsers(dest="sub", required=True)
    p = po.add_parser("serve", help="serve the portal's pages (a client of Nova, meant to face the internet "
                                    "behind a TLS proxy; no database here)")
    p.add_argument("--hub", default="http://127.0.0.1:8200", help="Nova's private address")
    p.add_argument("--token-file", help="the [portal] member's portal token (or NOVA_PORTAL_TOKEN)")
    p.add_argument("--public-origin", help="the address people use (https://book.example.ca), when behind a proxy; "
                   "default: [portal] public_origin")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8210)
    p.add_argument("--dev", action="store_true", help="show sign-in codes on screen (local only, never real people; "
                   "Nova must be served with --dev too)")
    p.set_defaults(fn=cmd_portal_serve)

    ag = sub.add_parser("agents", help="run agents").add_subparsers(dest="sub", required=True)
    p = ag.add_parser("run", help="let agents work their inboxes")
    p.add_argument("--agent", help="one agent (default: all, in-process)")
    p.add_argument("--url", help="work through Nova's API instead of in-process")
    p.add_argument("--token-file")
    p.add_argument("--once", action="store_true", help="one pass, then stop")
    p.add_argument("--interval", type=float, default=5.0)
    p.set_defaults(fn=cmd_agents_run)

    p = sub.add_parser("token", help="issue an API token (or, with --mcp, an MCP token) for a member")
    p.add_argument("member")
    p.add_argument("--as", dest="as_member", required=True, help="who is issuing it (the member, or an agent's or service's sponsor)")
    p.add_argument("--label")
    p.add_argument("--mcp", metavar="SERVERS", help="an MCP token for these servers (comma separated), not an API token")
    p.add_argument("--portal", action="store_true", help="a portal token: the [portal] service member's, for the "
                   "portal's own process; it opens /api/portal/ and nothing else")
    p.add_argument("--client", help="with --mcp: the client (AI app or program) that will use it")
    p.add_argument("--runs-in", dest="runs_in", default="", help="with --mcp: optional; must match where the policy "
                   "owners attested the client sends what it reads")
    p.set_defaults(fn=cmd_token)

    mb = sub.add_parser("member", help="members: add, groups, sponsors, credentials").add_subparsers(dest="sub",
                                                                                                    required=True)
    p = mb.add_parser("add", help="add a person, agent or service")
    p.add_argument("id")
    p.add_argument("name")
    p.add_argument("--kind", default="person", choices=["person", "agent", "service"])
    p.add_argument("--title")
    p.add_argument("--email")
    p.add_argument("--sponsor", help="the accountable person (agents and services)")
    p.add_argument("--group", action="append", help="a group to be in (repeat)")
    p = mb.add_parser("groups", help="set the groups a member is in (every one, repeated --group; none clears)")
    p.add_argument("id")
    p.add_argument("--group", action="append")
    p = mb.add_parser("approve-groups", help="a second policy owner approves a requested change of groups (or the "
                                             "organization's owner, alone)")
    p.add_argument("id")
    p.add_argument("--alone", metavar="REASON", help="as the organization's owner, approve what you asked for yourself, "
                                                      "giving the reason (kept on the track)")
    p = mb.add_parser("sponsor", help="give an agent or service a new sponsor")
    p.add_argument("id")
    p.add_argument("sponsor")
    p = mb.add_parser("tokens", help="a member's credentials")
    p.add_argument("id")
    p = mb.add_parser("revoke", help="revoke one credential")
    p.add_argument("id")
    p.add_argument("credential")
    p = mb.add_parser("passphrase-link", help="give a person a one-time code to set their passphrase (a member admin; for whoever owns policy "
                                              "or manages members it waits for a second policy owner, unless you name themselves with --as, as "
                                              "whoever runs the server)")
    p.add_argument("id")
    p = mb.add_parser("approve-code", help="a second policy owner approves a setup code that waits (or the organization's owner, alone)")
    p.add_argument("id")
    p.add_argument("--alone", metavar="REASON", help="as the organization's owner, approve what you asked for yourself, "
                                                      "giving the reason (kept on the track)")
    p = mb.add_parser("withdraw-code", help="withdraw a setup code that waits, or decline it")
    p.add_argument("id")
    p = mb.add_parser("list", help="every member, and a warning when only one person manages members")
    p = mb.add_parser("withdraw-groups", help="withdraw a waiting change of groups")
    p.add_argument("id")
    p = mb.add_parser("dependents", help="the agents and services that stop if this person is switched off")
    p.add_argument("id")
    for name, hlp in (("disable", "switch a member off (a member admin, or an agent's sponsor)"),
                      ("ask-disable", "a policy owner asks to switch a member off; a second policy owner approves")):
        p = mb.add_parser(name, help=hlp)
        p.add_argument("id")
        p.add_argument("--reason", required=True)
        p.add_argument("--hand-over", action="append", metavar="AGENT=PERSON",
                       help="give an agent or service they sponsor to a new sponsor (repeat)")
        p.add_argument("--stop", action="append", metavar="AGENT",
                       help="let an agent or service they sponsor stop; its credentials end for good (repeat)")
        p.add_argument("--stop-all", action="store_true", help="let every one not handed over stop")
    p = mb.add_parser("approve-disable", help="a second policy owner approves switching a member off (or the "
                                              "organization's owner, alone)")
    p.add_argument("id")
    p.add_argument("--alone", metavar="REASON", help="as the organization's owner, approve what you asked for yourself, "
                                                      "giving the reason (kept on the track)")
    p = mb.add_parser("withdraw-disable", help="withdraw or decline a request to switch a member off")
    p.add_argument("id")
    p = mb.add_parser("enable", help="switch a member on again (a member admin)")
    p.add_argument("id")
    p = mb.add_parser("profile", help="propose a new version of an agent's profile (a second policy owner approves)")
    p.add_argument("id")
    p.add_argument("--model")
    p.add_argument("--vision-model", help="the model a step carrying a picture is answered by ('' for none)")
    p.add_argument("--reading-model", help="the model a picture is read with first, where the step's skill says how "
                                           "('' for none)")
    p.add_argument("--max-risk", choices=["low", "medium", "high"])
    p.add_argument("--skill", action="append", help="every skill or prompt block it takes (repeat)")
    p.add_argument("--direct-writes", choices=["yes", "no"],
                   help="whether it may change records directly, outside the work it is given (no, unless approved)")
    p.add_argument("--frame", action="append", metavar="NAME@VERSION", help="every Frame of its own, beside those every agent is "
                                                                            "given (repeat)")
    p.add_argument("--no-frames", action="store_true", help="no Frame of its own")
    p.add_argument("--note")
    p = mb.add_parser("approve-profile", help="a policy owner other than its author puts a proposed profile in force")
    p.add_argument("id")
    p.add_argument("version", type=int)
    p.add_argument("--frames-read", action="store_true", help="you have read the text of the Frames it brings (printed without it)")
    p.add_argument("--alone", metavar="REASON", help="as the organization's owner, approve what you asked for yourself, "
                                                      "giving the reason (kept on the track)")
    p = mb.add_parser("withdraw-profile", help="withdraw or decline a proposed profile")
    p.add_argument("id")
    p.add_argument("version", type=int)
    p.add_argument("--reason")
    p = mb.add_parser("profile-versions", help="every version of an agent's profile")
    p.add_argument("id")
    p = mb.add_parser("channel", help="let a service (a delivery connector) deliver on an outbox channel")
    p.add_argument("id")
    p.add_argument("channel")
    p.add_argument("--revoke", action="store_true", help="stop it delivering on the channel")
    for p in mb.choices.values():
        p.add_argument("--as", dest="as_member", required=True)
        p.set_defaults(fn=cmd_member)
    fr = sub.add_parser("frames", help="the Frames agents are given, from the organization's Frames registry").add_subparsers(
        dest="sub", required=True)
    fr.add_parser("list", help="the Frames in force, and a change that waits")
    fr.add_parser("look", help="look at the registry now, and list what Nova may read there")
    p = fr.add_parser("propose", help="propose the Frames every agent is given (a second policy owner approves)")
    p.add_argument("frame", nargs="*", metavar="NAME@VERSION", help="every one of them (none: no Frame for every agent)")
    p.add_argument("--note")
    p = fr.add_parser("approve", help="a policy owner other than its author puts a proposed list in force")
    p.add_argument("version", type=int)
    p.add_argument("--frames-read", action="store_true", help="you have read the text of the Frames it brings (printed without it)")
    p.add_argument("--alone", metavar="REASON", help="as the organization's owner, approve what you asked for yourself, "
                                                      "giving the reason (kept on the track)")
    p = fr.add_parser("withdraw", help="withdraw or decline a proposed list")
    p.add_argument("version", type=int)
    p.add_argument("--reason")
    for p in fr.choices.values():
        p.add_argument("--as", dest="as_member", required=True, help="the member doing this")
        p.set_defaults(fn=cmd_frames)
    p = sub.add_parser("export", help="export every record of a type, or the whole organization, to files (a policy owner)")
    p.add_argument("--as", dest="as_member", required=True, help="the policy owner making the export")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--type", help="every record of this type")
    g.add_argument("--all", action="store_true", help="every record of every type, one file per type")
    p.add_argument("--format", choices=["ndjson", "csv", "ods", "xlsx"], help="csv (the default), ods or xlsx; "
                   "--all takes ndjson (JSON lines, its default) or csv")
    p.add_argument("--out", required=True, help="the file to write (a directory with --all)")
    p.set_defaults(fn=cmd_export)
    p = sub.add_parser("import", help="records from a CSV or NDJSON file, as a mapping says (nothing is written if "
                                      "any row has a problem)")
    p.add_argument("--as", dest="as_member", required=True, help="the person or service importing (not an agent)")
    p.add_argument("--mapping", required=True, help="the mapping (TOML): type, format, match, on_match, group, [set], "
                   "[columns]; see docs/records.md")
    p.add_argument("--file", required=True, help="the data file")
    p.add_argument("--dry-run", action="store_true", help="check every row and say what it would do; write nothing")
    p.add_argument("--confirm", metavar="MARK", help="the mark of the questions a run before this one asked: records that move to another "
                   "space do so only with it")
    p.set_defaults(fn=cmd_import)
    p = sub.add_parser("selfcheck", help="check that this install works, in one line for the log (reads only)")
    p.add_argument("--port", type=int, default=int(os.environ.get("NOVA_PORT") or 8200), help="Nova's port (default 8200)")
    p.set_defaults(fn=cmd_selfcheck)
    p = sub.add_parser("verify", help="verify the track")
    p.set_defaults(fn=cmd_verify, reads_only=True)
    tr = sub.add_parser("track", help="the track itself").add_subparsers(dest="sub", required=True)
    p = tr.add_parser("restored", help="after a restore: record that the events after the backup were lost, and "
                                       "anchor again (a policy owner, with the secret)")
    p.add_argument("--as", dest="as_member", required=True)
    p.add_argument("--note")
    p.set_defaults(fn=cmd_track_restored)
    p = sub.add_parser("backup", help="copy the database, its files and the anchors (not the secret) into a new "
                                      "directory")
    p.add_argument("dest")
    p.set_defaults(fn=cmd_backup)
    p = sub.add_parser("restore", help="put a backup's database back (stop Nova first)")
    p.add_argument("src")
    p.add_argument("--force", action="store_true", help="replace the current database (it is backed up into the "
                                                        "state directory first)")
    p.set_defaults(fn=cmd_restore)
    sd_ = sub.add_parser("seed", help="a hub's whole state saved as data, to start a new hub from").add_subparsers(
        dest="sub", required=True)
    p = sd_.add_parser("save", help="write the database and its files, with a manifest of versions, into a new "
                                    "directory, or with --hdf5 one new file (no secret, no anchors)")
    p.add_argument("dest")
    p.add_argument("--hdf5", action="store_true", help="write one HDF5 file instead of a directory (needs h5py)")
    p.set_defaults(fn=cmd_seed_save)
    p = sd_.add_parser("load", help="put a seed into a new, empty database: its track is sealed under this hub's secret")
    p.add_argument("src")
    p.add_argument("--database", help="the database to load into (default NOVA_DATABASE_NAME); it must be empty")
    p.add_argument("--overlay", help="the overlay to run it on (a directory, or the name of an example) in place of the "
                                     "seed's own; default: the seed's own, else NOVA_OVERLAY, else Nova's own overlay of "
                                     "the same name as the seed's")
    p.add_argument("--sha256", help="load only the seed with this sha256 (`seed save` and `seed check` print it; else "
                                    "NOVA_SEED_SHA256); needed for a seed whose overlay holds code")
    p.add_argument("--owner", help="a person of the seed (member id, or name), a policy owner and member admin, to link "
                                   "a Tapas name to; every other member's Tapas name is cleared and every token and "
                                   "sign-in the seed carried is ended. Without it they all stay as they were")
    p.add_argument("--new-owner", action="store_true",
                   help="make whoever has the Tapas name the owner, as a member of their own, in place of --owner: the seed's "
                        "people are switched off and keep their names on what they did, their open work and the records "
                        "they keep go to the owner, and every token and sign-in the seed carried is ended")
    p.add_argument("--tapas-name", help="the Tapas name --owner links, or --new-owner makes a member (default "
                                        "NOVA_TAPAS_OWNER)")
    p.set_defaults(fn=cmd_seed_load)
    p = sd_.add_parser("check", help="show that a seed is whole (digest, files, counts, the track's chain); needs no "
                                     "database")
    p.add_argument("seed")
    p.set_defaults(fn=cmd_seed_check)
    p = sd_.add_parser("convert", help="a directory seed into an HDF5 file, or back, with the same digest")
    p.add_argument("src")
    p.add_argument("dest")
    p.set_defaults(fn=cmd_seed_convert)
    ow = sub.add_parser("owners", help="policy owners").add_subparsers(dest="sub", required=True)
    p = ow.add_parser("recover", help="the server holder grants policy_owner to a person, when fewer than two "
                                      "active policy owners are left (needs the secret)")
    p.add_argument("--grant", required=True, help="the person to make a policy owner")
    p.add_argument("--reason")
    p.set_defaults(fn=cmd_owners_recover)
    p = ow.add_parser("approve-switch-off", help="the server holder approves a policy owner's request to switch "
                                                 "someone off, when no other policy owner can (needs the secret)")
    p.add_argument("--member", required=True, help="the member a policy owner asked to switch off")
    p.set_defaults(fn=cmd_owners_approve_switch_off)
    p = ow.add_parser("key", help="the server holder gives the organization's key to one person: signed in, they may do what no list lets them. "
                                  "Whoever had it has it no more (needs the secret)")
    p.add_argument("--give", required=True, metavar="MEMBER", help="the person who is to hold it")
    p.set_defaults(fn=cmd_owners_key)

    pk = sub.add_parser("pack", help="the organization pack: its code and settings, under change control"
                        ).add_subparsers(dest="sub", required=True)
    p = pk.add_parser("status", help="which overlay is in force, and whether its folder or a review waiting differs")
    p.set_defaults(fn=cmd_pack_status, reads_only=True)
    p = pk.add_parser("review", help="sign that you reviewed the organization's overlay (`overlay review` names a folder): "
                                     "a second policy owner then upgrades to it")
    p.add_argument("--as", dest="as_member", required=True)
    p.set_defaults(fn=cmd_pack_review)
    p = pk.add_parser("upgrade", help="put the reviewed organization pack into force")
    p.add_argument("--as", dest="as_member", required=True)
    p.add_argument("--alone", metavar="REASON", help="as the organization's owner, put it into force on your own review, "
                                                      "giving the reason (kept on the track)")
    _lock_out_option(p)
    p.set_defaults(fn=cmd_pack_upgrade)
    p = sub.add_parser("upgrade", help="what waits to be put into force (modules, the overlay, its connectors); with --as, all of it "
                                       "together, or not at all")
    p.add_argument("--as", dest="as_member", help="the policy owner putting it into force; without: only listed")
    p.add_argument("--alone", metavar="REASON", help="as the organization's owner, put it into force on your own review, "
                                                      "giving the reason (kept on the track)")
    _lock_out_option(p)
    p.set_defaults(fn=cmd_upgrade)
    ov = sub.add_parser("overlay", help="the installed overlay and its modules: code and settings, under change "
                                        "control").add_subparsers(dest="sub", required=True)
    p = ov.add_parser("status", help="which overlay is in force, and whether its folder or a review waiting differs")
    p.set_defaults(fn=cmd_overlay_status, reads_only=True)
    p = ov.add_parser("convert", help="turn an overlay's, module's or connector's TOML definitions (and their comments) "
                                      "into JSON (and remarks); the TOML is deleted when every file is checked")
    p.add_argument("dir", help="the overlay, module or connector, or a directory of them (modules/)")
    p.add_argument("--dry-run", action="store_true", help="check and report; write nothing")
    p.add_argument("--report", action="store_true", help="list the commented-out keys and what could not be placed")
    p.add_argument("--flat", action="store_true", help="the directory itself holds definitions (the core's base types)")
    p.set_defaults(fn=cmd_overlay_convert)
    p = ov.add_parser("review", help="sign that you reviewed an overlay's files: they are kept in the database, and a "
                                     "second policy owner then upgrades to them")
    p.add_argument("overlay_source", nargs="?", metavar="folder",
                   help="the folder (or an example's name) holding the files; default: the folder the overlay came from when "
                        "it differs from what is in force, else what is in force")
    p.add_argument("--as", dest="as_member", required=True)
    p.set_defaults(fn=cmd_overlay_review)
    p = ov.add_parser("export", help="write the overlay in force (its files as reviewed, not what was changed in the "
                                     "web since) into a new folder that `nova init --overlay` installs")
    p.add_argument("dir", help="a new or empty folder, named as the overlay's folder is")
    p.set_defaults(fn=cmd_overlay_export, reads_only=True)
    p = ov.add_parser("upgrade", help="put the reviewed overlay into force")
    p.add_argument("--as", dest="as_member", required=True)
    p.add_argument("--alone", metavar="REASON", help="as the organization's owner, put it into force on your own review, "
                                                      "giving the reason (kept on the track)")
    _lock_out_option(p)
    p.set_defaults(fn=cmd_overlay_upgrade)
    sc = sub.add_parser("schema", help="JSON Schemas of the definitions").add_subparsers(dest="sub", required=True)
    p = sc.add_parser("export", help="write a JSON Schema for each kind of definition (a file points at one with "
                                     "\"$schema\")")
    p.add_argument("--out", default="docs/schema", help="the directory to write them in (default docs/schema)")
    p.set_defaults(fn=cmd_schema_export)
    mo = sub.add_parser("module", help="modules that add to an organization: list, add, install, upgrade, remove, build, check").add_subparsers(dest="sub",
                                                                                                   required=True)
    p = mo.add_parser("list", help="the modules Nova can install")
    p.set_defaults(fn=cmd_module_list, reads_only=True)
    p = mo.add_parser("add", help="add a module as a signed file (.nova-module): it waits until one policy owner reviews it and "
                                  "another installs it, or upgrades to it")
    p.add_argument("file")
    p.add_argument("--as", dest="as_member", required=True, help="the policy owner adding it")
    p.set_defaults(fn=cmd_module_add)
    p = mo.add_parser("drop", help="take back a module's file that was added and waits")
    p.add_argument("name")
    p.add_argument("--as", dest="as_member", required=True, help="the policy owner dropping it")
    p.set_defaults(fn=cmd_module_drop)
    p = mo.add_parser("install", help="install a module; a policy owner does it, and the track records who")
    p.add_argument("name")
    p.add_argument("--as", dest="as_member", required=True, help="the policy owner installing it")
    p.add_argument("--alone", metavar="REASON", help="as the organization's owner, put it into force on your own review, "
                                                      "giving the reason (kept on the track)")
    _lock_out_option(p)
    p.set_defaults(fn=cmd_module_install)
    p = mo.add_parser("review", help="sign that you reviewed a module on disk (code and definitions): a second policy "
                                     "owner then installs or upgrades it")
    p.add_argument("name")
    p.add_argument("--as", dest="as_member", required=True)
    p.set_defaults(fn=cmd_module_review)
    p = mo.add_parser("plan", help="how the version of a module there is to put in force differs from the one in force")
    p.add_argument("name")
    p.set_defaults(fn=cmd_module_plan, reads_only=True)
    p = mo.add_parser("upgrade", help="put the module's new code and definitions into force; what the organization changed itself stays")
    p.add_argument("name")
    p.add_argument("--as", dest="as_member", required=True)
    p.add_argument("--alone", metavar="REASON", help="as the organization's owner, put it into force on your own review, "
                                                      "giving the reason (kept on the track)")
    _lock_out_option(p)
    p.set_defaults(fn=cmd_module_upgrade)
    p = mo.add_parser("remove", help="ask to retire a module's definitions and take out what it added (records stay); a second policy owner approves")
    p.add_argument("name")
    p.add_argument("--as", dest="as_member", required=True)
    p.add_argument("--reason")
    p.add_argument("--approve", action="store_true", help="a second policy owner approves the ask to remove it")
    p.add_argument("--withdraw", action="store_true", help="take the ask back")
    p.add_argument("--alone", metavar="REASON", help="with --approve, as the organization's owner, approve the removal "
                                                      "you asked for, giving the reason (kept on the track)")
    _lock_out_option(p)
    p.set_defaults(fn=cmd_module_remove)
    p = mo.add_parser("build", help="write a module's folder as one file, <id>-<version>.nova-module, signed with --key; "
                                    "needs no database and runs none of its code")
    p.add_argument("folder")
    p.add_argument("--out", default=".", help="the folder to write it in (default: this one)")
    p.add_argument("--key", metavar="FILE", help="the publisher's RSA private key file; without it the module is not "
                                                 "signed, and no Nova takes it")
    p.add_argument("--publisher", metavar="ID", help="who signs it, as the Novas that trust them know them (nova)")
    p.add_argument("--source", metavar="COMMIT", help="the commit the files are from")
    p.set_defaults(fn=cmd_module_build)
    p = mo.add_parser("check", help="what a module file is, who signed it, what it needs, and whether this Nova would take "
                                    "it; needs no database")
    p.add_argument("file")
    p.set_defaults(fn=cmd_module_check)

    p = sub.add_parser("tick", help="run scheduled workflows and flag overdue work (run it from cron)")
    p.set_defaults(fn=cmd_tick)

    p = sub.add_parser("analytics", help="how work moves: runs, step times, overdue work and the bottleneck, per "
                       "workflow (a policy owner)")
    p.add_argument("--as", dest="as_member", required=True, help="the policy owner reading it")
    p.add_argument("--days", type=int, choices=[7, 30, 90], default=30, help="the period (default 30 days)")
    p.add_argument("--json", action="store_true", help="print JSON, as /api/analytics gives it")
    p.set_defaults(fn=cmd_analytics)

    wk = sub.add_parser("workflow", help="workflows: BPMN export and import").add_subparsers(dest="sub", required=True)
    p = wk.add_parser("export-bpmn", help="print the workflow in force as BPMN 2.0 XML")
    p.add_argument("id")
    p.add_argument("--out", help="write to this file instead of stdout")
    p.set_defaults(fn=cmd_workflow_export_bpmn)
    p = wk.add_parser("import-bpmn", help="read a BPMN file exported from Nova as workflow JSON (stdout), or "
                      "propose it with --propose")
    p.add_argument("file")
    p.add_argument("--propose", action="store_true", help="propose it as a workflow change (never installs it)")
    p.add_argument("--as", dest="as_member", help="the member who proposes it")
    p.add_argument("--note", help="what changes, and why")
    p.set_defaults(fn=cmd_workflow_import_bpmn)

    fg = sub.add_parser("openfga", help="OpenFGA").add_subparsers(dest="sub", required=True)
    p = fg.add_parser("init", help="create a store and model, copy Nova's tuples into it")
    p.add_argument("--url", required=True)
    p.set_defaults(fn=cmd_openfga_init)

    kc = sub.add_parser("keycloak", help="Keycloak").add_subparsers(dest="sub", required=True)
    p = kc.add_parser("realm", help="print a realm import with every member")
    p.add_argument("--realm", default="organization")
    p.add_argument("--redirect", default="http://localhost:8200/*")
    p.set_defaults(fn=cmd_keycloak_realm, reads_only=True)

    ct = sub.add_parser("contract", help="the data contract between the core and its modules and overlays").add_subparsers(
        dest="sub", required=True)
    p = ct.add_parser("export", help="print the core's base types as Avro schemas (and an overlay's or a module's extensions of them)")
    p.add_argument("--overlay", help="an overlay (name or directory)")
    p.add_argument("--module", help="a module (name or directory)")
    p.set_defaults(fn=cmd_contract_export)

    p = sub.add_parser("mcp", help="bridge one of Nova's MCP servers to stdio (for clients that start a command)")
    p.add_argument("server", help="core, organization, or an installed module's id")
    p.add_argument("--url", required=True, help="Nova's address, e.g. https://hub.example.ca")
    p.add_argument("--token-env", default="NOVA_TOKEN", help="the environment variable holding the token")
    p.add_argument("--ping", type=float, default=30.0, help="seconds between pings, to hear of tool changes (0: off)")
    p.set_defaults(fn=cmd_mcp)

    args = ap.parse_args(argv)
    try:
        args.fn(args)
    except SetupError as exc:
        raise SystemExit(f"error: {exc}") from None
    except Shut as exc:
        raise SystemExit(f"{exc}: nobody can use it until that has ended. Try again then") from None
    except LockOutNeeded as exc:   # with the command that does it, as it is to be typed
        again = shlex.join(["nova", *(sys.argv[1:] if argv is None else argv), "--lock-out"])
        raise SystemExit(f"error: {exc}:\n  {again}") from None
    except HubError as exc:
        # a refusal with several problems says each one (a type that does not parse, a form with three bad fields)
        said = [str(x) for x in (getattr(exc, "problems", None) or []) if str(x) != str(exc)]
        raise SystemExit("\n".join([f"error: {exc}", *("  " + x for x in said)])) from None


if __name__ == "__main__":
    main(sys.argv[1:])
