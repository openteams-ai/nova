"""Playing a lesson (``nova/learn.py``): Nova's own page inside a sealed frame, and the bar over it that says what to press.

- **The frame** (``frame``) holds the kept page, Nova's own styles and Nova's own page script, so menus, dialogs, the phone's drawer
  and the @ list work there as they do in Nova. It can reach nothing: its policy loads nothing, connects nowhere and sends no
  form, and it has no origin, so no cookie or storage of Nova's either. ``FRAME_JS`` gives the page script a ``location``, a
  ``fetch`` and a storage of its own: a page it goes to is asked of the player, and what it fetches is answered from what was kept. The frame
  is as sealed as the one that draws pictures (``viewport.py``), but runs only what Nova wrote.
- **The player** (``PLAYER_JS``, on ``/learn/<lesson>``) says what to do, puts the page the step is on in the frame, and goes on when
  the frame says the step was done. It waits for the person at each step; "Play" does the steps by itself, each once its words can be read
  (``PACE``), until the person presses something.
- **The hands** (``HANDS_JS``) find what a step points at and do it. The frame uses them ("Show me"), and so does the script
  that records a lesson, so a lesson is recorded by what plays it.

What passes between the player and the frame, each way, is plain data marked ``nova: "lesson"``:

- to the frame: ``page`` (once: its address and html, with the ``answers`` kept for it, the steps done on it ``before``, and what the
  page script ``kept`` so far),
  ``step`` (the one to light; ``quiet``: without the focus, as nobody is about to do it), ``show`` (do it for them) and ``again`` (light it up once more);
- from it: ``ready`` (waiting for its page), ``drawn``, ``lit``, ``skip`` (an ``if_shown`` step that is not on the page), ``did``, ``go``
  (the page went to an address), ``touched`` (the person pressed something, wherever), ``elsewhere`` (pressed beside it), ``lost`` (what
  the step points at is not there), and ``keep`` (what the page script keeps in the browser).
"""
from __future__ import annotations

import base64
import functools
import hashlib
import json
import re

from . import assets
from .viewport import _source

FRAME_AT = "/static/lesson/"        # and the frame's digest: a browser keeps it for as long as Nova's own files are the same
SCRIPT_PATH = "/static/lesson.js"
PACE = 300   # how long "Play" leaves a step's words up, in milliseconds a word (and four words more, to find the place)

