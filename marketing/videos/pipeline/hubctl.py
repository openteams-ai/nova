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
import json
import os
import re
import secrets
import subprocess
import sys
from datetime import datetime, timedelta, timezone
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
                                 *(["--title", t["title"]] if t.get("title") else []),
                                 *(["--type", t["type"]] if t.get("type") else []),
                                 *[x for k, v in (t.get("values") or {}).items() for x in ("--value", f"{k}={v}")]]))
    return out


SAFE = re.compile(r"^(stopped: .*|\d+ file\(s\) in the folder: [^:]*)$")  # a loader's words that name no file


def make_records(h, rows: list[dict]) -> int:
    """The plan's plain records, each made by its member unless a record of its type already has every given value (so a second
    load changes nothing). ``Type:field=X`` values name the one record of that type (the template loader's own rule). Returns how
    many were made; a value that names none or several stops it, in words."""
    import importlib.util
    from nova import schema
    spec = importlib.util.spec_from_file_location("dms_template_load", ROOT / "scripts" / "dms-template-load.py")
    loader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loader)
    made = 0
    for row in rows:
        if h.record_type(row["type"]) is None:
            raise SystemExit(f"loading the records failed: there is no record type {row['type']}")
        try:
            values = loader.values_of(h, [f"{k}={v}" for k, v in row["values"].items()])
        except loader.Stop as e:
            raise SystemExit(f"loading the records failed: {e}") from None
        def same(rec, k, v):
            have = rec.get(k)
            if isinstance(v, dict):
                return bool(have) and schema.ref_of(have) == v["reference"]
            return loader._norm(have) == loader._norm(v)
        if any(all(same(r, k, v) for k, v in values.items()) for r in h.records.search(row["type"], limit=None)):
            continue
        h.create_record(h.member(row["by"]), row["type"], values)
        made += 1
    return made


def make_sbir_spaces(h, plan: dict) -> None:
    """The spaces the plan loads into that the organization's settings name for its SBIR work are made first, by whoever would make them for the
    loader and as the module makes them with a first month: limited to the SBIR groups. The month's work goes in no space that everybody may see."""
    sbir = next((m.module for m in h.pack.modules if m.id == "sbir"), None)
    if sbir is None:
        return
    cfg = sbir.lib.config.settings(h)
    for kind, by in (("documents", "approver"), ("template", "release_by")):
        row = plan.get(kind) or {}
        for which in ("space", "templates_space"):
            if row.get("space") == cfg[which]:
                sbir.lib.pages.ensure_space(h, h.member(row[by]), cfg, which=which)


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


def _lead(h) -> dict:
    """The SBIR lead the directions added. The first owner is in every group from the start, so they are it only where nobody else is."""
    held = [m for m in h.members("person") if "sbir-lead" in (m.get("roles") or [])]
    return next((m for m in held if not h.is_organization_owner(m)), None) or held[0]


def _words(mid: str) -> str:
    """Words for this recording only: long enough, varied, and holding no one's member id."""
    while True:
        words = "-".join(secrets.token_urlsafe(6) for _ in range(3))
        if len(set(words)) >= 8 and mid.lower() not in words.lower():
            return words


def set_passphrase(h, mid: str, words: str) -> None:
    """A setup code for `mid`, issued as the server holder (an installer actor: it works for a person in a group the
    owner doesn't reach), redeemed with `words`, and the notice that tells `mid` of the code read: nothing of it is on screen when they sign
    in. One unit of work in `atomic`, which runs it again when the database loses the transaction for a reason that goes away (the words are
    made by the caller, outside it, so a rerun is safe). The web server's callers retry; hubctl has none."""
    holder = {"id": f"cli:{mid}", "kind": "installer", "name": f"{mid} (command line)"}

    def put_in():
        h.redeem_setup_code(mid, h.issue_setup_code(holder, mid)["code"], words)
        for notice in h.account_notices(mid):
            h.engine.acknowledge(h.member(mid), notice["id"])
    h.db.atomic(put_in)


def acknowledge(h, member: dict, item_id: str) -> None:
    """One notice acknowledged, as one unit of work in `atomic` (retried when the database loses the transaction)."""
    h.db.atomic(lambda: h.engine.acknowledge(member, item_id))


