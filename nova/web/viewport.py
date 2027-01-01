"""The sealed frame: the one place where Nova runs JavaScript that a model or a person wrote (#511).

The code draws a picture of rows its reader may read, so it must be able to send them nowhere. It runs in a worker,
inside a frame, inside a page of Nova's, and each has its part:

- **The worker** runs the code. It has no document, so no link, form, window or WebRTC, and it can be ended while it
  loops, which a frame cannot: a loop in a frame freezes the page around it, its Stop button too. ``WORKER_JS`` also takes
  away all the browser gives a worker (``fetch``, ``Worker``, ``indexedDB``) before the code runs, and leaves it JavaScript
  itself (``KEEP``).
- **The frame** runs only ``FRAME_JS``. It keeps in its window only what it uses (``USED``), starts the worker, and draws
  what the code returns part by part, from a list of shapes (``TAGS``, ``ATTRS``), so no address is ever taken from it. ``frame``
  sends it with the policy the worker inherits: nothing loads, nothing connects, and it has no origin, so no cookie or storage of
  Nova's.
- **The page** has a policy too (``around``): its frames stay on Nova's own address. ``PAGE_JS`` puts the frame in the
  page, gives it the rows, and hears four things only: "ready", a height, an error's kind and line, and "open row N".

A Content-Security-Policy alone does not hold in the frame's own document: Chrome still looks up a ``dns-prefetch``, opens
a ``preconnect``, fetches a ``prerender`` and lets WebRTC out. ``Connection-Allowlist`` closes those where the browser knows
it; the worker has nothing to ask for them with, so it does not rest on that header. ``tests/test_sealed_frame.py`` tries each
way out, in Chrome.

Tried in Chrome and in Firefox 162: a picture's code reaches nothing there. The frame's second wall, for a fault in the first, is
fullest in Chrome. Safari is not tried.

The code defines ``draw({rows, data, width, rowOf})`` and returns the picture as ``{tag: "svg", attrs, children}``. It is given the rows of
the first request as ``rows``, those of each by its name in ``data``, the room in px, and ``rowOf(r)``: the number of a row, which a shape
says as ``row`` to open that row's record. D3 and Observable Plot are there as ``d3`` and ``Plot`` for code that names one (``library``): the
page fetches them and the worker runs them after it was emptied, so they can do no more than the code can."""

from __future__ import annotations

import base64
import hashlib
import json
import re

from . import prefix as prefixmod
from ..integrations import tapas
from .assets import vendor_url
from .records_pages import Download

FRAME_PATH = "/static/viewport/frame"
SCRIPT_PATH = "/static/viewport.js"

MAX_ROWS = 5000          # rows given to the code; past it the page says so
MAX_HEIGHT = 4000        # of the frame, in px; a taller picture scrolls in it
MAX_TEXT = 5_000_000     # characters of a picture, as JSON
MAX_PARTS = 50_000       # shapes and texts in a picture
MAX_DEPTH = 100          # shapes one inside another

# What went wrong, as the page and (later) a model are told it: JavaScript's own names, and two of the frame's. Never the
# error's message, which could hold a value out of a row.
KINDS = ("Error", "EvalError", "RangeError", "ReferenceError", "SyntaxError", "TypeError", "URIError", "NoPicture", "TooBig")

# The names left in the worker: JavaScript itself, and nothing of the browser's.
KEEP = ("AggregateError Array ArrayBuffer BigInt BigInt64Array BigUint64Array Boolean DataView Date Error EvalError "
        "Float32Array Float64Array Function Infinity Int16Array Int32Array Int8Array Intl Iterator JSON Map Math NaN Number "
        "Object Promise Proxy RangeError ReferenceError Reflect RegExp Set String Symbol SyntaxError TypeError URIError "
        "Uint16Array Uint32Array Uint8Array Uint8ClampedArray WeakMap WeakSet decodeURI decodeURIComponent encodeURI "
        "encodeURIComponent globalThis isFinite isNaN parseFloat parseInt self undefined").split()