HANDS_JS = r"""
var NovaHands = (function () {
  "use strict";
  var SORTS = {
    link: "a[href]",
    button: "button, summary, input[type=submit], [role=button]",
    field: "input:not([type=hidden]):not([type=radio]):not([type=checkbox]):not([type=submit]), textarea, select, [contenteditable=true]",
    choice: "[role=option], input[type=radio], input[type=checkbox]",
    part: "*"
  };
  function words(text) { return String(text || "").replace(/\s+/g, " ").trim(); }
  function name(el) {  // what a person (and a screen reader) calls it
    if (el.getAttribute("aria-label")) return words(el.getAttribute("aria-label"));
    if (el.labels && el.labels.length) {
      var label = el.labels[0].cloneNode(true);
      label.querySelectorAll("input, select, textarea, small, [hidden]").forEach(function (n) { n.remove(); });
      return words(label.textContent);
    }
    return words(el.textContent || el.getAttribute("placeholder") || el.value);
  }
  function shown(el) {  // (what is in a closed fold has a place, and is not seen)
    return el.getClientRects().length > 0 && (el.checkVisibility ? el.checkVisibility({ visibilityProperty: true }) : getComputedStyle(el).visibility !== "hidden");
  }
  // what ``at`` names, or null while it is not there: only in the dialog that is open, as nothing else can be pressed then
  function find(at) {
    var sort = Object.keys(SORTS).filter(function (k) { return at[k]; })[0];
    var open = [].slice.call(document.querySelectorAll("dialog[open]")).pop() || document;
    var root = at["in"] ? open.querySelector(at["in"]) : open;
    if (!root) return null;
    var all = [].slice.call(root.querySelectorAll(sort === "part" ? at.part : SORTS[sort])).filter(shown);
    if (sort === "part") return all[0] || null;
    return all.filter(function (el) { return name(el) === at[sort]; })[0]
      || all.filter(function (el) { return name(el).indexOf(at[sort]) === 0; })[0] || null;
  }
  function held(el) { return el.isContentEditable ? el.textContent : el.tagName === "SELECT" ? words((el.selectedOptions[0] || {}).text) : el.value; }
  function put(el, text) {
    if (el.isContentEditable) el.textContent = text;
    else {
      el.value = text;
      if (el.setSelectionRange && /^(?:TEXTAREA|INPUT)$/.test(el.tagName)) try { el.setSelectionRange(text.length, text.length); } catch (e) { /* not of this kind */ }
    }
    el.dispatchEvent(new Event("input", { bubbles: true }));
  }
  function same(text) { return words(text).toLowerCase(); }
  // written ``over`` what was there, the field holds the words alone
  function typed(el, step) {
    var has = same(held(el)), text = same(step.text);
    return step.over ? has === text : has.slice(-text.length) === text;
  }
  // a step, done as a person does it; ``slowly``: the letters one after another
  function act(step, el, slowly) {
    if (step["do"] === "press") {
      if (el.getAttribute("role") === "option") el.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, cancelable: true }));
      else el.click();
    } else if (step["do"] === "send") {
      var form = el.form, button = form.querySelector("button:not([type=button]), input[type=submit]");
      if (button) button.click(); else form.requestSubmit();
    } else if (step["do"] === "choose") {
      el.value = [].filter.call(el.options, function (o) { return words(o.text) === step.text; })[0].value;
      el.dispatchEvent(new Event("input", { bubbles: true }));
      el.dispatchEvent(new Event("change", { bubbles: true }));
    } else if (step["do"] === "file") {
      var box = new DataTransfer();   // ``bytes``: what the recorder sends to Nova; in a lesson the file is a name alone
      box.items.add(new File([Uint8Array.from(atob(step.bytes || ""), function (c) { return c.charCodeAt(0); })], step.text));
      el.files = box.files;
      el.dispatchEvent(new Event("input", { bubbles: true }));
      el.dispatchEvent(new Event("change", { bubbles: true }));
    } else if (step["do"] === "type") {
      var before = step.over ? "" : held(el), n = slowly ? 0 : step.text.length;
      el.focus();
      return new Promise(function (go) {
        (function next() {
          put(el, before + step.text.slice(0, n));
          if (n++ >= step.text.length) go(); else setTimeout(next, 60);
        })();
      });
    }
    return Promise.resolve();
  }
  return { find: find, act: act, held: held, typed: typed, words: words };
})();
"""

FRAME_CSS = """
[data-lesson-here]{outline:3px solid var(--warning)!important;outline-offset:3px;scroll-margin:16px;border-radius:var(--radius-sm);
animation:lesson-here 1.6s ease-in-out infinite}
[role=option][data-lesson-here]{outline-offset:-3px}
[data-lesson-here=again]{animation:lesson-again .3s linear 3}
@keyframes lesson-here{50%{box-shadow:0 0 0 9px color-mix(in srgb,var(--warning) 35%,transparent)}}
@keyframes lesson-again{50%{outline-color:var(--danger)}}
@media (prefers-reduced-motion:reduce){[data-lesson-here]{animation:none!important;box-shadow:0 0 0 7px color-mix(in srgb,var(--warning) 35%,transparent)}}
"""

