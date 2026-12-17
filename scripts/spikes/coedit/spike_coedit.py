"""#193 P0 spike: can an agent join a live Collabora session and edit it as tracked changes, and whose save is it?

Run (test Mongo and the test Collabora up; see notes.md):
    PYTHONPATH=tests:scripts/spikes/coedit .venv/bin/python -m pytest -p conftest -x -s scripts/spikes/coedit/spike_coedit.py -k <name>
It is not collected by the normal test run (the name is not test_*.py)."""
import json
import urllib.parse
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from conftest import M, snapshot_onto, make_doc  # noqa: E402
from builders import dms as dms_data  # noqa: E402
from nova import office_write  # noqa: E402
from nova.integrations import collabora as cool  # noqa: E402
from nova.integrations.wopi import Wopi  # noqa: E402

import harness as H  # noqa: E402

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
OLD, NEW = "approve each request within two days", "approve each request the same day"
TEXT = f"Visitors sign in at the front desk. The duty manager will {OLD}. Badges are returned on leaving."
AGENT, PERSON = "scribe-agent", "rana"


@pytest.fixture
def stage(hub):
    def build(hub):
        hub.approve_module_code(M(hub, "amara"), "dms")
        hub.install_module(M(hub, "rana"), "dms")
        dms_data.build(hub)
        rana = M(hub, "rana")
        att = hub.add_file(rana, "Document", office_write.docx("Visitors", [("h1", "Visitors"), ("p", TEXT)]), "Visitors.docx", DOCX)
        rec = make_doc(hub, rana, {"title": "Visitors", "number": "SOP-021", "status": "draft", "file": att})
        return f"Document/{rec['id']}", att["blob"]
    ref, blob = snapshot_onto(hub, "coedit:docs", build, modules=["dms"])
    # What P1 must settle (see notes.md): an agent has no direct writes and is not on a draft's edit list. The spike lets
    # this one through the two checks so that the transport can be measured; nothing else is relaxed.
    from nova.hub import member_ref
    hub.authz.write([("group:document-author", "member", member_ref(AGENT))])  # the author group's Edit grant
    hub.writes_directly = lambda m: True
    real = hub.edit_by_refusal
    hub.edit_by_refusal = lambda m, rt, ref, rec: None if m["id"] == AGENT else real(m, rt, ref, rec)
    w = Wopi(hub, cool.Collabora(H.CODE_URL, f"http://{H.BRIDGE}:{H.free_port()}"))
    host = H.WopiHost(w, ref, blob, port=int(w.cool.wopi_base.rsplit(":", 1)[1]))
    yield hub, w, host, ref, blob
    host.stop()


def test_what_an_agent_needs_to_edit(stage):
    hub, w, host, ref, blob = stage
    a, rec = M(hub, AGENT), hub.read_record(M(hub, PERSON), ref)
    print("may_write", hub.may_write(a, "Document"), "allowed", hub.allowed(a, "edit", ("type", "Document")),
          "direct", hub.writes_directly(a), "refusal", w.edit_by_refusal(a, rec))
    print("office field", w._field("Document", "file").get("office"), "locked", w.locked(rec), "state", rec.get("status"))
    print("roles", hub.roles_of(AGENT), "rana", hub.roles_of(PERSON), "agent kinds", [m["id"] for m in hub.members("agent")])
    print("draft rana ok:", w.may_edit(M(hub, PERSON), rec, "file", name="Visitors.docx", ctype=DOCX))


def S(v):
    return {"type": "string", "value": v}


def L(v):
    return {"type": "long", "value": v}


SHOTS = os.environ.get("SPIKE_SHOTS") or __import__("tempfile").gettempdir()


def versions(hub, ref):
    rtype, rid = ref.split("/", 1)
    return [(v["version"], v.get("actor"), v.get("comment") or (v.get("meta") or {}).get("comment")) for v in
            hub.db.record_versions.find({"type": rtype, "id": rid}, sort=[("version", 1)])]


def latest_file(hub, ref):
    rec = hub.read_record(M(hub, PERSON), ref)
    att = rec["file"][-1] if isinstance(rec["file"], list) else rec["file"]
    data, _ = hub.read_file(M(hub, PERSON), ref, att["blob"])
    return data


