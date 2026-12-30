"""Office documents in Collabora Online: the record page's ways into a file, the editor page, blank
documents, and the WOPI endpoints Collabora calls (``wopi.py`` does the work). ``editor.py`` registers them.

Nothing here shows unless ``NOVA_COLLABORA_URL`` is set and Collabora's discovery answers.

Comments may be written in the file itself, in Collabora, by whoever opens it to edit (and, while a document is in review,
by whoever the review is given to: their saves are kept as comments only, ``Wopi.may_comment``); the record's own comments section
(``LivePages.comments_section``) stays beside them. An ``@`` in a Collabora comment asks the page for names (``UI_Mention``
and ``Action_Mention`` in ``EDITOR_JS``), and a mention the saved file keeps is sent as a notice (``Wopi._tell_mentioned``).
A file of a kind whose comments Nova does not read (``filecomments.reads``: a ``.doc``, ``.xls`` or ``.ppt``) sends none, and the
editor page says so to whoever may comment in it (:data:`UNREAD_HINT`).
"""

# ruff: noqa: F821 - ``lib`` is this module's own code, put here when it is loaded
from __future__ import annotations

import html
import json
import re
import urllib.parse

from nova import decimals, filecomments, hooks, schema
from nova.hub import Invalid, NotFound
from nova.integrations import tapas
from nova.web import prefix as prefixmod
from nova.web.assets import on_tokens

e = html.escape
_FIELD = r"(?P<field>[A-Za-z_][A-Za-z0-9_]*)"
SCRIPT = "/dms/office.js"   # where the editor page's script is served: an address of this module's own (``editor.py``)
ASK = "/dms/open"           # ... and where that script asks whether whoever has the file open may go on (``Wopi.ask``)