FRAME_JS = r"""
(function () {
  "use strict";
  var player = window.parent, hands = NovaHands, still = window.matchMedia("(prefers-reduced-motion: reduce)");
  var given = null, here = null, step = null, lit = null, looking = 0;
  var open = false;      // the step is done and the page is doing what it does on it: its own forms go through
  var acting = false;    // "Show me", or a step done before: what is pressed now is pressed by the hands
  var gone = false;      // the page went to another
  var began = null;      // the number of the step at which the mouse (or a finger) went down last
  var stood = null;      // what the lit field held when it was lit, at a step that writes over it
  function say(what, more) { player.postMessage(Object.assign({ nova: "lesson", say: what }, more), "*"); }
  function soon(ms) { return new Promise(function (go) { setTimeout(go, ms); }); }

  // what a body says, however it was come by: the same names in another order are the same
  function saying(body) {
    try {
      return JSON.stringify(JSON.parse(body), function (k, v) {
        return v && typeof v === "object" && !Array.isArray(v) ? Object.keys(v).sort().reduce(function (o, n) { o[n] = v[n]; return o; }, {}) : v;
      });
    } catch (e) { return body; }
  }

  // ---- what Nova's page script is given in place of the browser's: an address, and answers
  function to(address) { return new URL(address, here); }
  function go(address) {
    var at = to(address);
    if (at.pathname === here.pathname && at.search === here.search && at.hash && address !== here.href) return down(at.hash);
    if (gone) return;
    gone = true;
    say("go", { to: at.pathname + at.search + at.hash });
  }
  function down(hash) { var el = document.getElementById(decodeURIComponent(hash.slice(1))); if (el) el.scrollIntoView(); }
  var place = {
    get href() { return here.href; }, set href(address) { go(address); },
    get origin() { return here.origin; }, get protocol() { return here.protocol; }, get host() { return here.host; },
    get pathname() { return here.pathname; }, get search() { return here.search; }, get hash() { return here.hash; },
    assign: go, replace: go, reload: function () { go(here.href); }, toString: function () { return here.href; }
  };
  // what was not kept (a page that looks again now and then, the first letters of a search) is never answered: the page waits.
  // What asks Nova about the page as it is now (a check, a preview: /api/ with a body) gets an answer to those very words or none
  function ask(address, how) {
    how = how || {};
    var at = to(address), path = at.pathname + at.search, method = (how.method || "GET").toUpperCase();
    var dialog = new Headers(how.headers || {}).has("X-Modal");
    var fit = given.answers.filter(function (a) { return a.method === method && a.path === path && a.dialog === dialog; });
    var about = at.pathname.indexOf("/api/") === 0 && typeof how.body === "string" ? how.body : null;
    if (about !== null) fit = fit.filter(function (x) { return saying(x.body) === saying(about); });
    var a = about === null && fit.filter(function (x) { return !x.given; })[0] || fit.pop();
    if (!a) return new Promise(function () {});
    a.given = true;
    var res = new Response(a.status === 204 || a.status === 304 ? null : a.text, { status: a.status, headers: a.headers });
    Object.defineProperties(res, { url: { value: at.href }, redirected: { value: false } });
    return soon(0).then(function () { return res; });
  }

  // what Nova keeps in the browser (a column folded or opened) stays for the lesson, with the player: the frame can keep nothing
  var store = {
    getItem: function (k) { return Object.prototype.hasOwnProperty.call(given.kept, k) ? given.kept[k] : null; },
    setItem: function (k, v) { given.kept[k] = String(v); say("keep", { kept: given.kept }); },
    removeItem: function (k) { delete given.kept[k]; say("keep", { kept: given.kept }); }
  };

  // a form sent by a script tells nobody (no "submit"), and the frame may send none: it goes where the form says, like any other
  var sends = HTMLFormElement.prototype.submit;
  HTMLFormElement.prototype.submit = function () { if (this.target) sends.call(this); else go(this.action); };  // (a target: the page stays)

  // ---- the page
  function draw(m) {
    given = m;
    here = new URL(m.page.at, new URL(document.URL).origin);
    var doc = new DOMParser().parseFromString(m.page.html, "text/html"), root = document.documentElement;
    [].forEach.call(doc.documentElement.attributes, function (a) { root.setAttribute(a.name, a.value); });
    if (m.theme) root.setAttribute("data-theme", m.theme); else root.removeAttribute("data-theme");
    var base = document.createElement("base");  // the page's own relative addresses (?tab=history) are of the page
    base.href = here.href;
    document.head.append(base);
    document.title = doc.title;
    document.body.replaceWith(document.adoptNode(doc.body));
    columns(store);
    novaPage(place, ask, store, store);
    document.dispatchEvent(new Event("DOMContentLoaded"));
    if (here.hash) down(here.hash);
  }
  function columns(localStorage) { @COLUMNS@ }

  // ---- the step
  // the words a step writes over are selected, as Nova selects a name it proposes: what is written replaces them
  function take() { if (lit && stood !== null && lit.select && hands.held(lit) === stood) lit.select(); }
  function light(el) {
    dark();
    lit = el;
    el.setAttribute("data-lesson-here", "");
    if (step["do"] === "read") return;
    var hint = document.getElementById("lesson-hint") || document.createElement("p"), by = el.getAttribute("aria-describedby");
    hint.id = "lesson-hint"; hint.hidden = true; hint.textContent = step.say;
    document.body.append(hint);
    el.setAttribute("aria-describedby", by ? by + " lesson-hint" : "lesson-hint");
  }
  function dark() {
    if (!lit) return;
    lit.removeAttribute("data-lesson-here");
    var by = (lit.getAttribute("aria-describedby") || "").replace(/ ?lesson-hint$/, "");
    if (by) lit.setAttribute("aria-describedby", by); else lit.removeAttribute("aria-describedby");
    lit = null;
  }
  function inSight(el) {
    el.scrollIntoView({ block: "nearest", inline: "nearest" });   // (with room around it: ``FRAME_CSS``)
    var r = el.getBoundingClientRect(), over = r.width && document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
    if (over && !el.contains(over)) el.scrollIntoView({ block: "center", inline: "nearest" });   // under a bar that stays put
  }
  function wait(at, until) {  // what ``at`` names, once it is there; null when it never is
    var el = hands.find(at);
    return el || Date.now() > until ? Promise.resolve(el) : soon(50).then(function () { return wait(at, until); });
  }
  function settled(until) {  // once the page is not about to draw itself again: what is lit then stays where it is
    if (!document.querySelector("[data-redrawing]") || Date.now() > until) return Promise.resolve();
    return soon(50).then(function () { return settled(until); });
  }
  function look(next, quiet) {
    var turn = ++looking;
    step = next; open = false; stood = null;
    dark();
    if (step.if_shown && !hands.find(step.at)) { say("skip", { step: step.n }); return; }
    if (!step.at) { say("lit", { step: step.n }); return; }
    var until = Date.now() + 15000;
    settled(until).then(function () { return wait(step.at, until); }).then(function (el) {
      if (turn !== looking) return;
      if (!el) { say("lost", { step: step.n }); return; }
      light(el);
      if (step["do"] !== "read" && !quiet && el.getAttribute("role") !== "option") el.focus({ preventScroll: true });
      inSight(el);   // (once it has the focus: a box may open for that, and be larger)
      if (step["do"] === "type" && step.over) { stood = hands.held(el); take(); }
      say("lit", { step: step.n });
      stay(turn);
    });
  }
  function follow() { if (lit && !lit.isConnected) { var el = hands.find(step.at); if (el) light(el); } }
  function stay(turn) {  // the page may draw that part of itself again: the light stays on it
    setTimeout(function () {
      if (turn !== looking || open) return;
      follow();
      stay(turn);
    }, 200);
  }
  function did() {
    if (!lit) return;
    open = true;
    looking++;
    dark();
    say("did", { step: step.n });
  }
  // the steps of this page done before the one to light (a lesson gone back in): done again, at once
  function replay(steps) {
    return steps.reduce(function (before, s) {
      return before.then(function () { return s["do"] === "read" || s.if_shown && !hands.find(s.at) ? null : wait(s.at, Date.now() + 15000); })
        .then(function (el) { if (el) { acting = open = true; return hands.act(s, el).then(function () { return soon(0); }); } })
        .then(function () { acting = open = false; });
    }, Promise.resolve());
  }
  function show() {
    if (!lit || acting || open) return;
    var el = lit, s = step;
    acting = true;
    el.setAttribute("data-lesson-here", "again");
    soon(still.matches ? 0 : 700).then(function () { return hands.act(s, el, !still.matches); }).then(function () { did(); acting = false; });
  }

  // ---- what the person does: the lit thing takes it, and nothing else does
  function elsewhere(ev) {
    ev.preventDefault();
    ev.stopImmediatePropagation();
    if (open || acting) return;   // the page is busy with the step that was done
    if (lit) { inSight(lit); lit.removeAttribute("data-lesson-here"); void lit.offsetWidth; lit.setAttribute("data-lesson-here", "again"); }
    say("elsewhere");
  }
  function within(el) {  // the lit thing, what is in it, or its label
    follow();   // (drawn again just now: the press is on the new one)
    return !!lit && el instanceof Element && (lit.contains(el) || !!lit.labels && [].some.call(lit.labels, function (l) { return l.contains(el); }));
  }
  function onlyLit(ev) {
    if (!ev.isTrusted) return;
    var press = step && step["do"] === "press", at = step && step.n;
    if (ev.type === "click" && within(ev.target)) setTimeout(take, 0);   // (a press put the caret among the words)
    if (ev.type === "mousedown") began = at;
    else if (ev.detail > 0 && began !== null && began !== at) { ev.preventDefault(); ev.stopImmediatePropagation(); return; }   // it did the step before
    if (open && ev.target.form && ev.detail === 0) return;   // the browser's own press of a form's button, for Enter in a field
    if (open || acting || !within(ev.target)) { if (ev.type === "click") elsewhere(ev); else { ev.preventDefault(); ev.stopImmediatePropagation(); } return; }
    if (step["do"] === "file" && ev.type === "click") {   // the browser does not ask for a file of theirs
      ev.preventDefault();
      acting = true;
      hands.act(step, lit).then(function () { did(); acting = false; });
      return;
    }
    if (press && (ev.type === "click" || lit.getAttribute("role") === "option")) setTimeout(did, 0);
  }
  ["pointerdown", "keydown"].forEach(function (kind) {   // (Tab and the like only look around)
    window.addEventListener(kind, function (ev) { if (ev.isTrusted && !/^(?:Tab|Shift|Control|Alt|Meta)$/.test(ev.key)) say("touched"); }, true);
  });
  window.addEventListener("click", onlyLit, true);
  window.addEventListener("mousedown", onlyLit, true);
  window.addEventListener("pointerdown", function (ev) { if (ev.isTrusted && !within(ev.target)) ev.stopImmediatePropagation(); }, true);
  ["dragstart", "cancel"].forEach(function (kind) {   // (cancel: a dialog closed with Escape, or a phone's Back)
    window.addEventListener(kind, function (ev) { if (ev.isTrusted) { ev.preventDefault(); ev.stopImmediatePropagation(); } }, true);
  });
  window.addEventListener("keydown", function (ev) {
    if (!ev.isTrusted) return;
    if (ev.key === "Escape") { elsewhere(ev); return; }
    var on = ev.target, list = !!lit && lit.getAttribute("role") === "option", key = ev.key;
    var chosen = list && on.getAttribute("aria-activedescendant") === lit.id;   // picked from a list, the focus stays in the field
    // two presses that make no "click": Enter in a field that opens a list (the page takes the key, and sends no form), and Enter or
    // the space bar on what is already picked (the key is the press, and does nothing on the page)
    if ((key.length === 1 || key === "Backspace" || key === "Delete") && within(on)) take();
    var opens = key === "Enter" && on.getAttribute("role") === "combobox";
    var taken = (key === "Enter" || key === " ") && on.matches("input[type=radio]:checked");
    if ((opens || taken) && step && step["do"] === "press" && within(on) && !open && !acting) {
      if (taken) { ev.preventDefault(); ev.stopImmediatePropagation(); }
      setTimeout(did, 0);
      return;
    }
    if (key === "Enter" && (chosen || step && step["do"] === "send" && within(on)) && !open && !acting) { setTimeout(did, 0); open = !chosen; return; }
    if (list && key === "Enter" || (acting || open || !lit) && key !== "Tab") { elsewhere(ev); return; }
    if (list || key === "Tab") return;
    // a box of a graph takes these keys itself and makes no "click"
    if ((key === "Enter" || key === " ") && step["do"] === "press" && within(on) && on.matches("[data-node], [data-pick]")) setTimeout(did, 0);
    // no shortcut of Nova's, and nothing written beside the field
    if (on.matches("input, textarea, select, [contenteditable=true]") ? !within(on) : key.length === 1 && key !== " " || !within(on)) {
      ev.stopImmediatePropagation();
      if (key.length === 1 && key !== " ") ev.preventDefault();
    }
  }, true);
  window.addEventListener("submit", function (ev) { if (!open && !acting && !(step && step["do"] === "press" && within(ev.submitter))) elsewhere(ev); }, true);
  window.addEventListener("input", function (ev) {
    if (!acting && step && (step["do"] === "type" || step["do"] === "choose") && within(ev.target) && hands.typed(lit, step)) {
      if (step["do"] === "choose") open = true;   // (a form the choice sends follows at once: it goes through)
      setTimeout(did, 0);
    }
  }, true);
  // where the page would go by itself, after its own script had its say
  window.addEventListener("click", function (ev) {
    var a = ev.target.closest && ev.target.closest("a[href]");
    if (a && !ev.defaultPrevented) { ev.preventDefault(); go(a.href); }
  });
  window.addEventListener("submit", function (ev) {
    if (ev.defaultPrevented) return;
    ev.preventDefault();
    go(ev.target.action);
  });

  window.addEventListener("message", function (ev) {
    var m = ev.data;
    if (ev.source !== player || !m || m.nova !== "lesson") return;
    if (m.page && !given) {
      draw(m);
      replay(m.before).then(function () { say("drawn", { title: document.title }); });
    } else if (m.step) look(m.step, m.quiet);
    else if (m.show) show();
  });
  say("ready");
})();
"""