# The names left in the frame's own window: those, and what ``FRAME_JS`` draws with.
USED = [*KEEP, "Blob", "URL", "Worker", "document", "window"]

# The shapes a picture is made of. None loads anything, and none takes an address: no a, image, use, style or script.
TAGS = ("svg g path rect circle ellipse line polyline polygon text tspan title desc defs linearGradient radialGradient stop "
        "clipPath").split()
ATTRS = ("id x y x1 y1 x2 y2 cx cy r rx ry fx fy dx dy width height d points viewBox preserveAspectRatio transform pathLength "
         "textLength lengthAdjust offset gradientUnits gradientTransform spreadMethod clipPathUnits fill fill-opacity "
         "fill-rule stroke stroke-width stroke-opacity stroke-dasharray stroke-dashoffset stroke-linecap stroke-linejoin "
         "stroke-miterlimit opacity color stop-color stop-opacity clip-path clip-rule font-family font-size font-weight "
         "font-style font-variant text-anchor dominant-baseline alignment-baseline baseline-shift letter-spacing "
         "word-spacing text-decoration vector-effect shape-rendering paint-order visibility").split()

# Before the code, in the worker, all on one line: statements end with ";", and there is no "//" comment. The code can post nothing
# itself; what it returns goes out as text, and only the frame reads it. ``before``: the lines that are not the code's (this one, and the
# library's), so that an error is said by the line of the code it came through.
WORKER_JS = """
{
  const post = self.postMessage.bind(self), listen = self.addEventListener.bind(self), text = JSON.stringify;
  const keep = new Set(@KEEP@);
  for (let at = self; at !== Object.prototype; at = Object.getPrototypeOf(at)) {
    for (const name of Object.getOwnPropertyNames(at)) if (!keep.has(name)) Reflect.deleteProperty(at, name);
  }
  self.console = Object.freeze(Object.fromEntries(["debug", "error", "info", "log", "table", "warn"].map((n) => [n, () => {}])));
  Error.stackTraceLimit = 50;
  listen("message", async (ev) => {
    const { rows, parts, width, before } = ev.data, number = new Map(rows.map((r, i) => [r, i])), data = {};
    let from = 0;
    for (const [name, many] of parts) data[name] = rows.slice(from, from += many);
    try {
      if (typeof draw !== "function") post({ kind: "NoPicture" });
      else post(text(await draw({ rows: parts.length ? data[parts[0][0]] : rows, data, width, rowOf: (r) => number.get(r) })));
    } catch (e) {
      const at = [...String(e && e.stack).matchAll(/blob:[^\\s)]*?:(\\d+):\\d+/g)].map((m) => m[1] - before).find((n) => n > 0);
      post({ kind: String(e && e.name), line: at || 0 });
    }
  }, { once: true });
}
"""

FRAME_CSS = """html { overflow-x: hidden; background: #fff; } body { margin: 0; font: 14px/1.4 system-ui, sans-serif; }
#picture > svg { display: block; max-width: 100%; height: auto; } [tabindex] { cursor: pointer; }"""