EDITOR_JS = r"""(() => {
  const form = document.getElementById('office-form'), frame = document.getElementById('office-frame');
  const origin = document.body.dataset.origin, back = document.body.dataset.back;
  const users = document.getElementById('office-users');  // none in a page that frames only the document
  const views = new Map(), reads = v => [true, 'true', '1', 1].includes(v.ReadOnly);
  let loaded = false, may = document.body.dataset.may;   // what whoever has this page open may do in the document: "edit", "read", "" (nothing more)
  const tell = m => { if (window.parent !== window) window.parent.postMessage(m, location.origin); };
  const post = (id, values) => frame.contentWindow.postMessage(JSON.stringify(
    {MessageId: id, SendTime: Date.now(), Values: values || {}}), origin);
  // An @ in a comment written in Collabora: it asks the host for names (``UI_Mention`` with ``type: "autocomplete"`` and the
  // letters after the @, as CODE 26.04's bundle posts it) and takes ``Action_Mention`` with ``list: [{username, label,
  // profile}]`` back. The names are the record's own @ list (``/api/mentions/candidates``, the one a comment box on the
  // record uses): only those who may read it, each linked to their page in Nova, which is what the saved file's comment
  // carries (``Wopi._tell_mentioned`` sends the notice when Nova keeps the save, never on picking a name). Only the latest
  // ask is answered: letters typed since have moved on.
  const pfx = window.NovaPrefix || {url: u => u};
  let asked = 0;
  const mention = async text => {
    const n = ++asked, ref = document.body.dataset.ref;
    if (!ref) return;
    let got;
    try {
      const res = await fetch(pfx.url('/api/mentions/candidates?ref=' + encodeURIComponent(ref) + '&q=' + encodeURIComponent(text)),
                              {credentials: 'same-origin', headers: {Accept: 'application/json'}});
      if (!res.ok) return;
      got = await res.json();
    } catch (_) { return; }
    if (n !== asked) return;
    post('Action_Mention', {list: (got.members || []).filter(m => m.may_read).map(m => (
      {username: m.id, label: m.name, profile: location.origin + pfx.url('/team/' + encodeURIComponent(m.id))}))});
  };
  // A document in review is opened to comment in: only comments are kept (``Wopi`` ``comment_by``). Collabora answers a save
  // as soon as it has saved on its side, before its PutFile reaches Nova, and shows its own generic failure to one Nova
  // refuses, so the page asks Nova how its last save went (``/saves``, as the record's page does) and says it in words.
  const refused = document.getElementById('office-refused');
  const watchRefusals = () => {
    const url = location.pathname.replace(/\/$/, '') + '/saves';
    const ask = async () => {
      try {
        const res = await fetch(url, {credentials: 'same-origin', headers: {Accept: 'application/json'}});
        if (res.ok) {
          const s = await res.json();
          refused.textContent = s.ok ? '' : String(s.why || 'Nova did not keep the last save.');
          refused.hidden = !!s.ok;
        }
      } catch (_) { /* the next ask */ }
      if (may === 'edit') setTimeout(ask, 3000);
    };
    ask();
  };
  if (refused && document.body.dataset.comments) watchRefusals();
  const note = words => {
    let say = document.getElementById('office-over');
    if (!say) {
      say = document.createElement('div');
      say.id = 'office-over'; say.className = 'office-note'; say.setAttribute('role', 'alert');
      document.querySelector('.office-main').before(say);
    }
    say.textContent = words;
    return say;
  };
  // What is typed here since the file was last saved, to be given back to whoever typed it when nothing more of theirs is saved. It is
  // kept in this page alone and sent nowhere. The page sees it only where Collabora is on Nova's own address (the pod): what happens in a
  // frame of another address is not shown to it.
  let typed = [], changed = 0;   // [{at, text}]; when the document was last seen to hold changes, anybody's
  const type = text => { if (text) typed.push({at: Date.now(), text}); };
  const apart = () => { if (typed.length && !typed[typed.length - 1].text.endsWith('\n')) type('\n'); };   // (written somewhere else)
  const heard = {
    beforeinput: ev => { if (/^insert(Replacement)?Text$/.test(ev.inputType)) type(ev.data); },
    compositionend: ev => type(ev.data),
    paste: ev => type(ev.clipboardData && ev.clipboardData.getData('text/plain')),
    mousedown: apart,
    keydown: ev => {
      if (ev.isComposing || ev.ctrlKey || ev.metaKey || ev.altKey) return;
      if (ev.key === 'Enter' || ev.key === 'Tab') type(ev.key === 'Tab' ? '\t' : '\n');
      else if (/^(Arrow|Page|Home|End)/.test(ev.key)) apart();
      else if (ev.key === 'Backspace' && typed.length) {
        const last = typed.pop(), text = [...last.text].slice(0, -1).join('');
        if (text) typed.push({at: last.at, text});
      }
    },
  };
  const hear = ev => { if (may === 'edit' && !(ev.target && ev.target.type === 'password')) heard[ev.type](ev); };
  frame.addEventListener('load', () => {
    try { Object.keys(heard).forEach(name => frame.contentWindow.addEventListener(name, hear, true)); } catch (_) { /* another address */ }
  });
  const giveBack = say => {
    const text = typed.map(x => x.text).join('').trim();
    const others = [...views.values()].some(v => v.UserId !== document.body.dataset.me && !reads(v));
    if (text) {
      const a = document.createElement('a');
      a.id = 'office-typed'; a.download = 'What you typed.txt'; a.textContent = 'Download what you typed and had not saved';
      a.href = URL.createObjectURL(new Blob([text + '\n'], {type: 'text/plain;charset=utf-8'}));
      say.append(' ', a);
    } else if (changed) {
      say.append(others ? ' What was typed since it was last saved is still in it, with the others who have it open.'
        : ' What was typed since it was last saved was not kept.');
    }
    typed = []; changed = 0;
  };
  const state = words => document.querySelectorAll('.office-bar > .lozenge').forEach(x => { x.textContent = words; });
  // their editor closes: its frame goes, and with it their place in the document
  const stop = words => {
    may = ''; loaded = false;
    giveBack(note(words));
    state('Closed');
    frame.remove(); views.clear(); draw();
  };
  // they may read it and no longer change it: it is opened again in the same frame, to read
  const readOn = async () => {
    may = 'read'; loaded = false;
    giveBack(note('You can read this document, and not change it any more. Nothing more you change in it is saved.'));
    document.querySelectorAll('[data-office-comments-hint], [data-office-unread-hint], #office-refused').forEach(x => x.remove());
    let next = null;
    try {
      const res = await fetch(location.pathname + '?view=1' + (document.body.classList.contains('embed') ? '&embed=1' : ''),
                              {credentials: 'same-origin'});
      if (res.ok) next = new DOMParser().parseFromString(await res.text(), 'text/html').getElementById('office-form');
    } catch (_) { /* said below */ }
    if (!next) return stop('You can\u2019t change this document any more, and nothing more is saved from this page. Open it again to read it.');
    for (const x of ['access_token', 'access_token_ttl']) form.elements[x].value = next.elements[x].value;
    views.clear(); draw(); state('Reading');
    open(next.getAttribute('action'));
  };
  // Whether whoever has this page open may go on: Nova is asked every ten seconds, with the token their editor was opened with, so that
  // somebody who can't sign in any more is told too (``Wopi.ask``). It answers what they may do now, and how long ago the file was last
  // saved: what was typed before that is in it (but for the last seconds before, which may not have been). Of a file that is not theirs any
  // more it says no such thing, so the page goes by what it last heard: a few words that were saved since are given back too. True when it
  // is not as it was.
  const look = async () => {
    let got;
    try {
      const res = await fetch(pfx.url('/dms/open'), {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'text/plain'},
                                                     body: form.elements.access_token.value});
      if (!res.ok) return !may;
      got = await res.json();
    } catch (_) { return !may; }
    if (got.saved !== null) {
      const at = Date.now() - got.saved * 1000 - 3000;
      typed = typed.filter(x => x.at > at);
      if (changed <= at) changed = 0;
    }
    if (may && !got.may) {
      stop('This document is not open to you any more, and nothing more is saved from this page.');
      document.title = 'Nova';   // (its title goes too, and all else the page says of it)
      document.querySelectorAll('.office-bar > :not(.lozenge, .btn:first-child)').forEach(x => x.remove());
    }
    else if (may === 'edit' && got.may === 'read') await readOn();
    else return !may;
    return true;
  };
  let standing = null;
  const stand = () => standing || (standing = look().finally(() => { standing = null; }));   // (asked twice at once, it is answered once)
  const again = () => setTimeout(async () => { await stand(); if (may) again(); }, 10000);
  again();
  document.addEventListener('visibilitychange', () => { if (!document.hidden && may) stand(); });   // (a hidden tab's timers are slow)
  // Nova takes no more saves of this page's, whatever the reason: Collabora then asks its page for another token, or says that it can't
  // open the document again, in words that send the person to an administrator. Said here (in a review the words above say it, as long
  // as there is a record to ask about).
  const over = async () => {
    if (await stand() || document.getElementById('office-over')) return;
    if (document.body.dataset.comments) {
      try { if ((await fetch(location.pathname.replace(/\/$/, '') + '/saves', {credentials: 'same-origin'})).ok) return; } catch (_) { return; }
    }
    note('What you change here is not saved any more. Copy what you want to keep, then open the document again.');
  };
  const draw = () => {
    if (!users) return;
    // each person once, though they have it open twice (editing here, reading in another tab): reading only when
    // every view of theirs reads
    const who = new Map();
    views.forEach(v => {
      if (v.UserId === 'nova itself') return;   // (Nova, there for a moment to take somebody out: ``doorkeeper.py``)
      const k = v.UserId || v.UserName, was = who.get(k);
      who.set(k, {name: v.UserName, reads: was ? was.reads && reads(v) : reads(v)});
    });
    users.textContent = who.size ? 'Open now: ' + [...who.values()].map(w => w.name + (w.reads ? ' (reading)' : '')).join(', ') : '';
  };
  window.addEventListener('message', ev => {
    if (!may || ev.origin !== origin || ev.source !== frame.contentWindow) return;
    let msg; try { msg = typeof ev.data === 'string' ? JSON.parse(ev.data) : ev.data; } catch (_) { return; }
    const v = msg.Values || {};
    if (msg.MessageId === 'App_LoadingStatus' && v.Status === 'Frame_Ready') { post('Host_PostmessageReady'); }
    if (msg.MessageId === 'App_LoadingStatus' && v.Status === 'Document_Loaded') {
      post('Host_PostmessageReady'); post('Get_Views');
      loaded = true; tell({nova: 'office-loaded'});   // the record's page asks only the editors with a document open to save
    }
    if (msg.MessageId === 'UI_Mention' && v.type === 'autocomplete') mention(String(v.text || '').slice(0, 40));
    if (msg.MessageId === 'Get_Views_Resp' && Array.isArray(v)) { views.clear(); v.forEach(x => views.set(x.ViewId, x)); draw(); }
    if (msg.MessageId === 'View_Added') { views.set(v.ViewId, v); draw(); }
    if (msg.MessageId === 'View_Removed') { views.delete(v.ViewId); draw(); }
    if (msg.MessageId === 'Doc_ModifiedStatus' && [true, 'true'].includes(v.Modified)) changed = Date.now();
    // (Collabora closes a view the same way when Nova takes somebody out of the document: their page stays, to tell them)
    if (msg.MessageId === 'UI_Close') stand().then(told => { if (!told) location.href = back; });
    if (msg.MessageId === 'App_TokenExpired' || (msg.MessageId === 'Action_Load_Resp' && loaded && v.success === false)) over();
    // Collabora answers an Action_Save only when it was asked with ``Notify: true``: ``{success: true}`` when it saved,
    // ``{success: false, result: 'unmodified'}`` when there was nothing to save (``DontSaveIfUnmodified``: also a good
    // answer, seen in CODE 26.04), and ``{success: false, result, errorMsg}`` when the save did not go through (the
    // record refused it, the storage was down)
    if (msg.MessageId === 'Action_Save_Resp') {
      const ok = [true, 'true', 1, '1'].includes(v.success) || v.result === 'unmodified';
      // Collabora answers when it has saved on its side, before its PutFile reaches Nova (and whether or not Nova keeps it):
      // the record's page then waits until Nova says it holds the save (``/saves``), unless there was nothing to save
      tell(ok ? {nova: 'saved', unmodified: v.result === 'unmodified'}
              : {nova: 'save-failed', result: String(v.result || ''), error: String(v.errorMsg || '')});
    }
  });
  // the record's page asks for a save before it makes a move (``saveBeforeMove``): Collabora saves and answers (an
  // unmodified document answers at once, ``DontSaveIfUnmodified``); the page goes on only on that answer, and then
  // only when Nova holds the save too
  window.addEventListener('message', ev => {
    if (ev.source === window.parent && ev.origin === location.origin && ev.data && ev.data.nova === 'save') {
      if (loaded) post('Action_Save', {DontTerminateEdit: true, DontSaveIfUnmodified: true, Notify: true});
      else tell({nova: 'saved'});   // no document open yet: nothing typed, nothing to save
    }
  });
  // Collabora's short tour of its screen opens by itself the first time a browser opens a document of each kind. It has no
  // coolwsd setting, no ``ui_defaults`` key and no CheckFileInfo property in CODE 26.04: it is a stored preference of the
  // browser, ``<kind>.onboardingTourSeen``, which is what the tour writes when it starts. Where Collabora is on Nova's own
  // origin (the pod), the editor page writes it first, so no one meets the tour; the Help menu still starts it on request.
  // (The first-run welcome dialog is a coolwsd setting: ``home_mode.enable``.)
  if (origin === location.origin) {
    try {
      for (const kind of ['text', 'spreadsheet', 'presentation', 'drawing']) {
        const key = kind + '.onboardingTourSeen';
        if (localStorage.getItem(key) === null) localStorage.setItem(key, 'true');
      }
    } catch (_) { /* storage refused: the tour shows */ }
  }
  // Collabora opens in Nova's theme. A chosen theme is already in the form's address (the server put it there); with
  // none chosen Nova follows the system, so the frame is told what the system says now.
  const open = action => {
    form.action = action;
    if (!/[?&]ui_defaults=/.test(form.action)) {
      const dark = !!(window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
      form.action += (dark ? '&darkTheme=true' : '') + '&ui_defaults=' + encodeURIComponent(
        'UITheme=' + (dark ? 'dark' : 'light') + ';SavedUIState=false');
    }
    form.submit();
  };
  open(form.getAttribute('action'));
})();
"""