PLAYER_JS = r"""// Plays the lesson the page holds (nova/web/lesson_player.py).
(function () {
  "use strict";
  var given = JSON.parse(document.getElementById("lesson-given").textContent), steps = given.steps;
  var url = (window.NovaPfx || { url: String }).url, get = function (id) { return document.getElementById("lesson-" + id); };
  var stage = get("stage"), said = get("say"), aside = get("aside"), count = get("count");
  var back = get("back"), show = get("show"), next = get("next"), after = get("after");
  var n = -1;                      // the step the person is at
  var room = null, spare = null;   // the frame they see, and one made ready for the next page: {frame, warm, page, first, drawn, old}
  var did = false, gone = false;   // the step is done; its page went to another
  var over = false, lost = 0, kept = {};
  var play = get("play"), playing = false, timer = 0, paused = false;   // paused: by the press that is being handled

  function post(it, what) { what.nova = "lesson"; it.frame.contentWindow.postMessage(what, "*"); }  // "*": the frame has no origin to name
  function make() {
    var frame = document.createElement("iframe");
    frame.setAttribute("sandbox", "allow-scripts allow-forms");
    frame.setAttribute("aria-hidden", "true");
    frame.tabIndex = -1;
    frame.src = url(stage.dataset.frame);
    stage.append(frame);
    return { frame: frame };
  }
  // the page step k is on, with what was done there before it; the page before it stays in sight until this one is drawn
  function load(k) {
    var it = spare || make(), page = given.pages[steps[k].page];
    spare = null;
    if (room && room.drawn) it.old = room; else if (room) { it.old = room.old; room.frame.remove(); }
    room = it;
    it.page = steps[k].page;
    it.first = { page: { at: page.at, html: page.html }, answers: page.answers, theme: given.theme, kept: kept,
                 before: steps.filter(function (s) { return s.page === it.page && s.n < k; }) };
    if (it.warm) post(it, it.first);
  }
  function drawn(it, title) {
    it.drawn = true;
    if (it.old) it.old.frame.remove(); else said.textContent = said.textContent;   // the first words, read out now that the page is up
    it.old = null;
    it.frame.removeAttribute("aria-hidden");
    it.frame.removeAttribute("tabindex");
    it.frame.className = "on";
    it.frame.title = "Practice copy of Nova: " + title.split(" · ")[0];
    if (!spare) spare = make();
    light();
  }
  function light() {
    if (steps[n]["do"] !== "read" && !playing) room.frame.focus();
    post(room, { step: steps[n], quiet: playing });
  }
  // "Play": the step does itself once its words can be read, until the person presses something
  function itself() {
    clearTimeout(timer);
    if (!playing || stage.dataset.lit === undefined) return;
    if (document.activeElement === document.body) play.focus();   // (it went with the page before)
    timer = setTimeout(function () { if (steps[n]["do"] === "read") on(); else post(room, { show: true }); },
      stage.dataset.pace * (steps[n].say.split(/\s+/).length + 4));
  }
  function run(go) {
    playing = go;
    play.textContent = go ? "Pause" : "Play";
    aside.textContent = "";
    itself();
  }
  function touched(ev) {
    if (!playing || ev && (ev.target === play || /^(?:Tab|Shift|Control|Alt|Meta)$/.test(ev.key))) return;
    run(false);
    paused = true;
    aside.textContent = "Paused. Do this step yourself, or press Play to go on.";
  }
  function at(k) {
    var step = steps[k], read = step["do"] === "read", real = steps.filter(function (s) { return !s.if_shown; });
    var stay = k === n + 1 && !gone && !!room && room.drawn && room.page === step.page;
    n = k; did = gone = paused = false;
    delete stage.dataset.lit;
    said.textContent = step.say;
    aside.textContent = "";
    // (a step that is only there on a small window has no number: the next is the first)
    count.textContent = step.if_shown ? "" : "Step " + real.filter(function (s) { return s.n <= k; }).length + " of " + real.length;
    back.disabled = k === 0;
    show.hidden = read;
    next.hidden = !read;
    next.textContent = k === steps.length - 1 ? "Finish" : "Next";
    if (read && !playing) next.focus();
    if (stay) light(); else load(k);
  }
  function on() {  // from a step that is done to the next one, once its page is there
    if (n === steps.length - 1) finish();
    else if (steps[n + 1].page === room.page || gone) at(n + 1);
  }
  function finish() {
    over = true;
    run(false);
    delete stage.dataset.lit;
    said.textContent = "That is the whole lesson. Nothing you did in it was kept.";
    count.textContent = "Done";
    aside.textContent = "";
    back.hidden = show.hidden = next.hidden = play.hidden = true;
    after.hidden = false;
    after.querySelector("a").focus();
    fetch(url(given.finished), { method: "POST", credentials: "same-origin" }).catch(function () { /* it is only not marked as done */ });
  }

  window.addEventListener("message", function (ev) {
    var m = ev.data, it = [room, spare].filter(function (x) { return x && x.frame.contentWindow === ev.source; })[0];
    if (!it || !m || m.nova !== "lesson") return;
    if (m.say === "ready") {
      if (it.warm) { it.frame.remove(); if (it === spare) spare = null; else { room = null; load(n); } return; }  // it left its page
      it.warm = true;
      if (it.first) post(it, it.first);
    } else if (it !== room || over) return;
    else if (m.say === "drawn") drawn(it, String(m.title));
    else if (m.say === "keep") kept = m.kept;
    else if (m.say === "go") { gone = true; if (did) on(); }
    else if (m.say === "touched") touched();
    else if (m.say === "elsewhere" && paused) paused = false;   // (the press that stopped it)
    else if (m.say === "elsewhere") aside.textContent = (steps[n]["do"] === "read" ? "Nothing to press there: press " + next.textContent + "."
      : "Not there: use the part that is lit.") + (/\s$/.test(aside.textContent) ? "" : "\u00a0");  // (read out again each time)
    else if (m.step !== n) return;
    else if (m.say === "lit") {   // (the page is there, and waits for the person)
      stage.dataset.lit = n;
      if (steps[n]["do"] === "read" && !playing) next.focus();   // (a form the page opened may have taken the focus to read)
      itself();
    }
    else if (m.say === "did") { did = true; on(); }
    else if (m.say === "skip") at(n + 1);
    else if (m.say === "lost" && lost++ < 2) load(n);
    else if (m.say === "lost") {   // never seen: the pages are kept as Nova draws them (tests/test_lessons.py). Nobody is left standing
      run(false);
      aside.textContent = "This step cannot be shown here. Press Next to go on.";
      gone = true;
      show.hidden = true;
      next.hidden = false;
    }
  });
  back.addEventListener("click", function () {
    var k = n - 1;
    while (k > 0 && steps[k].if_shown) k--;
    at(k);
  });
  show.addEventListener("click", function () { aside.textContent = ""; if (room.drawn) post(room, { show: true }); });
  next.addEventListener("click", on);
  play.addEventListener("click", function () { run(!playing); });
  ["pointerdown", "keydown"].forEach(function (kind) { document.addEventListener(kind, touched, true); });
  get("again").addEventListener("click", function () { over = false; after.hidden = true; back.hidden = play.hidden = false; at(0); });
  at(0);
})();
"""