def test_join_a_postmessage(stage):
    hub, w, host, ref, blob = stage
    print("CODE", H.code_version())
    base_mem = H.code_memory_mb()
    person = H.Chrome("person")
    agent = None
    try:
        person.open(f"http://127.0.0.1:{host.port}/host?who={PERSON}")
        person.wait("window.loaded", "the person's document")
        time.sleep(2)
        mem_person = H.code_memory_mb()
        print(f"CODE memory: idle {base_mem:.0f} MB, with the person {mem_person:.0f} MB; person Chrome {person.rss_mb():.0f} MB")

        agent = H.Chrome("agent")
        mark = len(host.calls)
        t0 = time.time()
        agent.open(f"http://127.0.0.1:{host.port}/host?who={AGENT}")
        agent.wait("window.loaded", "the agent's document")
        print(f"agent joined in {time.time() - t0:.1f} s (page time {agent.js('window.loaded')} ms)")
        time.sleep(2)
        mem_agent = H.code_memory_mb()
        print(f"CODE memory with agent {mem_agent:.0f} MB (+{mem_agent - mem_person:.0f}); agent Chrome {agent.rss_mb():.0f} MB")
        print("person sees views:", person.js("JSON.stringify(window.msgs.filter(m=>m.id=='View_Added'||m.id=='Views_List').map(m=>m.v))")[:600])

        agent.skip_tour()

        def step(cmd, args, wait=2.0):
            agent.js(f"window.uno({json.dumps(cmd)}, {json.dumps(args)})")
            time.sleep(wait)

        step(".uno:TrackChanges", {})
        step(".uno:ExecuteSearch", {"SearchItem.SearchString": S(OLD), "SearchItem.Command": L(0)})
        step(".uno:ExecuteSearch", {"SearchItem.SearchString": S(OLD), "SearchItem.ReplaceString": S(NEW), "SearchItem.Command": L(2)})
        step(".uno:InsertAnnotation", {"Text": S("The brief says same-day approval."), "Author": S("Scribe agent")})
        print("agent msgs:", agent.js("JSON.stringify(window.msgs.slice(-14).map(m=>[m.id,m.v]))")[:1500])
        person.shot(f"{SHOTS}/person_after_edit.png")
        agent.shot(f"{SHOTS}/agent_after_edit.png")
        mark = len(host.calls)
        agent.js("window.save()")
        time.sleep(5)
        for c in host.calls[mark:]:
            print("WOPI", c)
        print("versions", versions(hub, ref))
        got = H.tracked(latest_file(hub, ref))
        print("SAVED FILE", got)
    finally:
        person.close()
        if agent:
            agent.close()


def agent_edit(agent, track=True):
    def step(cmd, args, wait=2.0):
        agent.js(f"window.uno({json.dumps(cmd)}, {json.dumps(args)})")
        time.sleep(wait)
    if track:
        step(".uno:TrackChanges", {})
    step(".uno:ExecuteSearch", {"SearchItem.SearchString": S(OLD), "SearchItem.Command": L(0)})
    step(".uno:ExecuteSearch", {"SearchItem.SearchString": S(OLD), "SearchItem.ReplaceString": S(NEW), "SearchItem.Command": L(2)})
    step(".uno:InsertAnnotation", {"Text": S("The brief says same-day approval."), "Author": S("Scribe agent")})


def test_attribution_without_agent_save(stage):
    """The agent edits and does not save. Who does Collabora's autosave and then the person's own save belong to?"""
    hub, w, host, ref, blob = stage
    person, agent = H.Chrome("person"), H.Chrome("agent")
    try:
        person.open(f"http://127.0.0.1:{host.port}/host?who={PERSON}")
        person.wait("window.loaded", "person doc")
        agent.open(f"http://127.0.0.1:{host.port}/host?who={AGENT}")
        agent.wait("window.loaded", "agent doc")
        time.sleep(2)
        agent.skip_tour()
        agent_edit(agent)
        print("agent saw:", agent.js("JSON.stringify(window.msgs.slice(-4).map(m=>m.id))"), "person saw:", person.js("JSON.stringify(window.msgs.slice(-4).map(m=>m.id))"))
        person.shot(f"{SHOTS}/person_noagentsave.png")
        mark = len(host.calls)
        t0 = time.time()
        while time.time() - t0 < 45 and not any(c["method"] == "POST" and c["override"] == "PUT" for c in host.calls[mark:]):
            time.sleep(1)
        print(f"waited {time.time() - t0:.0f} s for an autosave")
        for c in host.calls[mark:]:
            print("WOPI after the agent's edit, no save:", {k: c[k] for k in ("method", "path", "override", "member", "autosave", "exitsave", "code")})
        print("versions", versions(hub, ref))
        mark = len(host.calls)
        person.js("window.save()")
        time.sleep(5)
        for c in host.calls[mark:]:
            print("WOPI after the person's save:", {k: c[k] for k in ("method", "path", "override", "member", "autosave", "exitsave", "code")})
        print("versions", versions(hub, ref))
        print("SAVED FILE", {k: v for k, v in H.tracked(latest_file(hub, ref)).items() if k != "text"})
    finally:
        person.close()
        agent.close()


