"""Whoever may no longer have a document open is taken out of it, where Collabora runs at an address of its own (#759).

In the pod a document comes over a connection that goes through Nova, and Nova ends it (``coolpass.py``). Elsewhere the browser speaks
with Collabora itself: Nova refuses each call Collabora makes for that person, and their page closes the document
(``office_pages.py``), but only this takes a view out whatever that page does. Every few seconds Nova asks of each file that was
opened whether those who opened it may go on (``Wopi.standing``). For whoever may not, it joins the document as one more view, is told
whose views there are (``viewinfo:``), takes theirs out (``removesession``) and leaves. The others go on without a break, and see Nova
among those who read for as long as that takes. A person who may only read it now loses the views they write by.

Collabora lets a view that only reads take another out where it is the document's owner, so Nova says that it is (``OwnerId``); it needs
none of Collabora's administrator's rights. The token it joins with opens nothing: it is told of the file what every view is told, never
given the file. Collabora asks for the file only where nobody has the document open, so that is how Nova hears that they have all left."""

# ruff: noqa: F821 - ``lib`` is this module's own code, put here when it is loaded
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta

from nova import hooks

KEEPER = "nova itself"   # who Nova is to Collabora: no member's id (they are written without a space)
EVERY = 15.0             # seconds from one look to the next
SECONDS = 15.0           # to join one document and take out of it whoever has to go; what fails is tried again at the next look
AT_ONCE = 8              # documents at a time
STAYS = timedelta(hours=24)   # nobody is looked for in a document that nobody opened or came back to for so long


def views(message: str) -> list[dict]:
    """The views of a document, as Collabora tells them to every view when one comes or goes."""
    if not message.startswith("viewinfo:"):
        return []
    try:
        return [{"id": int(v["id"]), "who": str(v["userid"]), "reads": str(v.get("readonly")) == "1"} for v in json.loads(message[len("viewinfo:"):])]
    except (ValueError, KeyError, TypeError, AttributeError):
        return []


class Doorkeeper:
    def __init__(self, wopi, transport=None):
        self.wopi, self.transport = wopi, transport
        self._one, self._on = threading.Lock(), False

    @staticmethod
    def needed() -> bool:
        return lib.coolpass.upstream() is None

    def opened(self, member: dict, sess: dict, write: bool) -> None:
        """Somebody opened the file, or came back to it (``CheckFileInfo``)."""
        if self.needed():
            self.wopi.db.update({"_id": sess["_id"]}, {"$set": {"opened_at": lib.wopi._iso(lib.wopi._now())},
                                                       "$addToSet": {"open_edit" if write else "open_read": member["id"]}})
            self.wake()

    def wake(self) -> None:
        """While Nova is served (``jobs_async``, as its own loops are), it looks every :data:`EVERY` seconds from the first file opened on."""
        with self._one:
            if self._on or not self.wopi.hub.jobs_async or not self.needed():
                return
            self._on = True
        threading.Thread(target=self._loop, name="doorkeeper", daemon=True).start()

    def _loop(self) -> None:
        while hooks.host_of(self.wopi.hub, lib.editor.NAME) is self.wopi:   # (else another took its place, and looks)
            time.sleep(EVERY)
            try:
                self.wopi.hub.sync_modules()
                self.look()
            except Exception as exc:  # noqa: BLE001 - it goes on looking, as the clock does
                print(f"[documents] could not look who may have one open: {exc}", flush=True)

    def look(self) -> None:
        """Takes out of every open document whoever may not have it open any more, or not to change it."""
        out = []
        for sess in self.wopi.db.find({"opened_at": {"$gt": lib.wopi._iso(lib.wopi._now() - STAYS)}}):
            edit, read = sess.get("open_edit") or [], sess.get("open_read") or []
            may = {mid: self.wopi.standing(mid, sess) for mid in {*edit, *read}}
            lost = {mid: now for mid, now in may.items() if not now or (now == "read" and mid in edit)}
            if lost:
                out.append((sess, lost))
        if out:
            with ThreadPoolExecutor(min(AT_ONCE, len(out))) as at_once:
                list(at_once.map(lambda one: self._take_out(*one), out))

    @contextmanager
    def _join(self, fid: str):
        """Nova's own view of the file ``fid``: ``(socket, what Collabora says of its views)``, or of an ``error:`` where nobody
        has it open (``answer`` was told) or it is just closing. It leaves at the end."""
        wopi = self.wopi
        token, ttl = wopi.issue({"id": KEEPER}, fid, write=False, origin=wopi.cool.origin, ttl=int(SECONDS) + 60, door=True)
        base, docurl = lib.coedit.place(wopi, fid, token, ttl)
        sock = (self.transport or lib.coedit.CoolSocket)(base, wopi.cool.origin, deadline=time.monotonic() + SECONDS)
        try:
            at = sock.ask(docurl)
            yield sock, sock.wait(lambda m: m.startswith("error:") or any(v["who"] == KEEPER for v in views(m)), SECONDS,
                                  "who has it open", since=at)
        finally:
            sock.leave()

    def written_by_others(self, sess: dict, lost: set) -> bool:
        """Whether Collabora has the file open with a view that writes and is none of ``lost``'s. False where it does not say."""
        try:
            with self._join(sess["_id"]) as (_, said):
                return any(not v["reads"] and v["who"] not in lost and v["who"] != KEEPER for v in views(said))
        except lib.coedit.Stopped:
            return False

    def _take_out(self, sess: dict, lost: dict[str, str]) -> None:
        """``lost``: member id -> what they may still do with the file ("read", or "" for nothing)."""
        wopi, fid = self.wopi, sess["_id"]
        try:
            with self._join(fid) as (sock, said):
                if said.startswith("error:"):
                    return
                go = {v["id"] for v in views(said) if v["who"] in lost and not (v["reads"] and lost[v["who"]])}
                at = sock.mark()
                for n in sorted(go):
                    sock.send(f"removesession {n}")
                if go:
                    sock.wait(lambda m: m.startswith("viewinfo:") and not go & {v["id"] for v in views(m)}, SECONDS, "that they are out", since=at)
        except lib.coedit.Stopped:
            return
        gone = [mid for mid, now in lost.items() if not now]
        wopi.db.update({"_id": fid}, {"$pull": {"open_edit": {"$in": [*lost]}, "open_read": {"$in": gone}}})
        if len(gone) < len(lost):
            wopi.db.update({"_id": fid}, {"$addToSet": {"open_read": {"$each": [mid for mid in lost if mid not in gone]}}})

    def answer(self, sess: dict, claims: dict, method: str, contents: bool):
        """What Collabora is answered for Nova's own view."""
        if method == "GET" and not contents:
            return self.wopi._json(200, self.wopi.file_info(sess, {"id": KEEPER, "name": "Nova"}, False, claims.get("o") or ""))
        if method == "GET":
            self.wopi.db.update({"_id": sess["_id"]}, {"$unset": {"opened_at": "", "open_edit": "", "open_read": ""}})
        return self.wopi._json(403, {"error": "Nova opens no document of its own"})
