"""The few things a recording asks of its own scratch hub, run with the project's Python (.venv), which has the
product's runtime (pymongo); the video tooling never imports the product into its own venv.

    .venv/bin/python marketing/videos/pipeline/hubctl.py --state DIR owner
    .venv/bin/python marketing/videos/pipeline/hubctl.py --state DIR ack omar kayla
    .venv/bin/python marketing/videos/pipeline/hubctl.py --state DIR record CMP-3
    .venv/bin/python marketing/videos/pipeline/hubctl.py --state DIR theme light
    .venv/bin/python marketing/videos/pipeline/hubctl.py --state DIR clock
    .venv/bin/python marketing/videos/pipeline/hubctl.py --state DIR drop

Each prints one JSON value. The database is the one NOVA_DATABASE_NAME names, which the build sets to the
video's own scratch database (scratch_video_<slug>, a rehearsal's scratch_rehearse_<slug>, or a test's
scratch_pipe_*); every command refuses any other name.
"""
import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))


def hub(state: str):
    from nova.hub import Hub
    return Hub(Path(state))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", required=True)
    ap.add_argument("cmd", choices=["owner", "ack", "record", "models", "theme", "clock", "drop"])
    ap.add_argument("args", nargs="*")
    a = ap.parse_args()
    name = os.environ.get("NOVA_DATABASE_NAME", "")
    if not name.startswith(("scratch_video_", "scratch_rehearse_", "scratch_pipe_")):
        raise SystemExit(f"refusing: {name!r} is not a video scratch database (scratch_video_*, scratch_rehearse_*, "
                         "scratch_pipe_*)")
    if a.cmd == "drop":
        from nova.db import open_database
        store = open_database()
        try:
            store.drop_database()
        finally:
            store.close()
        print(json.dumps({"dropped": name}))
        return
    h = hub(a.state)
    if a.cmd == "owner":
        # Who sets the demo's passphrases from the command line: a policy owner (or member admin) of the organization.
        for m in h.members("person"):
            if m["status"] == "active" and (h.is_policy_owner(m) or h.can(m, "member_admin", "organization:main")):
                print(json.dumps(m["id"]))
                return
        raise SystemExit("no active policy owner or member admin to set the demo's passphrases")
    elif a.cmd == "ack":
        # The demo's notices from before the recording (its seed work): acknowledged, as a person clearing their
        # inbox would, so a notice that appears on screen is one the recorded work made.
        done = 0
        for mid in a.args:
            m = h.member(mid)
            for item in h.engine.inbox(m):
                if item["kind"] == "notice" and item["status"] in ("open", "claimed"):
                    h.engine.acknowledge(m, item["id"])
                    done += 1
        print(json.dumps({"acknowledged": done}))
    elif a.cmd == "models":
        # The model each agent answers with: the build refuses to record an agent scene with a stand-in.
        print(json.dumps({m["id"]: (m.get("profile") or {}).get("model") for m in h.members()
                          if m.get("kind") == "agent"}))
    elif a.cmd == "theme":
        # Each person's Appearance (their own setting, Hub.set_preferences, as the settings page saves it), so the pages
        # and Collabora are drawn light or dark whatever the machine prefers: the members that are people, by id.
        if len(a.args) != 1 or a.args[0] not in h.PREFERENCES["theme"]:
            raise SystemExit(f"theme: one of {', '.join(h.PREFERENCES['theme'])}")
        done = []
        for m in h.members("person"):
            if m["status"] == "active":
                h.set_preferences(h.member(m["id"]), {"theme": a.args[0]})
                done.append(m["id"])
        print(json.dumps(done))
    elif a.cmd == "clock":
        # The organization's clock and each schedule against it: why a tick started nothing (a schedule fires once in
        # its slot, a day for a daily one, at or after its time on the organization's wall clock).
        from nova.engine import _slot
        now = h.engine.now()
        last = h.db.get_setting("schedule_last", {}) or {}
        rows = []
        for w in h.workflows():
            wf = w["workflow"]
            if wf.schedule:
                slot = _slot(wf.schedule, now)
                rows.append({"workflow": wf.id, "schedule": wf.schedule, "due": bool(slot),
                             "fired": bool(slot) and last.get(wf.id) == slot, "last": last.get(wf.id)})
        print(json.dumps({"zone": str(h.engine.zone()), "now": now.strftime("%Y-%m-%d %H:%M"), "schedules": rows}))
    elif a.cmd == "record":
        found = h.find_key(None, a.args[0])
        if not found or "ref" not in found:
            print(json.dumps(None))
            return
        rtype, rid = found["ref"].split("/", 1)
        rec = h.records.read(rtype, rid)
        print(json.dumps({"ref": found["ref"], "key": found["key"], "record": rec}, default=str))


if __name__ == "__main__":
    main()