FRAME_JS = r"""
(function () {
  "use strict";
  var SVG = "http://www.w3.org/2000/svg", BEFORE = @WORKER@;
  var TAGS = new Set(@TAGS@), ATTRS = new Set(@ATTRS@), KINDS = new Set(@KINDS@);
  var place = document.getElementById("picture"), page = window.parent;
  var worker = null, begun = false, lines = 0, rows = 0, parts = 0, height = 0;

  // before anything else runs here: the frame's document keeps nothing it has no use for
  var USED = new Set(@USED@);
  Object.getOwnPropertyNames(window).forEach(function (name) { if (!USED.has(name)) Reflect.deleteProperty(window, name); });

  // "*": this document has no origin to name the page by, and its policy lets only a page of Nova's frame it
  function say(what) { what.nova = "viewport"; page.postMessage(what, "*"); }
  function end() {
    if (!worker) return;
    worker.onmessage = worker.onerror = null;
    worker.terminate();
    worker = null;
  }
  function failed(kind, line) {
    end();
    say({ say: "error", kind: KINDS.has(kind) ? kind : "Error",
          line: Number.isInteger(line) && line >= 1 && line <= lines ? line : null });
  }
  function sayHeight() {
    var now = Math.min(@MAX_HEIGHT@, Math.max(1, Math.ceil(place.getBoundingClientRect().height)));
    if (now !== height) say({ say: "height", height: height = now });
  }

  // a colour, a number, a path; of what is written name(...), only these, so never an address (an escaped url( has its bracket too)
  function plain(value) {
    return (typeof value === "string" || typeof value === "number")
      && !String(value).replace(/\b(?:rgba?|hsla?|translate|scale|rotate|skew[XY]|matrix)\(|\burl\(#[\w-]+\)/g, "").includes("(");
  }
  function opens(el, row) {
    el.setAttribute("tabindex", "0");
    el.setAttribute("role", "link");
    el.addEventListener("click", function (ev) { ev.stopPropagation(); say({ say: "open", row: row }); });
    el.addEventListener("keydown", function (ev) { if (ev.key === "Enter") { ev.stopPropagation(); say({ say: "open", row: row }); } });
  }
  function build(node, depth) {
    if (++parts > @MAX_PARTS@ || depth > @MAX_DEPTH@) throw new RangeError();
    if (typeof node === "string" || typeof node === "number") return document.createTextNode(node);
    if (!node || !TAGS.has(node.tag)) return null;
    var el = document.createElementNS(SVG, node.tag), attrs = node.attrs || {};
    Object.keys(attrs).forEach(function (name) {
      if (ATTRS.has(name) && plain(attrs[name])) el.setAttribute(name, attrs[name]);
    });
    if (Number.isInteger(node.row) && node.row >= 0 && node.row < rows) opens(el, node.row);
    if (Array.isArray(node.children)) node.children.forEach(function (child) {
      var made = build(child, depth + 1);
      if (made) el.append(made);
    });
    return el;
  }
  // the worker's one answer: nothing of the code runs after it
  function answered(ev) {
    var got = ev.data, tree = null, picture = null;
    end();
    if (got && typeof got === "object") return failed(got.kind, got.line);
    if (typeof got === "string" && got.length > @MAX_TEXT@) return failed("TooBig");
    try { tree = JSON.parse(got); } catch (e) { /* no picture */ }
    if (!tree || tree.tag !== "svg") return failed("NoPicture");
    try { picture = build(tree, 0); } catch (e) { return failed("TooBig"); }
    place.replaceChildren(picture);
    sayHeight();
    window.addEventListener("resize", sayHeight);
    say({ say: "ready" });
  }

  window.addEventListener("message", function (ev) {
    var given = ev.data, code = "", before = 1;
    if (begun || ev.source !== page || !given || typeof given.code !== "string" || typeof given.library !== "string"
        || !Array.isArray(given.rows) || !Array.isArray(given.parts)) return;
    begun = true;
    lines = given.code.split("\n").length;
    rows = given.rows.length;
    // the comment that names a source map goes: the reader's developer tools, when open, would fetch it
    code = BEFORE + "\n" + given.library + "\n" + given.code.replace(/source(?:Mapping)?URL/g, "");
    before += given.library.split("\n").length;
    worker = new Worker(URL.createObjectURL(new Blob([code], { type: "text/javascript" })));
    worker.onmessage = answered;
    worker.onerror = function (ev) {  // the code cannot be read, or stops before draw is called
      ev.preventDefault();
      failed((/\w*Error/.exec(ev.message) || [])[0], ev.lineno - before);
    };
    worker.postMessage({ rows: given.rows, parts: given.parts, width: place.clientWidth, before: before });
  });
})();
"""