def _due_soon(h, run) -> int:
    """Open work in ``run`` due before 14 days from now is due then: a recording made after the solicitation's close
    would show it overdue in red."""
    soon = (datetime.now(timezone.utc) + timedelta(days=14)).strftime("%Y-%m-%dT%H:%M:%SZ")
    q = {"run_id": run["id"], "status": {"$in": ["open", "claimed"]}, "due_at": {"$ne": None, "$lt": soon}}
    n = h.db.items.count(q) if hasattr(h.db.items, "count") else len(list(h.db.items.find(q)))
    h.db.atomic(lambda: h.db.items.update(q, {"$set": {"due_at": soon}}, many=True))
    return n


def assign_topics(h, key: str, picks: list[str]) -> None:
    """The lead's pick in each topic's Assignee drop-down of the batch's Word file, saved as the office editor saves it (the
    file's bytes change; nothing else). ``picks``: ``topic=member``, the topic by its number or its place in the table (1 is the first)."""
    found = h.find_key(None, key)
    rtype, rid = found["ref"].split("/", 1)
    att = h.records.read(rtype, rid)["file"]
    lib = next(m.module for m in h.pack.modules if m.id == "dms").lib
    tables = next(m.module for m in h.pack.modules if m.id == "sbir").lib.tables  # the SBIR module's own: it writes the table and reads the picks back
    data = h.db.get_file(att["blob"])[0]
    ids = [f["tag"].split(":", 1)[1] for f in tables.fields(lib, data) if f["tag"].startswith("assignee:")]
    if not ids:
        raise SystemExit(f"{key}'s document has no Assignee drop-down yet: the topics are not there to assign (is the review kept?)")
    lead = _lead(h)
    for who in picks:
        topic, _, member = who.partition("=")
        tag = next((x for x in ids if x == topic or x.endswith("/" + topic)),
                   ids[int(topic) - 1] if topic.isdigit() and 0 < int(topic) <= len(ids) else None)
        if tag is None:
            raise SystemExit(f"{key} has no topic {topic!r}")
        data = tables.choose(lib, data, "assignee:" + tag, member)
    new = h.add_file(lead, rtype, data, att["name"], lib.word_write.DOCX)
    h.db.atomic(h.update_record, lead, found["ref"], {"file": new})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", required=True)
    ap.add_argument("cmd", choices=["owner", "ack", "record", "models", "standin", "assign", "finish", "take", "propose", "people", "passphrases", "settings", "retry", "export", "clock", "load", "drop"])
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
        if plan.get("records"):
            make_records(h, plan["records"])
            ran.append("records")
        make_sbir_spaces(h, plan)
        for kind, argv in load_commands(plan):
            ok, said = run_loader(kind, argv, env)
            if not ok:
                raise SystemExit(said)
            ran.append(kind)
        print(json.dumps({"loaded": ran}))
    elif a.cmd == "people":
        # The owner adds each person (Hub.add_member) with their groups, approves a held-back group (the owner's own
        # approval), and each person's Appearance is set as the settings page saves it (Hub.set_preferences, their own).
        want = json.load(sys.stdin)
        owner = h.member(_owner_id(h))
        added, themed = [], []
        for p in want["people"]:
            if not h.db.members.exists({"_id": p["id"]}):
                h.db.atomic(h.add_member, owner, {"id": p["id"], "kind": "person", "name": p["name"],
                                                  "roles": p["groups"]})
                added.append(p["id"])
            elif set(p["groups"]) - set(h.member(p["id"])["roles"]):  # a standing install, and the directions now give more
                h.db.atomic(h.set_roles, owner, p["id"], sorted({*h.member(p["id"])["roles"], *p["groups"]}))
                added.append(p["id"])
            if h.role_request(p["id"]):  # a held-back group: asked, not yet given
                h.db.atomic(h.approve_roles, owner, p["id"], alone="the recording's owner adds its own people")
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
        # this server, so that is legitimate; it works for a person in a group the owner doesn't reach, and the notice
        # that tells them of the code is read at once (``set_passphrase``), so none is on screen.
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
    elif a.cmd == "standin":
        # A rehearsal's agents answer with the stand-in (nothing reaches Ollama or a hosted model): an overlay that pins
        # an agent's model has it set aside here, in this scratch database only.
        done = []
        for m in h.members():
            prof = m.get("profile") or {}
            if m.get("kind") == "agent" and prof.get("model") and not str(prof["model"]).startswith("standin"):
                h.db.atomic(lambda: h.db.members.set(m["id"], {"profile": {**prof, "model": "standin"}}))
                done.append(m["id"])
        print(json.dumps({"standin": done}))
    elif a.cmd == "assign":
        # args: batch key, then topic=member pairs. The lead's pick in each topic's Assignee drop-down of the batch's Word
        # file, saved as the office editor saves it (the file's bytes change; nothing else).
        assign_topics(h, a.args[0], a.args[1:])
        print(json.dumps({"assigned": a.args[1:]}))
    elif a.cmd == "finish":
        # args: the submission's key, its SME, the manager. What a person does when the analyst agent left gaps: every field
        # still to fill is written (in the package's documents, as the fill dialog's action does), and, if the submission is
        # still with the SME, they send it to management, choosing the manager. Nothing is done twice.
        key, sme, manager = a.args
        found = h.find_key(None, key)
        ref = found["ref"]
        lib = next(m for m in h.pack.modules if m.id == "dms").module.lib.package_fields
        who = h.member(sme)
        wf = "sbir-submission"
        run = next(r for r in h.engine.runs(record=ref, limit=50) if r["workflow_id"] == wf and r["status"] == "running")
        filled = 0
        for words in ("Stated in the company's released documents (invented).", "1", h.engine.now().date().isoformat()):   # a workbook's cell may take only a number, or a day
            left = {f["key"]: words for d in lib.unfilled_fields(h, ref) for f in d["fields"]}
            if left:   # as the fill dialog's action writes them: in the submission's run (a document's "fields still to fill" is the workflow's to change)
                lib.fill_package(h, who, ref, left, mark=False, said="Filled by the SME", run_id=run["id"])
            filled = filled or len(left)
        item = h.db.items.find_one({"run_id": run["id"], "step_id": "finish", "kind": {"$ne": "notice"},
                                    "status": {"$in": ["open", "claimed"]}}, sort="n")
        if item:
            h.engine.complete(who, item["id"], {"outcome": "to-management"}, assign={f"{wf}/manage": manager})
        _due_soon(h, run)
        print(json.dumps({"filled": filled, "sent": bool(item)}))
    elif a.cmd == "take":
        # args: the submission's key, its SME. When the analyst agent hands its fill to people (it found the documents
        # contradicting each other), the fill task waits with the SME. The SME takes it over: the chunk it was on is
        # answered "cannot say" (every tag, value empty), as the fill form takes it, and every other field still to fill
        # is marked {REQUIRES INPUT} for a person, by the SME, in the submission's run. The run's next fill finds nothing
        # left, so one pass of the agents (the directions' next step) takes the submission on to "With the SME".
        # Nothing is done when no fill waits with the SME.
        key, sme = a.args
        ref = h.find_key(None, key)["ref"]
        lib = next(m for m in h.pack.modules if m.id == "dms").module.lib.package_fields
        who = h.member(sme)
        wf = "sbir-submission"
        run = next(r for r in h.engine.runs(record=ref, limit=50) if r["workflow_id"] == wf and r["status"] == "running")
        item = h.db.items.find_one({"run_id": run["id"], "step_id": "fill", "kind": "task", "assignee": sme,
                                    "status": {"$in": ["open", "claimed"]}})
        chunk = item and lib.next_to_fill(h, ref)
        marked = 0
        if chunk:
            answer = {"fields": [f"{f['key']} |" for f in chunk["fields"]],
                      "gaps": "Taken over by the SME: the documents disagree, so these are left for a person."}
            h.db.atomic(lambda: h.engine.complete(who, item["id"], answer))
            rest = {f["key"] for d in lib.unfilled_fields(h, ref) for f in d["fields"]}
            if rest:
                marked = lib.fill_package(h, who, ref, {}, mark=rest, said="Marked for a person by the SME",
                                          run_id=run["id"])["marked"]
        print(json.dumps({"taken": bool(chunk), "marked": marked}))
    elif a.cmd == "propose":
        # args: the member, then a JSON object {kind, id, ops, note}: the chat's propose_change on the setup server
        from nova import mcp_setup
        who = h.member(a.args[0])
        ask = json.loads(a.args[1])
        patch = ask.pop("patch", None) or (json.loads(ask.pop("patch_json")) if ask.get("patch_json") else None)
        if patch:   # the chat gives the whole definition as text: the one in force, with this patch (states added, edges set or added)
            from nova import remarks
            cur = mcp_setup.run(h, who, "setup_read", {"kind": ask["kind"], "id": ask["id"]})["text"]
            doc = remarks.raw(cur)
            doc["state"] = [*doc["state"], *patch.get("states", [])]
            for e in doc["edge"]:
                e.update(patch.get("edges", {}).get(e["id"], {}))
            doc["edge"] = [*doc["edge"], *patch.get("add_edges", [])]
            ask["text"] = remarks.dumps(doc)
        try:
            got = mcp_setup.run(h, who, "setup_propose", ask)
        except Exception as e:  # noqa: BLE001 - the setup server's own words say what is wrong with the change
            raise SystemExit(f"{e}: {getattr(e, 'problems', '')}") from None
        print(json.dumps({"version": got["version"], "link": got["link"]}))
    elif a.cmd == "settings":
        # One JSON argument: {"sbir": {"agencies": ["DOD"]}}. Each table is merged over the overlay's own
        # (organization_local, as a policy owner's change is kept), and an Agency record is made for each agency code listed
        # that the organization has none of (the demo made DOE, NSF and NASA; the export's topic is the Navy's).
        want = json.loads(a.args[0])
        base = h.db.get_setting("organization", {}) or {}
        local = h.db.get_setting("organization_local", {}) or {}
        for k, v in want.items():
            local[k] = {**(base.get(k) or {}), **(local.get(k) or {}), **v}
        h.db.set_setting("organization_local", local)
        made = []
        sb = want.get("sbir") or {}
        if sb.get("agencies") and h.record_type("Agency"):
            have = {str(x.get("identifier") or "").upper() for x in h.records.search("Agency", limit=None)}
            lead = _lead(h)
            for code in sb["agencies"]:
                if code.upper() not in have:
                    names = {"DOD": "Department of Defense"}
                    h.create_record(lead, "Agency", {"name": names.get(code.upper(), code), "identifier": code, "responsible": lead["id"]})
                    made.append(code)
        print(json.dumps({"settings": sorted(want), "agencies_made": made}))
    elif a.cmd == "export":
        # args: the batch's key, the file. The lead's export (the file SBIR.gov's topic search downloads) put on the batch's Export
        # field, as the lead's attach would: the record page has no box for that field, so it is made here, off camera.
        key, path = a.args
        found = h.find_key(None, key)
        rtype, rid = found["ref"].split("/", 1)
        rec = h.records.read(rtype, rid)
        lead = h.member(rec["keeper"])
        name = os.path.basename(path)
        att = h.add_file(lead, rtype, open(path, "rb").read(), name, "text/csv")
        h.db.atomic(h.update_record, lead, found["ref"], {**rec, "export": att})
        print(json.dumps({"exported": name}))
    elif a.cmd == "retry":
        if a.args == ["pages"]:  # the reading of watched pages alone: due at the next tick, not 15 minutes after the last
            h.db.set_setting("tick_last", {k: v for k, v in (h.db.get_setting("tick_last", {}) or {}).items() if k != "dms:watch-pages"})
            print(json.dumps({"retry": ["pages"]}))
            return
        # The wait the clock keeps after a read of the feed fails (minutes, in a real month) is over: the next tick asks again.
        state = h.db.get_setting("sbir_collect", {}) or {}
        h.db.set_setting("sbir_collect", {k: {x: y for x, y in v.items() if x != "until"} if isinstance(v, dict) else v
                                          for k, v in state.items()})
        last = h.db.get_setting("tick_last", {}) or {}   # and the collection's own interval (the clock asks once in so many seconds)
        h.db.set_setting("tick_last", {k: v for k, v in last.items() if "sbir" not in k})
        print(json.dumps({"retry": sorted(state)}))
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