class CoolWS:
    """Option (b): a client of coolwsd's own socket, speaking the editor's protocol with no browser."""
    def __init__(self, host, mid):
        from wsclient import WS
        sess, token, ttl = host.session_for(mid)
        self.docurl = f"{host.wopi.cool.wopi_base}/wopi/files/{sess['_id']}?access_token={token}&access_token_ttl={ttl}"
        enc = urllib.parse.quote(self.docurl, safe="")
        self.t0 = time.time()
        self.ws = WS(f"ws://{urllib.parse.urlsplit(H.CODE_URL).netloc}/cool/{enc}/ws?WOPISrc={urllib.parse.quote(self.docurl.split('?')[0], safe='')}&compat=/ws",
                     headers={"Origin": H.CODE_URL})
        self.log = []
        self.send("coolclient 0.1")
        self.send(f"load url={self.docurl} accessibilitystate=false lang=en timezone=UTC deviceFormFactor=desktop")

    def send(self, msg):
        self.log.append(("->", msg[:160]))
        self.ws.send(msg)

    def drain(self, secs=1.0, until=None):
        end = time.time() + secs
        while time.time() < end:
            m = self.ws.recv(0.25)
            if m is None:
                continue
            if isinstance(m, bytes):
                continue  # tiles
            self.log.append(("<-", m[:200]))
            if until and until in m:
                return m
        return None

    def wait_for(self, what, secs=60):
        end = time.time() + secs
        while time.time() < end:
            got = self.drain(1.0, what)
            if got:
                return got
        raise TimeoutError(f"no {what!r}; last: {self.log[-12:]}")

    def uno(self, cmd, args=None):
        self.send(f"uno {cmd}" + (" " + json.dumps(args) if args else ""))

    def close(self):
        self.ws.close()


def test_join_b_websocket(stage):
    hub, w, host, ref, blob = stage
    print("CODE", H.code_version())
    person = H.Chrome("person")
    cws = None
    try:
        person.open(f"http://127.0.0.1:{host.port}/host?who={PERSON}")
        person.wait("window.loaded", "person doc")
        time.sleep(2)
        mem_person = H.code_memory_mb()
        import resource
        t0 = time.time()
        cws = CoolWS(host, AGENT)
        try:
            cws.wait_for("status:", 60)
        finally:
            print("join log:", cws.log[:40])
        print(f"websocket agent joined in {time.time() - t0:.1f} s")
        time.sleep(2)
        mem_agent = H.code_memory_mb()
        print(f"CODE memory person {mem_person:.0f} MB, with the ws agent {mem_agent:.0f} MB (+{mem_agent - mem_person:.0f})")
        for cmd, args in [(".uno:TrackChanges", None),
                          (".uno:ExecuteSearch", {"SearchItem.SearchString": S(OLD), "SearchItem.Command": L(0)}),
                          (".uno:ExecuteSearch", {"SearchItem.SearchString": S(OLD), "SearchItem.ReplaceString": S(NEW), "SearchItem.Command": L(2)}),
                          (".uno:InsertAnnotation", {"Text": S("The brief says same-day approval.")})]:
            cws.uno(cmd, args)
            cws.drain(2.0)
        print("after edits:", [l for l in cws.log if l[0] == "<-"][-10:])
        person.shot(f"{SHOTS}/person_after_ws_edit.png")
        mark = len(host.calls)
        cws.send("save dontTerminateEdit=1 dontSaveIfUnmodified=0")
        cws.drain(5.0)
        for c in host.calls[mark:]:
            print("WOPI", {k: c[k] for k in ("method", "path", "override", "member", "autosave", "code")})
        print("versions", versions(hub, ref))
        print("SAVED FILE", {k: v for k, v in H.tracked(latest_file(hub, ref)).items() if k != "text"})
    finally:
        if cws:
            cws.close()
        person.close()


def vmrss_mb():
    return int([l for l in open("/proc/self/status") if l.startswith("VmRSS")][0].split()[1]) / 1024


