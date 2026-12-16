"""The few things a recording asks of its own scratch hub, run with the project's Python (.venv), which has the
product's runtime (pymongo); the video tooling never imports the product into its own venv.

    .venv/bin/python marketing/videos/pipeline/hubctl.py --state DIR owner
    .venv/bin/python marketing/videos/pipeline/hubctl.py --state DIR ack omar kayla
    .venv/bin/python marketing/videos/pipeline/hubctl.py --state DIR record CMP-3
    .venv/bin/python marketing/videos/pipeline/hubctl.py --state DIR clock
    .venv/bin/python marketing/videos/pipeline/hubctl.py --state DIR load '{"documents": {...}, "template": {...}}'
    .venv/bin/python marketing/videos/pipeline/hubctl.py --state DIR people < people.json   # {"people": [...], "theme": ...}: each one's Appearance
    .venv/bin/python marketing/videos/pipeline/hubctl.py --state DIR passphrases ana priya   # {"words": {id: words}}
    .venv/bin/python marketing/videos/pipeline/hubctl.py --state DIR drop

Each prints one JSON value. The database is the one NOVA_DATABASE_NAME names, which the build sets to the
video's own scratch database (scratch_video_<slug>, a rehearsal's scratch_rehearse_<slug>, or a test's
scratch_pipe_*); every command refuses any other name.
"""
import argparse
import inspect
import json
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))


def hub(state: str):
    from nova.hub import Hub
    return Hub(Path(state))


def load_commands(plan: dict) -> list[tuple[str, list[str]]]:
    """The loaders' command lines for a plan (loading.plan): documents first, then the template."""
    out = []
    if d := plan.get("documents"):
        out.append(("documents", ["scripts/laptop-dms-load.py", d["path"], "--keeper", d["keeper"], "--approver",
                                  d["approver"], "--no-warm", *(["--space", d["space"]] if d.get("space") else [])]))
    if t := plan.get("template"):
        out.append(("template", ["scripts/dms-template-load.py", t["path"], "--starter", t["starter"], "--release-by",
                                 t["release_by"], *(["--space", t["space"]] if t.get("space") else []),
                                 *(["--title", t["title"]] if t.get("title") else [])]))
    return out


SAFE = re.compile(r"^(stopped: .*|\d+ file\(s\) in the folder: [^:]*)$")  # a loader's words that name no file


def run_loader(kind: str, argv: list[str], env: dict) -> tuple[bool, str]:
    """Run one loader. (ok, what may be shown): on a failure only its kind, its exit status and the loader's own lines
    that name no file (its `stopped:` line, its counts), never its raw output, which can carry real file names."""
    p = subprocess.run([sys.executable, *argv], cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       text=True)
    if not p.returncode:
        return True, ""
    safe = [line.strip() for line in p.stdout.splitlines() if SAFE.match(line.strip())]
    return False, f"loading the {kind} failed (exit status {p.returncode})" + "".join(f"\n  {line}" for line in safe[-3:])


def _owner_id(h) -> str:
    for m in h.members("person"):
        if m["status"] == "active" and h.is_policy_owner(m) and h.can(m, "member_admin", "organization:main"):
            return m["id"]
    raise SystemExit("no active owner (a policy owner and member admin) to add people")


def _words(mid: str) -> str:
    """Words for this recording only: long enough, varied, and holding no one's member id."""
    while True:
        words = "-".join(secrets.token_urlsafe(6) for _ in range(3))
        if len(set(words)) >= 8 and mid.lower() not in words.lower():
            return words


def set_passphrase(h, mid: str, words: str) -> None:
    """A setup code for `mid`, issued as the server holder (an installer actor: it works for a person in a group the
    owner doesn't reach and sends no "issued by ..." notice), redeemed with `words`. One unit of work in `atomic`, which
    runs it again when the database loses the transaction for a reason that goes away (the words are made by the caller,
    outside it, so a rerun is safe). The web server's callers retry; hubctl has none."""
    holder = {"id": f"cli:{mid}", "kind": "installer", "name": f"{mid} (command line)"}
    h.db.atomic(lambda: h.redeem_setup_code(mid, h.issue_setup_code(holder, mid)["code"], words))