COMMENTS_HINT = "In review: your comments are kept; changes to the text are not."
# said to whoever may write a comment in a file of a kind whose comments Nova does not read (``filecomments.reads``)
UNREAD_HINT = "An @ in this file's comments tells no one: comment on the record instead."

EDITOR_CSS = """
html,body{height:100%;overscroll-behavior:none}body.office{display:flex;flex-direction:column;margin:0;overflow:hidden}
.office-bar{display:flex;align-items:center;gap:12px;padding:6px 12px;border-bottom:1px solid var(--border);
background:var(--surface);min-height:44px;flex-wrap:wrap}
.office-bar .title{font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0;flex:1 1 200px}
.office-bar .muted{color:var(--subtle)}#office-users{color:var(--subtle);font-size:12px}
.office-note{font-size:12px;padding:2px 8px;border-radius:var(--radius-sm);background:var(--warning-bg)}
.office-bar-slim{min-height:0;padding:2px 12px;font-size:12px}
#office-frame{flex:1;border:0;width:100%;min-width:0;background:var(--bg)}
.office-main{flex:1;display:flex;min-height:0}

body.embed #office-frame{background:var(--surface)}
@media (max-width:760px){body.embed .office-main{flex-direction:row;overflow:hidden}body.embed #office-frame{flex:1}}
"""
EDITOR_CSS = on_tokens(EDITOR_CSS)   # sizes and widths on the page's tokens, like the main style sheet