PLAYER_CSS = """
body.lesson{display:flex;flex-direction:column;height:100vh;height:100dvh;background:var(--sunken)}
.lesson-bar{flex:none;display:grid;grid-template-columns:minmax(0,1fr) auto;gap:4px 16px;padding:8px 16px;background:var(--raised);
border-bottom:3px solid var(--warning)}
.lesson-bar h1{margin:0;font-size:14px;line-height:20px}
.lesson-bar p{margin:0}
.lesson-head{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 12px}
#lesson-say{font-size:16px;line-height:24px;font-weight:600;min-height:24px}
#lesson-aside{min-height:20px;color:var(--danger-fg)}
.lesson-acts{display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:flex-end;align-self:center;grid-row:1/span 2;grid-column:2}
.lesson-acts>span{display:contents}
#lesson-stage{position:relative;flex:1;min-height:0;background:var(--bg)}
#lesson-stage iframe{position:absolute;inset:0;width:100%;height:100%;border:0;background:var(--bg);visibility:hidden}
#lesson-stage iframe.on{visibility:visible}
@media (max-width:640px){.lesson-bar{grid-template-columns:minmax(0,1fr);padding:8px 12px}
.lesson-acts{grid-row:auto;grid-column:1;justify-content:flex-start}#lesson-aside{min-height:0}.lesson-note{font-size:12px;line-height:16px}}
"""