def test_cold_join_and_autosave_token(stage):
    """No one has the file open: join cost and time for (b) and then (a), and, with the agent first in and the person
    second, whose token Collabora's autosave carries."""
    hub, w, host, ref, blob = stage
    idle = H.code_memory_mb()
    rss0 = vmrss_mb()
    t0 = time.time()
    cws = CoolWS(host, AGENT)
    cws.wait_for("status:", 90)
    t_b = time.time() - t0
    time.sleep(2)
    print(f"(b) cold join (the document loads for it) {t_b:.1f} s; CODE {idle:.0f} -> {H.code_memory_mb():.0f} MB; client process +{vmrss_mb() - rss0:.1f} MB")
    person = H.Chrome("person")
    agent_a = None
    try:
        person.open(f"http://127.0.0.1:{host.port}/host?who={PERSON}")
        person.wait("window.loaded", "person doc")
        time.sleep(2)
        for cmd, args in [(".uno:TrackChanges", None),
                          (".uno:ExecuteSearch", {"SearchItem.SearchString": S(OLD), "SearchItem.Command": L(0)}),
                          (".uno:ExecuteSearch", {"SearchItem.SearchString": S(OLD), "SearchItem.ReplaceString": S(NEW), "SearchItem.Command": L(2)}),
                          (".uno:InsertAnnotation", {"Text": S("The brief says same-day approval.")})]:
            cws.uno(cmd, args)
            cws.drain(2.0)
        mark = len(host.calls)
        t0 = time.time()
        while time.time() - t0 < 60 and not any(c["override"] == "PUT" for c in host.calls[mark:]):
            cws.drain(1.0)  # keep the socket serviced
        print(f"autosave after {time.time() - t0:.0f} s (agent joined first, person second):",
              [{k: c[k] for k in ("member", "autosave", "exitsave", "code")} for c in host.calls[mark:] if c["override"] == "PUT"])
        cws.close()
        time.sleep(3)
        print("after the agent's socket closed, versions:", versions(hub, ref))
        print("WOPI after close:", [{k: c[k] for k in ("path", "override", "member", "autosave", "exitsave")} for c in host.calls[mark:]])
    finally:
        person.close()
        time.sleep(6)
    # (a) cold, the agent alone
    idle = H.code_memory_mb()
    agent_a = H.Chrome("agent")
    try:
        t0 = time.time()
        agent_a.open(f"http://127.0.0.1:{host.port}/host?who={AGENT}")
        agent_a.wait("window.loaded", "agent doc")
        t_a = time.time() - t0
        time.sleep(2)
        print(f"(a) cold join, headless Chrome alone {t_a:.1f} s; CODE {idle:.0f} -> {H.code_memory_mb():.0f} MB; Chrome tree {agent_a.rss_mb():.0f} MB RSS")
    finally:
        agent_a.close()


def test_agent_save_after_a_person_token_autosave(stage):
    """The usual order if the agent is slow: Collabora's autosave (the person's token) lands first, then the agent saves
    explicitly. Whose version is it, and who is named an author (authors cannot approve the revision)?"""
    hub, w, host, ref, blob = stage
    person = H.Chrome("person")
    cws = None
    try:
        person.open(f"http://127.0.0.1:{host.port}/host?who={PERSON}")
        person.wait("window.loaded", "person doc")
        time.sleep(2)
        cws = CoolWS(host, AGENT)
        cws.wait_for("status:", 60)
        for cmd, args in [(".uno:TrackChanges", None),
                          (".uno:ExecuteSearch", {"SearchItem.SearchString": S(OLD), "SearchItem.Command": L(0)}),
                          (".uno:ExecuteSearch", {"SearchItem.SearchString": S(OLD), "SearchItem.ReplaceString": S(NEW), "SearchItem.Command": L(2)}),
                          (".uno:InsertAnnotation", {"Text": S("The brief says same-day approval.")})]:
            cws.uno(cmd, args)
            cws.drain(2.0)
        t0 = time.time()
        while time.time() - t0 < 60 and not any(c["override"] == "PUT" for c in host.calls):
            cws.drain(1.0)
        print("autosave by", [c["member"] for c in host.calls if c["override"] == "PUT"])
        cws.send("save dontTerminateEdit=1 dontSaveIfUnmodified=0")
        cws.drain(5.0)
        print("PutFiles", [(c["member"], c["autosave"]) for c in host.calls if c["override"] == "PUT"])
        rtype, rid = ref.split("/", 1)
        for v in hub.db.record_versions.find({"type": rtype, "id": rid}, sort=[("version", 1)]):
            print("version", v["version"], v.get("actor"), "authors", v.get("authors"), (v.get("comment") or "")[:90])
        print("SAVED FILE", {k: v for k, v in H.tracked(latest_file(hub, ref)).items() if k != "text"})
    finally:
        if cws:
            cws.close()
        person.close()