PAGE_JS = r"""// The page's side of the sealed frame (nova/web/viewport.py). NovaViewport.show(box, given) draws in the element ``box``:
// given.code (JavaScript that defines draw({rows, data, width, rowOf}) and returns {tag: "svg", attrs, children}; a shape with
// ``row: 3`` opens row 3), given.rows, given.parts ([name, how many rows] of each request, when there are several: their rows
// are in ``rows`` one after another), given.library (the address of what the code is written with, or ""), given.title, and
// onReady(), onError(kind, line), onOpen(row). It returns {stop}.
(function () {
  "use strict";
  var KINDS = @KINDS@;
  function whole(n, from, to) { return Number.isInteger(n) && n >= from && n <= to; }

  // one of the four, with its own parts and no other, each within its bounds
  function known(data, lines, rows) {
    if (!data || data.nova !== "viewport") return false;
    var parts = Object.keys(data).sort().join();
    if (data.say === "ready") return parts === "nova,say";
    if (data.say === "height") return parts === "height,nova,say" && whole(data.height, 1, @MAX_HEIGHT@);
    if (data.say === "error") return parts === "kind,line,nova,say" && KINDS.indexOf(data.kind) >= 0
      && (data.line === null || whole(data.line, 1, lines));
    if (data.say === "open") return parts === "nova,row,say" && whole(data.row, 0, rows - 1);
    return false;
  }
  function why(kind, line) {
    if (kind === "NoPicture") return "The code gave no picture.";
    if (kind === "TooBig") return "The picture is too big to show.";
    return "The picture could not be drawn: " + kind + (line ? " on line " + line : "") + ".";
  }

  function show(box, given) {
    var code = String(given.code), lines = code.split("\n").length, rows = given.rows.slice(0, @MAX_ROWS@);
    var all = given.rows.length, sent = false, drawn = false, url = (window.NovaPfx || { url: String }).url;
    var library = given.library ? fetch(url(given.library), { credentials: "same-origin" }).then(function (res) {
      if (!res.ok) throw new Error();
      return res.text();
    }) : Promise.resolve("");
    var note = document.createElement("p"), button = document.createElement("button"), frame = document.createElement("iframe");
    var few = all > rows.length ? "Only the first " + rows.length.toLocaleString("en") + " of " + all.toLocaleString("en") + " rows are drawn." : "";
    function end(words) {
      window.removeEventListener("message", hear);
      frame.remove();  // the frame's worker ends with it, in a loop or not
      button.remove();
      note.textContent = words;
    }
    function hear(ev) {
      var data = ev.data;
      if (!frame.isConnected) { window.removeEventListener("message", hear); return; }  // the page has put something else there
      if (ev.source !== frame.contentWindow || ev.origin !== "null" || !known(data, lines, rows.length)) return;
      if (data.say === "height") frame.style.height = data.height + "px";
      else if (data.say === "ready" && !drawn) {
        drawn = true;
        button.remove();
        note.textContent = few;
        if (given.onReady) given.onReady();
      } else if (data.say === "error" && !drawn) {
        end(why(data.kind, data.line));
        if (given.onError) given.onError(data.kind, data.line);
      } else if (data.say === "open" && drawn && given.onOpen) given.onOpen(data.row);
    }

    note.setAttribute("role", "status");
    button.type = "button";
    button.className = "secondary";
    button.textContent = "Stop";
    button.addEventListener("click", function () { end("Stopped."); });
    frame.setAttribute("sandbox", "allow-scripts");
    frame.title = given.title || "Picture";
    frame.style.cssText = "display:block;width:100%;height:150px;border:0";
    frame.addEventListener("load", function () {
      if (sent) { end("Stopped: the picture tried to leave its frame."); return; }
      sent = true;
      library.then(function (text) {
        // "*": the frame has no origin to name. The page's policy keeps it on Nova's address, and nothing was given to it yet
        if (frame.isConnected) frame.contentWindow.postMessage({ code: code, library: text, rows: rows, parts: given.parts || [] }, "*");
      }, function () { if (frame.isConnected) end("The picture could not be drawn: what its code is written with did not load."); });
    });
    frame.src = url("@FRAME_PATH@");
    window.addEventListener("message", hear);
    note.textContent = "Drawing… " + few;
    box.replaceChildren(note, button, frame);
    return { stop: function () { end("Stopped."); } };
  }
  window.NovaViewport = { show: show };
})();
"""