@functools.cache
def _frame() -> tuple[str, str]:
    """The frame's document and its policy. It is the same for every lesson and everyone, and holds all it needs: the fonts are in
    the styles, the node graph (which draws a workflow) is in the script, and the page script is a function that is given its
    ``location`` and ``fetch``."""
    css = re.sub(r"url\(fonts/([\w.-]+)\)", lambda m: "url(data:font/woff2;base64,"
                 + base64.b64encode((assets.FONT_DIR / m[1]).read_bytes()).decode() + ")", assets.CSS) + FRAME_CSS
    columns = assets.COLS_BOOT.replace("@HASNAV@", '!!document.querySelector(".shell.has-subnav")')
    script = (assets.vendor_scripts()["nodegraph.js"].decode() + "\n;\n" + HANDS_JS + "function novaPage(location, fetch, localStorage, sessionStorage) {\n" + assets.JS + "\n}\n" + FRAME_JS.replace("@COLUMNS@", columns))
    script = re.sub(r"<(?=/?script|!--)", r"\\x3c", script, flags=re.I)   # nothing in it ends the element it is in
    page = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, '
            f'initial-scale=1"><title>Lesson</title><style>{css}</style></head><body><script>{script}</script></body></html>')
    # 'unsafe-inline': the kept pages carry style attributes. A style can load nothing here
    policy = (f"default-src 'none'; script-src {_source(script)}; style-src 'unsafe-inline'; font-src data:; img-src data:; "
              "form-action 'none'; frame-ancestors 'self'; sandbox allow-scripts allow-forms")
    return page, policy


@functools.cache
def frame_path() -> str:
    page, policy = _frame()
    return FRAME_AT + hashlib.sha256((page + policy).encode()).hexdigest()[:20]


def frame() -> tuple[dict, bytes]:
    """The frame, served at ``frame_path``, and the headers that seal it. ``allow-forms``: a browser tells a page script of a form
    being sent only where forms may be; ``form-action 'none'`` then sends none."""
    page, policy = _frame()
    return {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "private, max-age=31536000, immutable",
            "Content-Security-Policy": policy, "Connection-Allowlist": "()"}, page.encode()


def page_script() -> str:
    from .prefix import JS_SHIM
    return JS_SHIM + PLAYER_JS


def as_data(given: dict) -> str:
    """``given`` as JSON inside a page's ``<script type="application/json">``, which nothing in it ends."""
    return json.dumps(given).replace("<", "\\u003c")