class OfficePages:
    """The office editor's side of the web server ``app``. One is made for each question asked of it (``editor.py``), so it
    goes by what edits files here at that moment (``hooks.host_of``), which may come and go while Nova runs."""

    def __init__(self, app):
        self.app, self.hub = app, app.hub
        self.wopi = hooks.host_of(self.hub, lib.editor.NAME)        # this connector's ``Wopi``, None where no server is set
        self.collabora = self.wopi.cool if self.wopi else None

    _OFFICE_ROUTES = (("GET", re.compile(rf"{_FIELD}/(?P<blob>[0-9a-f]{{64}})/?"), "page_office"),
                      ("POST", re.compile(rf"{_FIELD}/new/?"), "post_office_new"),
                      ("GET", re.compile(rf"{_FIELD}/(?P<blob>[0-9a-f]{{64}})/saves/?"), "office_saves"))

    def office_record(self, req, rtype, rid, rest):
        """What is under ``/records/<type>/<id>/office/``: the editor page, a blank document, how the saves went."""
        for method, rx, name in self._OFFICE_ROUTES:
            got = rx.fullmatch(rest)
            if got and method == req["method"]:
                return getattr(self, name)(req, rtype, rid, **got.groupdict())
        raise NotFound("there is no such page")

    def office_saves(self, req, rtype, rid, field, blob):
        """How many saves of this open file Nova has answered, and how the last went, as JSON: the record's page reads it
        after it asks the editor to save, and goes on with a move only when the count has moved (Collabora answers before
        its save reaches Nova). Open to whoever may read the record, like the editor page."""
        from nova.web.records_pages import Download
        if not self.wopi or not self.office_ready():
            raise NotFound("office documents are not set up here")
        ref = f"{rtype}/{rid}"
        self.hub.read_record(req["me"], ref)
        got = self.wopi.saves(ref, field, blob)
        if got is None:
            raise NotFound("no editor has had that file open")
        return Download(({"Content-Type": "application/json", "Cache-Control": "no-store"},
                         json.dumps(got).encode()))

    def office_ready(self) -> bool:
        return bool(self.wopi) and self.collabora.discovery() is not None

    # ------------------------------------------------------------------------------------------ record page
    def _office_field_of(self, rt, rec, blob: str):
        for f in rt.fields:
            if (f["type"] == "attachment" and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*(\.\*)?", f["path"])
                    and self.wopi.attachment(rec, f["name"], blob)):
                return f
        return None

    def _office_at(self, rec: dict, a: dict) -> tuple[dict, str, str] | None:
        """(the field an office attachment is in, its extension, the address of its editor page), or None: Collabora is not
        configured, cannot be reached, or does not open this kind of file."""
        if not self.wopi or not rec.get("id") or not rec.get("resourceType") or not self.app.reader():
            return None
        ext = lib.collabora.extension(str(a.get("name") or ""), str(a.get("contentType") or ""))
        if not ext or not self.office_ready() or not (self.collabora.action(ext, "view") or self.collabora.action(ext, "edit")):
            return None
        rt = self.hub.record_type(rec["resourceType"])
        f = self._office_field_of(rt, rec, a["blob"]) if rt else None
        return (f, ext, f"/records/{urllib.parse.quote(rec['resourceType'])}/{urllib.parse.quote(rec['id'])}/office/{f['name']}/{a['blob']}") if f else None

    def office_ways(self, rec: dict, a: dict) -> dict[str, str]:
        """The ways into an office file on its own page, by what the reader does there: "edit" it, "comment" in it (a document
        in review, for whoever has the review: only comments are kept) and "read" it."""
        at = self._office_at(rec, a)
        if not at:
            return {}
        f, ext, base = at
        self.wopi.settle(f"{rec['resourceType']}/{rec['id']}")
        edits = self.collabora.action(ext, "edit") and self.wopi.may_edit(
            self.app.reader(), rec, f["name"], name=str(a.get("name") or ""), ctype=str(a.get("contentType") or ""))
        return {**({"comment" if self.wopi.comment_state(rec) else "edit": base} if edits else {}), "read": f"{base}?view=1"}

    def office_note(self, rec: dict, a: dict) -> str:
        """What is said beside an office file's name: that it was edited since it was signed."""
        at = self._office_at(rec, a)
        note = self._unsigned_note(self.app.reader(), f"{rec['resourceType']}/{rec['id']}", at[0], a["blob"]) if at else ""
        return f' <span class="lozenge">{e(note)}</span>' if note else ""

    def office_embed_src(self, rec: dict, a: dict) -> str:
        """Where a record's page frames an office file (its editor page with only the document in it: ``?embed=1``).
        The frame is the editable one when the reader may edit this file (the same check as ``office_ways``: the
        permission, the record not locked, the field an office one, and the file the record holds now), else a read only
        one (``&view=1``); empty when Collabora is not configured, cannot be reached, or does not open this kind of
        file."""
        if not self.wopi or not rec.get("id") or not rec.get("resourceType"):
            return ""
        me = self.app.reader()
        ext = lib.collabora.extension(str(a.get("name") or ""), str(a.get("contentType") or ""))
        if not me or not ext or not self.office_ready() or not self.collabora.action(ext, "view"):
            return ""
        rt = self.hub.record_type(rec["resourceType"])
        f = self._office_field_of(rt, rec, a["blob"]) if rt else None
        if not f:
            return ""
        edits = bool(self.collabora.action(ext, "edit")) and self.wopi.may_edit(
            me, rec, f["name"], name=str(a.get("name") or ""), ctype=str(a.get("contentType") or ""))
        return (f"/records/{urllib.parse.quote(rec['resourceType'])}/{urllib.parse.quote(rec['id'])}"
                f"/office/{f['name']}/{a['blob']}?{'' if edits else 'view=1&'}embed=1")

    def refused_save_html(self, rec: dict, a: dict) -> str:
        """In words, to the person whose last changes to this file the record refused (it locked, or moved on, while
        they typed): their text is not in the file."""
        me = self.app.reader()
        rt = self.hub.record_type(rec.get("resourceType") or "")
        f = self._office_field_of(rt, rec, a["blob"]) if me and rt and self.wopi else None
        why = self.wopi.refusal(me, rec, f["name"], a["blob"]) if f else None
        if not why:
            return ""
        return ('<p class="flash error" role="alert" data-save-refused>Your last changes to this file were not kept: '
                f'{e(why.rstrip("."))}. What you typed after the last save is not in it. Type it again once the record '
                'can be edited.</p>')

    def _unsigned_note(self, me, ref: str, f: dict, blob: str) -> str:
        """When an earlier version of this file was signed and this one is not: a new blob is a new version."""
        try:
            sigs = [s for s in self.hub.signatures(me, ref) if s.get("valid")]
        except Exception:  # noqa: BLE001 - no signatures to read is no note
            return ""
        if not sigs or any(s["current"] for s in sigs):
            return ""
        rtype, rid = ref.split("/", 1)
        for s in sigs:
            v = self.hub.db.record_versions.get(f"{ref}@{s.get('version')}") if s.get("version") else None
            if not v:
                continue
            was = v["data"].get(f["path"].removesuffix(".*"))
            blobs = {x.get("blob") for x in (was if isinstance(was, list) else [was]) if isinstance(x, dict)}
            if blobs and blob not in blobs:
                return "edited since it was signed: this version is not signed"
        return ""

    def blank_kinds_for(self, f: dict) -> list[tuple[str, str]]:
        """The blank files an attachment field offers, as (extension, label): what the organization ticked
        (``Hub.blank_kinds``), that the field accepts (``accept``, when it lists any), and that Collabora can edit."""
        if not self.wopi or not self.office_ready() or not f.get("office"):
            return []
        return [(k, lib.collabora.BLANK_KINDS[k]) for k in self.hub.blank_kinds()
                if (not f.get("accept") or k in f["accept"]) and self.collabora.action(k, "edit")]

    def office_new_html(self, rt, rec: dict, files: list[dict]) -> str:
        """New document: a blank file of a kind the organization offers (its ``blank_kinds`` setting, that the field
        accepts and Collabora edits) in an attachment field, opened to edit.
        Offered for a list field, or a single field that holds no file yet."""
        if not self.wopi or not self.office_ready():
            return ""
        free = [f for f in files if f.get("office") and (f["path"].endswith(".*") or not rec.get(f["path"]))]
        free = [f for f in free if self.blank_kinds_for(f)]
        kinds = [(k, lbl) for k, lbl in self.blank_kinds_for({"office": True}) if any(k in dict(self.blank_kinds_for(f)) for f in free)]
        if not free or not kinds:
            return ""
        url = f"/records/{urllib.parse.quote(rec['resourceType'])}/{urllib.parse.quote(rec['id'])}/office"
        pick = "".join(f'<option value="{e(f["name"])}">{e(f["label"])}</option>' for f in free)
        return (f'<form method="post" action="{e(url)}/{e(free[0]["name"])}/new" class="card stack" '
                f'data-office-new><h3 style="margin:0">New document</h3>'
                + (f'<label>In <select name="field">{pick}</select></label>' if len(free) > 1 else "")
                + '<label>Name <input name="name" maxlength="120" placeholder="Untitled"></label>'
                + '<div class="filters">' + "".join(
                    f'<button name="kind" value="{k}" class="secondary">{e(lbl)}</button>' for k, lbl in kinds)
                + "</div></form>")

    def make_blank(self, me, rtype: str, kind: str, name: str) -> dict:
        """A blank file of ``kind`` named ``name`` (``Untitled`` when it has none; the extension added), kept for a record
        of ``rtype``: the attachment to put in a field. A new document and a record created from a blank both make it here."""
        name = re.sub(r"[\x00-\x1f\x7f/\\]", "", name).strip()[:120 - len(kind) - 1] or "Untitled"
        name = name if name.lower().endswith("." + kind) else f"{name}.{kind}"
        return self.hub.add_file(me, rtype, lib.collabora.blank_document(kind), name, lib.collabora.mime_of(kind))

    def post_office_new(self, req, rtype, rid, field):
        me, hub = req["me"], self.hub
        if not self.wopi or not self.office_ready():
            raise NotFound("office documents are not set up here")
        form = self.app.form(req)
        field = str(form.get("field") or field)
        kind = str(form.get("kind") or "")
        ref = f"{rtype}/{rid}"
        rt = hub.record_type(rtype)
        f = rt.field(field) if rt else None
        if not f or f["type"] != "attachment" or not f.get("office") or not f.get("attach", True):
            raise Invalid("pick the field to put the document in")
        if kind not in dict(self.blank_kinds_for(f)):
            raise Invalid("pick one of the kinds of blank file this organization offers"
                          + (f" ({', '.join('.' + k for k, _ in self.blank_kinds_for(f))})" if self.blank_kinds_for(f) else ""))
        rec = hub.read_record(me, ref)
        path = f["path"].removesuffix(".*")
        if not f["path"].endswith(".*") and rec.get(path):
            raise Invalid(f"{f['label']} already holds a file")
        att = self.make_blank(me, rtype, kind, str(form.get("name") or ""))
        name = att["name"]
        now = rec.get(path)
        value = [*now, att] if isinstance(now, list) else [att] if f["path"].endswith(".*") else att
        hub.update_record(me, ref, {path: value}, comment=f"New {lib.collabora.blank_words(kind)}: {name}")
        raise self.app._redirect(f"/records/{rtype}/{rid}/office/{field}/{att['blob']}")

    # ------------------------------------------------------------------------------------------ the editor page
    def _origin(self, req) -> str:
        h = req.get("headers") or {}
        proto = (h.get("x-forwarded-proto") or "http").split(",")[0].strip()
        host = (h.get("x-forwarded-host") or h.get("host") or "").split(",")[0].strip()
        return f"{proto}://{host}" if re.fullmatch(r"[A-Za-z0-9.\-\[\]:]+", host) and proto in ("http", "https") else ""

    @staticmethod
    def _office_theme_args(theme) -> str:
        """What opens Collabora in the theme Nova shows. ``ui_defaults=UITheme=`` is the setting this Collabora reads, and
        ``SavedUIState=false`` makes it win over a theme the frame remembered from a toggle; ``darkTheme=true`` (only ever
        true: the frame reads any value as dark) also paints its first page dark. Nothing for "system": the page's script
        asks the browser (``EDITOR_JS``). The document's own canvas follows the theme in Collabora (its "invert
        background" is on by default in dark), so there is no second setting."""
        if theme not in ("light", "dark"):
            return ""
        return (("&darkTheme=true" if theme == "dark" else "")
                + "&ui_defaults=" + urllib.parse.quote(f"UITheme={theme};SavedUIState=false", safe=""))

    def page_office(self, req, rtype, rid, field, blob):
        from nova.web.records_pages import Download
        me, hub = req["me"], self.hub
        if not self.wopi or not self.office_ready():
            raise NotFound("office documents are not set up here")
        ref = f"{rtype}/{rid}"
        self.wopi.settle(ref)
        asked = str(req["query"].get("revision") or "")   # an earlier released revision's file, by its version: read only
        if asked and not re.fullmatch(r"[0-9]{1,9}", asked):
            raise NotFound("that revision is not there")
        past = int(asked) if asked else None
        # an address from before the editor saved, followed to the record's file as it is now (a view too), but not the
        # revision in force beside a draft, whose file the draft's session once began from
        now = None if past is not None or self.wopi.in_force_attachment(me, ref, field, blob) \
            else self.wopi.successor(hub.read_record(me, ref), field, blob)
        if now:
            ask = urllib.parse.urlencode({k: v for k, v in req["query"].items()})
            raise self.app._redirect(f"/records/{urllib.parse.quote(rtype)}/{urllib.parse.quote(rid)}/office/"
                                 f"{urllib.parse.quote(field)}/{now}" + (f"?{ask}" if ask else ""))
        sess = self.wopi.open(me, ref, field, blob, past=past)
        rec = hub.read_record(me, ref)
        ext = lib.collabora.extension(sess["name"], sess.get("contentType") or "")
        embed = bool(req["query"].get("embed"))  # only the document, for a record's page to frame
        want_view = past is not None or bool(req["query"].get("view"))  # (an embedded one edits where the person may)
        write = not want_view and self.wopi.may_edit(me, rec, field, name=sess["name"], ctype=sess.get("contentType") or "") \
            and self.wopi.attachment(rec, field, blob) is not None  # the revision in force beside a draft is read only
        commenting = write and self.wopi.comment_state(rec)  # in review: opened to comment, only comments are kept
        if commenting:
            self.wopi.forget_refusal(sess)
        action = self.collabora.action(ext, "edit" if write else "view") if ext else None
        if not action:
            raise Invalid("Collabora does not open this kind of file")
        token, ttl = self.wopi.issue(me, sess["_id"], write=write, origin=self._origin(req))
        src = urllib.parse.quote(f"{self.collabora.wopi_base}/wopi/files/{sess['_id']}", safe="")
        prefs = hub.preferences(me["id"])
        lang = re.sub(r"[^A-Za-z-]", "", str(prefs.get("lang") or "en"))[:10] or "en"
        action_url = (f"{action}WOPISrc={src}&lang={lang}" + ("" if embed else "&closebutton=1")
                      + ("" if write else "&permission=readonly") + self._office_theme_args(prefs.get("theme")))
        back = f"/records/{urllib.parse.quote(rtype)}/{urllib.parse.quote(rid)}"
        pfx = prefixmod.taken(req.get("headers") or {})  # "" outside Tapas mode and in subdomain mode
        notes = []
        comments_at = f"{back}#comments"
        if past is not None:
            got = self.wopi.past_revision(me, ref, field, blob, past)
            back = f"{back}/revisions/{past}"
            n = got["number"]
            notes.append("An earlier revision: read only." if n in (None, "") else f"Revision {n}: read only.")
        if not want_view and not write:
            notes.append(f"Read only: {self._why_read_only(me, rec)}")
        if write and any(s["current"] for s in hub.signatures(me, ref)):
            notes.append("This version is signed. Saving a change makes a new version, which is not signed.")
        theme = f' data-theme="{e(prefs["theme"])}"' if prefs.get("theme") in ("light", "dark") else ""
        title = hub.short_title(rec)
        said = (f'<span class="muted" data-office-comments-hint>{e(COMMENTS_HINT)}</span>'
                '<span class="office-note" id="office-refused" role="alert" hidden></span>') if commenting else ""
        if write and not filecomments.reads(ext):   # (.ppt, .doc, .xls and every other kind it does not read)
            said += f'<span class="muted" data-office-unread-hint>{e(UNREAD_HINT)}</span>'
        mark = f' data-may="{"edit" if write else "read"}" data-me="{e(me["id"])}"' + (' data-comments="1"' if commenting else "")
        if embed:
            page = (f'<!doctype html><html lang="en"{theme}><head><meta charset="utf-8">'
                    f'<meta name="viewport" content="width=device-width, initial-scale=1">'
                    f'<title>{e(sess["name"])} · {e(title)}</title><link rel="stylesheet" href="/static/app.css">'
                    f'<style>{EDITOR_CSS}</style><script src="{SCRIPT}" defer></script></head>'
                    f'<body class="office embed"{mark} data-ref="{e(ref)}" data-origin="{e(self.collabora.origin)}" data-back="{e(prefixmod.put(back, pfx))}">'
                    + (f'<div class="office-bar office-bar-slim">{said}</div>' if said else "")
                    + f'<div class="office-main">'
                    f'<form id="office-form" method="post" target="office-frame" action="{e(action_url)}">'
                    f'<input type="hidden" name="access_token" value="{e(token)}">'
                    f'<input type="hidden" name="access_token_ttl" value="{ttl}"></form>'
                    f'<iframe id="office-frame" name="office-frame" title="{e(sess["name"])}" '
                    f'allow="clipboard-read *; clipboard-write *; fullscreen"></iframe></div></body></html>')
            return self._office_response(page, pfx)
        page = (f'<!doctype html><html lang="en"{theme}><head><meta charset="utf-8">'
                f'<meta name="viewport" content="width=device-width, initial-scale=1">'
                f'<title>{e(sess["name"])} · {e(title)}</title><link rel="icon" type="image/svg+xml" href="/static/nova.svg">'
                f'<link rel="stylesheet" href="/static/app.css">'
                f'<style>{EDITOR_CSS}</style><script src="/static/app.js" defer></script>'
                f'<script src="{SCRIPT}" defer></script></head>'
                f'<body class="office"{mark} data-ref="{e(ref)}" data-origin="{e(self.collabora.origin)}" data-back="{e(prefixmod.put(back, pfx))}">'
                f'<header class="office-bar"><a class="btn secondary" href="{e(back)}">&larr; Back to the record</a>'
                f'<span class="title">{e(title)} <span class="muted">· {e(sess["name"])}</span></span>'
                f'<span class="lozenge">{"Commenting" if commenting else "Editing together" if write else "Reading"}</span>'
                + "".join(f'<span class="office-note" role="status">{e(n)}</span>' for n in notes)
                + said + ('' if write else '<span class="muted" data-office-reader-hint>To comment, use the comments on this record.</span>')
                + '<span id="office-users" aria-live="polite"></span>'
                f'<a class="btn secondary" href="{e(comments_at)}">Comments on the record</a></header>'
                f'<div class="office-main">'
                f'<form id="office-form" method="post" target="office-frame" action="{e(action_url)}">'
                f'<input type="hidden" name="access_token" value="{e(token)}">'
                f'<input type="hidden" name="access_token_ttl" value="{ttl}"></form>'
                f'<iframe id="office-frame" name="office-frame" title="{e(sess["name"])}" '
                f'allow="clipboard-read *; clipboard-write *; fullscreen"></iframe></div>'
                f'</body></html>')
        return self._office_response(page, pfx)

    def _office_response(self, page: str, pfx: str):
        """The editor page, with the policy that lets it frame Collabora and nothing else, and only same-origin referrers."""
        from nova.web.records_pages import Download
        o = self.collabora.origin
        scripts = "'self'"
        if tapas.enabled():
            # This page sends its own Content-Security-Policy, so ``prefix.on_the_way_out`` leaves it alone: it is
            # given the prefixed links and the page script (which app.js uses) here, the script allowed by its hash.
            page = prefixmod.into_page(page, pfx)
            scripts += " " + prefixmod.script_source(pfx)
        csp = (f"default-src 'self'; frame-src {o}; form-action 'self' {o}; script-src {scripts}; "
               f"style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; object-src 'none'; "
               f"base-uri 'none'; frame-ancestors 'self'")
        # same-origin, not no-referrer: behind Tapas in path mode the gateway lets a frame of the app through only when
        # its Referer is a page of the app (Collabora in the pod, at <prefix>/cool/). Nothing is sent to another origin.
        return Download(({"Content-Type": "text/html; charset=utf-8", "Content-Security-Policy": csp,
                          "Referrer-Policy": "same-origin"}, page.encode()))

    def _why_read_only(self, me, rec) -> str:
        rt = self.hub.record_type(rec["resourceType"])
        lc = rt.lifecycle if rt else None
        st = schema.first(rec, lc["path"]) if lc else None
        if lc and st in lc.get("locked", []):
            return f"{schema.a_an(schema.mid_sentence(rt.label))} that is {st} is not edited. {schema.reopened_words(rt, st)}"
        return "you may read this record but not change it"

    # ------------------------------------------------------------------------------------------ WOPI
    def handle_wopi(self, method, raw_path, headers, body):
        url = urllib.parse.urlsplit(raw_path)
        if not self.wopi:
            return 404, {"Content-Type": "application/json"}, json.dumps({"error": "WOPI is not set up"}, default=decimals.jsonable).encode()
        query = dict(urllib.parse.parse_qsl(url.query))
        return self.wopi.handle(method, url.path, query, headers, body, raw_path)