def _filled(script: str) -> str:
    """A script with the lists and limits above in it (``@NAME@``), as JSON that cannot end a ``<script>``."""
    before = " ".join(line.strip() for line in WORKER_JS.replace("@KEEP@", json.dumps(KEEP)).splitlines())
    for name, value in (("WORKER", before), ("USED", USED), ("TAGS", TAGS), ("ATTRS", ATTRS), ("KINDS", KINDS), ("MAX_ROWS", MAX_ROWS),
                        ("MAX_HEIGHT", MAX_HEIGHT), ("MAX_TEXT", MAX_TEXT), ("MAX_PARTS", MAX_PARTS), ("MAX_DEPTH", MAX_DEPTH)):
        script = script.replace(f"@{name}@", json.dumps(value).replace("<", "\\u003c"))
    return script.replace("@FRAME_PATH@", FRAME_PATH)


def _source(text: str) -> str:
    """The policy's name for one script or style: its hash, so nothing else runs or styles there."""
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode() + "'"


def library(code: str) -> str:
    """The address of what ``code`` is written with (D3 and Observable Plot), or "" when it names neither."""
    return vendor_url("drawing.js") if re.search(r"\b(?:d3|Plot)\b", code) else ""


def page_script() -> str:
    """The script of a page that shows a sealed frame, served at ``SCRIPT_PATH``."""
    return _filled(PAGE_JS)


def frame() -> tuple[dict, bytes]:
    """The frame's document, served at ``FRAME_PATH``, and the headers that seal it. It holds no data and is the same for
    everyone. ``sandbox`` is said here as well as on the frame, so the address opened by itself is sealed too."""
    script = _filled(FRAME_JS)
    page = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Picture</title><style>{FRAME_CSS}</style></head>'
            f'<body><div id="picture"></div><script>{script}</script></body></html>')
    policy = (f"default-src 'none'; script-src {_source(script)}; style-src {_source(FRAME_CSS)}; worker-src blob:; "
              "base-uri 'none'; form-action 'none'; frame-ancestors 'self'; sandbox allow-scripts")
    return {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-cache", "Content-Security-Policy": policy,
            "Connection-Allowlist": "()"}, page.encode()


def around(page: str, prefix: str, reaches: list = ()) -> Download:
    """A page of Nova's that shows a sealed frame, with the policy that keeps its frames on Nova's own address. Every page
    that calls ``NovaViewport.show`` is sent through here. A page with a policy is left alone on its way out
    (``prefix.on_the_way_out``, ``App.not_framed``), so its prefix, and who may frame it, are said here.

    ``reaches``: the addresses an installed connector declares, where the page shows what it serves: what the page may then
    load, connect to and frame is Nova's own and these, and nothing else."""
    if tapas.enabled():
        page = prefixmod.into_page(page, prefix)
    policy = "frame-src 'self'; frame-ancestors 'self'"
    if reaches:
        to = " ".join(reaches)
        policy = (f"frame-src 'self' {to}; frame-ancestors 'self'; connect-src 'self' {to}; img-src 'self' data: blob: {to}; "
                  f"media-src 'self' blob: {to}; font-src 'self' data: {to}; form-action 'self' {to}; object-src 'none'")
    return Download(({"Content-Type": "text/html; charset=utf-8", "Content-Security-Policy": policy}, page.encode()))
