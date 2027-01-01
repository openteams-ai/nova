"""The code of the test connector: one of each hook table the loader reads, each doing a small real thing, so the core's
ticks and event labels are walked over a connector (tests/test_connectors.py, tests/test_module_brings.py). Invented, and
neutral.

The beacon is read from somewhere outside Nova. In a test there is no outside: a test keeps the signals "sent" in the
setting ``beacon_stand_in``, and the sync (a tick) turns each into a BeaconSignal, written as the sync."""


KEPT = "beacon_stand_in"   # the signals sent and not synced yet, in a setting of their own
ACTOR = {"id": "tick:beacon.sync", "kind": "automation", "name": "Beacon", "status": "active"}


def _ping(engine, run, step, params, actor):
    return {"said": lib.helper.shout("ping")}   # noqa: F821


def _provide(engine, run, step, member):
    return "beacon says hello"


def _guard(values, ctx, hub=None):
    return []


def _standin(ctx):
    return {}


# ----------------------------------------------------------------------------------------------- the sync (a tick)
def sync(hub, now=None) -> list[str]:
    """Each signal sent, made a BeaconSignal as the sync (``tick:beacon.sync``); the references made."""
    waiting = hub.db.get_setting(KEPT) or []
    if not waiting:
        return []
    made = [hub.create_record(ACTOR, "BeaconSignal", {"name": s["name"], "strength": s["strength"]}) for s in waiting]
    hub.db.set_setting(KEPT, [])
    refs = [f"BeaconSignal/{r['id']}" for r in made]
    hub.track.append(ACTOR, "beacon.synced", "connector:beacon", data={"made": len(refs)})
    return refs


def _sync(hub, now):
    sync(hub, now)


ACTIONS = {"beacon.ping": _ping}
PROVIDERS = {"beacon-signals": _provide}
GUARDS = {"beacon-note": _guard}
STANDINS = {"beacon-note": _standin}
OUTSIDE = {"beacon-signals": "what the beacon sent, written by whoever runs it"}
UNREAD = {}
TICKS = {"beacon.sync": {"every": 60, "run": _sync, "name": "Beacon sync"}}