def acknowledge(h, member: dict, item_id: str) -> None:
    """One notice acknowledged, as one unit of work in `atomic` (retried when the database loses the transaction)."""
    h.db.atomic(lambda: h.engine.acknowledge(member, item_id))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", required=True)
    ap.add_argument("cmd", choices=["owner", "ack", "record", "models", "people", "passphrases", "clock", "load", "drop"])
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
        # The organization's first owner (a policy owner or member admin): the build checks it against the directions' [org] owner id.
        for m in h.members("person"):
            if m["status"] == "active" and (h.is_policy_owner(m) or h.can(m, "member_admin", "organization:main")):
                print(json.dumps(m["id"]))
                return
        raise SystemExit("no active policy owner or member admin in the organization")
    elif a.cmd == "ack":
        # The demo's notices from before the recording (its seed work): acknowledged, as a person clearing their
        # inbox would, so a notice that appears on screen is one the recorded work made.
        done = 0
        for mid in a.args:
            m = h.member(mid)
            for item in h.engine.inbox(m):
                if item["kind"] == "notice" and item["status"] in ("open", "claimed"):
                    acknowledge(h, m, item["id"])
                    done += 1
        print(json.dumps({"acknowledged": done}))
    elif a.cmd == "load":
        # The local documents and the template the directions' [load] names (pipeline/loading.py plan(): paths already
        # resolved): the two generic loaders in scripts/, run against this hub; each is idempotent.
        plan = json.loads(a.args[0]) if a.args else {}
        env = {**os.environ, "NOVA_STATE": a.state}
        ran = []
        for kind, argv in load_commands(plan):
            ok, said = run_loader(kind, argv, env)
            if not ok:
                raise SystemExit(said)
            ran.append(kind)
        print(json.dumps({"loaded": ran}))
    elif a.cmd == "people":
        # The owner adds each person (Hub.add_member) with their groups, approves a held-back group (the owner's own
        # approval), and each person's Appearance is set as the settings page saves it (Hub.set_preferences, their own).
        from nova.hub import Denied
        want = json.load(sys.stdin)
        owner = h.member(_owner_id(h))
        added, themed = [], []
        for p in want["people"]:
            if not h.db.members.exists({"_id": p["id"]}):
                h.db.atomic(h.add_member, owner, {"id": p["id"], "kind": "person", "name": p["name"],
                                                  "roles": p["groups"]})
                added.append(p["id"])
            if h.role_request(p["id"]):  # a held-back group: asked, not yet given
                try:
                    if "alone" in inspect.signature(h.approve_roles).parameters:  # #121 Phase 2
                        h.db.atomic(h.approve_roles, owner, p["id"], alone="the recording's owner adds its own people")
                    else:
                        h.db.atomic(h.approve_roles, owner, p["id"])
                except Denied as e:
                    raise RuntimeError(f"{p['id']}'s held-back groups need the owner's approval alone (#121), which "
                                       f"Nova does not give yet: {e}") from None
            if p.get("theme"):
                h.db.atomic(h.set_preferences, h.member(p["id"]), {"theme": p["theme"]})
                themed.append(p["id"])
        if want.get("theme"):  # everyone else who is active (the owner, seeded people) takes the directions' theme
            for m in h.members("person"):
                if m["status"] == "active" and m["id"] not in themed:
                    h.db.atomic(h.set_preferences, h.member(m["id"]), {"theme": want["theme"]})
                    themed.append(m["id"])
        print(json.dumps({"added": added, "themed": themed}))
    elif a.cmd == "passphrases":
        # A setup code for each member, redeemed at once: the words are made here and printed on this command's stdout,
        # which the build reads from a pipe. Never argv, the environment, a file or stderr. The code is issued as the
        # server holder does it (`nova member passphrase-link <id> --as <id>`): an installer actor. The build holds
        # this server, so that is legitimate; it works for a person in a group the owner doesn't reach, and sends no
        # "setup code issued by ..." notice that would name the owner on screen.
        words = {}
        for mid in a.args:
            w = _words(mid)
            set_passphrase(h, mid, w)
            words[mid] = w
        print(json.dumps({"words": words}))
    elif a.cmd == "models":
        # The model each agent answers with: the build refuses to record an agent scene with a stand-in.
        print(json.dumps({m["id"]: (m.get("profile") or {}).get("model") for m in h.members()
                          if m.get("kind") == "agent"}))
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
