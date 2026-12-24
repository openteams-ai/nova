// The node graph: boxes with ports, wires between them, drawn left to right, to read and to look around in, and, only
// when the page asks (`onConnect`), to draw wires in. It knows nothing of what the boxes stand for and changes nothing
// itself: it says what was done and the page gives it new data. It takes plain data and gives back a small handle:
//
//   window.NovaNodeGraph.create(el, {nodes, edges, label, skip, selected, onPick, onConnect, onDelete, storageKey})
//     -> {update(props), focus(pick), destroy()}
//
// The shapes of a node and a wire are in nova/web/vendor/README.md. Every text is rendered as text, never as markup.
// The layout is dagre's (the ways forward), with the ways back in lanes of their own under the graph; the drawing,
// panning, zooming, dragging and the minimap are React Flow's. The looks are the page's stylesheet's (.ng-*); only
// React Flow's own stylesheet and the few rules its behaviour needs are in this file.
import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { createRoot } from "react-dom/client";
import {
  Background, ControlButton, Controls, Handle, MiniMap, Position, ReactFlow, ReactFlowProvider, useKeyPress, useReactFlow, useViewport,
} from "@xyflow/react";
import dagre from "@dagrejs/dagre";
import flowCss from "@xyflow/react/dist/style.css";

// one finger up and down scrolls the page (React Flow's stylesheet takes every touch for itself)
const OWN_CSS = `
.ng{position:relative;width:100%}
.ng .react-flow__renderer,.ng .react-flow__pane{touch-action:pan-y}
.ng-defs{position:absolute;width:0;height:0;overflow:hidden}
.ng .ng-name>*{pointer-events:all}
.ng .react-flow__minimap-node.ng-name{display:none}
.ng .react-flow__handle.ng-port.connectable{touch-action:none}
.ng .ng-port.connectable::after{content:"";position:absolute;inset:-11px;border-radius:50%}
.ng .ng-skip{position:absolute;left:8px;top:8px;z-index:50}
.ng .ng-skip:not(:focus){width:1px;height:1px;padding:0;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
.ng-after{position:absolute;left:0;bottom:0;width:1px;height:1px;outline:none}
`;

const COLUMNS = 80;  // dagre's gap between ranks; it gives half of it to the gap on each side of a wire's name
const TIGHT = 40;  // the least of that gap in a graph that is drawn in, so a small one is seen whole
const PILL_H = 22, PILL_TEXT = 210, PORT = 6, LANE = 30, STUB = "\u0000stub:";
const ZOOM = { min: 0.1, max: 2, fit: 0.75, wide: 1, narrow: 0.8 };  // fit: the least zoom the whole graph is opened at
const PAD = { top: 52, right: 20, bottom: 24, left: 20 };  // room for the buttons above the drawing
const NARROW = 700;  // a graph narrower than this has no minimap, a lower box and a smaller first zoom
// the box's height: at most `fitted` when the whole graph is seen, `long` when only its start is, `narrow` for either
const HEIGHT = { min: 320, fitted: 760, long: 560, narrow: 440, window: 0.8 };
const MAP = { w: 160, h: 96, gap: 20 };  // the overview, and the room it takes with its margin
const NONE = [];

// ---------------------------------------------------------------------------------------------------------- layout
const FAMILY = "'Geist Variable', system-ui, sans-serif";  // the font names are measured in
let ctx;
function textWidth(t, font) {
  if (ctx === undefined) { try { ctx = document.createElement("canvas").getContext("2d"); } catch (e) { ctx = null; } }
  if (!ctx) return String(t).length * 7;
  ctx.font = font;
  return ctx.measureText(String(t)).width;
}

function pillWidth(e) {
  if (!e.text) return 0;
  let w = Math.min(PILL_TEXT, textWidth(e.text, `600 12px ${FAMILY}`)) + 20;
  if (e.num) w += Math.max(16, textWidth(e.num, `800 12px ${FAMILY}`) + 8) + 5;
  if (e.auto) w += textWidth("AUTO", `800 12px ${FAMILY}`) + 5;
  if (e.count) w += 14 + 4 + textWidth(String(e.count), `700 12px ${FAMILY}`) + 5;
  return Math.ceil(w);
}

// the ways back: the given ones, or (when the data says nothing) those to a box already on the path
function waysBack(nodes, edges) {
  if (edges.some((e) => e.back !== undefined)) return new Set(edges.filter((e) => e.back || e.from === e.to).map((e) => e.id));
  const out = new Map(nodes.map((n) => [n.id, []]));
  for (const e of edges) if (e.to != null && out.has(e.from) && out.has(e.to)) out.get(e.from).push(e);
  const back = new Set(), seen = new Set(), path = new Set();
  const walk = (v) => {
    seen.add(v); path.add(v);
    for (const e of out.get(v)) { if (path.has(e.to)) back.add(e.id); else if (!seen.has(e.to)) walk(e.to); }
    path.delete(v);
  };
  for (const n of nodes) if (!seen.has(n.id)) walk(n.id);
  return back;
}

// Where everything goes. The ways forward are laid out by dagre, each with room for its name; the ways back are not
// counted. Columns are dagre's ranks: a wire runs straight across each column it passes (where dagre kept room for
// it) and turns only in the gaps between columns, so it never runs through a box.
function arrange(nodes, edges, tight) {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const real = edges.filter((e) => byId.has(e.from) && (e.to == null || byId.has(e.to)));
  const back = waysBack(nodes, real);
  // `tight`: each way back keeps 7 px of a gap to itself, whichever gap it takes, up to the usual width
  const between = tight ? clamp(24 + 14 * back.size, TIGHT, COLUMNS) : COLUMNS;
  // a box no wire leads to or leaves is not part of the flow: it stands under it (the first box is the start, and stays)
  const wired = new Set(real.flatMap((e) => [e.from, e.to]));
  const loose = new Set(nodes.filter((n, i) => i && !wired.has(n.id)).map((n) => n.id));
  const flowing = nodes.filter((n) => !loose.has(n.id));
  const g = new dagre.graphlib.Graph({ multigraph: true });
  g.setGraph({ rankdir: "LR", nodesep: 28, edgesep: 24, ranksep: between });
  g.setDefaultEdgeLabel(() => ({}));
  for (const n of flowing) g.setNode(n.id, { width: n.w, height: n.h });
  const pills = new Map(real.map((e) => [e.id, pillWidth(e)]));
  const forward = real.filter((e) => !back.has(e.id));
  for (const e of forward) {
    const to = e.to == null ? STUB + e.id : e.to, w = pills.get(e.id);
    if (e.to == null) g.setNode(to, { width: 1, height: 1 });
    g.setEdge(e.from, to, { width: w, height: w ? PILL_H : 0, labelpos: "c", weight: w ? 1 : 2 }, e.id);
  }
  dagre.layout(g);

  const cols = new Map();  // by the middle of the column: how far its boxes and names reach to each side
  const widen = (x, half) => {
    const k = Math.round(x), c = cols.get(k) || { x, lo: x, hi: x };
    c.lo = Math.min(c.lo, x - half); c.hi = Math.max(c.hi, x + half);
    cols.set(k, c);
    return c;
  };
  const at = {}, column = {};
  let bottom = 0;
  for (const n of flowing) {
    const p = g.node(n.id);
    at[n.id] = { x: p.x - n.w / 2, y: p.y - n.h / 2 };
    column[n.id] = widen(p.x, n.w / 2);
    bottom = Math.max(bottom, p.y + n.h / 2);
  }
  const routes = new Map();
  for (const e of forward) {
    const to = e.to == null ? STUB + e.id : e.to, label = g.edge(e.from, to, e.id);
    const from = g.node(e.from).x, end = g.node(to).x;
    const through = label.points.slice(1, -1).filter((p) => p.x > from + 1 && p.x < end - 1);
    for (const p of through) { widen(p.x, 0); bottom = Math.max(bottom, p.y + PILL_H / 2); }
    const r = { through };
    if (pills.get(e.id)) { r.pill = { x: label.x, y: label.y }; widen(label.x, pills.get(e.id) / 2); }
    if (e.to == null) { const p = g.node(to); column[to] = widen(p.x, 1); r.end = { x: p.x, y: p.y }; }
    routes.set(e.id, r);
  }

  // where each way forward turns: in the middle of the gap, but the ones that go far up or down the same gap turn beside
  // each other, or two that end at one box would lie on each other. Of two that end at one box the nearest turns first,
  // of two that leave one box the one that goes farthest: so they do not cross
  const turns = new Map();
  for (const e of forward) {
    const r = routes.get(e.id), end = g.node(e.to == null ? STUB + e.id : e.to);
    let x = column[e.from].hi, y = g.node(e.from).y;
    const turn = (x1, y1) => {
      const t = { m: (x + x1) / 2, w: x1 - x, y, y1 }, k = `${Math.round(x)} ${y1 > y}`;
      if (Math.abs(y1 - y) > 2 * PILL_H) turns.set(k, [...(turns.get(k) || []), t]);
      return t;
    };
    r.turns = r.through.map((p) => { const c = cols.get(Math.round(p.x)), t = turn(c.lo, p.y); x = c.hi; y = p.y; return t; });
    r.turns.push(turn(e.to == null ? end.x : column[e.to].lo, end.y));
  }
  for (const [k, set] of turns) {
    const way = k.endsWith("true") ? 1 : -1;
    set.sort((p, q) => way * (q.y - p.y || q.y1 - p.y1));
    set.forEach((t, i) => { t.m += (i - (set.length - 1) / 2) * Math.min(8, t.w / 2 / set.length); });
  }

  // the ways back: out of the right port, down the gap right of its column, along a lane under the graph, up the gap
  // left of the box it goes to. Each takes its own place in a gap, and the shortest ways take the highest lanes
  const order = [...cols.values()].sort((a, b) => a.x - b.x);
  const index = new Map(order.map((c, i) => [c, i]));
  const returns = real.filter((e) => back.has(e.id));
  const gaps = returns.map((e) => [index.get(column[e.from]), index.get(column[e.to]) - 1]);
  const many = new Map();  // how many wires go up or down each gap: they share its width
  for (const gap of gaps.flat()) many.set(gap, (many.get(gap) || 0) + 1);
  const taken = new Map();
  const place = (gap) => { const k = taken.get(gap) || 0; taken.set(gap, k + 1); return 6 + (between / 2 - 12) * (k + 0.5) / many.get(gap); };
  const ways = returns.map((e, i) => {
    const a = column[e.from], b = column[e.to], xo = a.hi + place(gaps[i][0]), xi = b.lo - place(gaps[i][1]);
    const mid = (xo + xi) / 2, half = pills.get(e.id) / 2;
    return { id: e.id, xo, xi, mid, lo: Math.min(xi, mid - half), hi: Math.max(xo, mid + half) };
  });
  const lanes = [];
  for (const w of [...ways].sort((p, q) => (p.xo - p.xi) - (q.xo - q.xi))) {
    let k = 0;
    while (lanes[k] && lanes[k].some((o) => w.lo < o.hi + 10 && w.hi > o.lo - 10)) k++;
    (lanes[k] = lanes[k] || []).push(w);
    const y = bottom + 28 + LANE * k;
    routes.set(w.id, { xo: w.xo, xi: w.xi, lane: y, pill: pills.get(w.id) ? { x: w.mid, y } : null });
  }
  const under = Math.max(bottom, ...[...routes.values()].filter((r) => r.lane !== undefined).map((r) => r.lane + PILL_H / 2)) + 28;
  let left = Math.min(...flowing.map((n) => at[n.id].x));
  for (const n of nodes) if (loose.has(n.id)) { at[n.id] = { x: left, y: under }; left += n.w + 28; }
  return { at, column, columns: cols, routes, pills, back, loose };
}

const curve = (x0, y0, x1, y1, m) => `C${m} ${y0} ${m} ${y1} ${x1} ${y1}`;
function rounded(pts, r = 8) {  // a line through the points, its corners rounded
  const p = pts.filter((q, i) => !i || q[0] !== pts[i - 1][0] || q[1] !== pts[i - 1][1]);
  let d = `M${p[0][0]} ${p[0][1]}`;
  for (let i = 1; i < p.length - 1; i++) {
    const [a, q, c] = [p[i - 1], p[i], p[i + 1]];
    const l1 = Math.hypot(q[0] - a[0], q[1] - a[1]), l2 = Math.hypot(c[0] - q[0], c[1] - q[1]), k = Math.min(r, l1 / 2, l2 / 2);
    d += `L${q[0] + (a[0] - q[0]) * k / l1} ${q[1] + (a[1] - q[1]) * k / l1}Q${q[0]} ${q[1]} ${q[0] + (c[0] - q[0]) * k / l2} ${q[1] + (c[1] - q[1]) * k / l2}`;
  }
  return d + `L${p[p.length - 1][0]} ${p[p.length - 1][1]}`;
}

// a wire's path and where its name sits, for the boxes where they are now: along its route while both its boxes are
// where the layout put them, a plain curve once one was moved
function wire(e, byId, lay, moved) {
  const n = byId.get(e.from), m = e.to == null ? null : byId.get(e.to), r = lay.routes.get(e.id);
  const a = moved[e.from] || lay.at[e.from], x0 = a.x + n.w, y0 = a.y + n.h / 2;
  const b = m && (moved[e.to] || lay.at[e.to]);
  const x1 = m ? b.x : r.end.x, y1 = m ? b.y + m.h / 2 : r.end.y, tip = m ? x1 - PORT : x1;
  if (moved[e.from] || (m && moved[e.to])) {
    const c = Math.max(40, Math.abs(x1 - x0) / 2);
    return { d: `M${x0} ${y0}C${x0 + c} ${y0} ${x1 - c} ${y1} ${tip} ${y1}`,
      pill: { x: (x0 + 3 * (x0 + c) + 3 * (x1 - c) + tip) / 8, y: (y0 + y1) / 2 }, box: [[x0, y0], [x1, y1]] };
  }
  if (r.lane !== undefined) {
    return { d: rounded([[x0, y0], [r.xo, y0], [r.xo, r.lane], [r.xi, r.lane], [r.xi, y1], [tip, y1]]), pill: r.pill,
      box: [[r.xi, y1], [r.xo, r.lane]] };
  }
  let x = lay.column[e.from].hi, y = y0, d = `M${x0} ${y0}L${x} ${y0}`;
  for (const [i, p] of r.through.entries()) {
    const col = lay.columns.get(Math.round(p.x));
    d += curve(x, y, col.lo, p.y, r.turns[i].m) + `L${col.hi} ${p.y}`;
    x = col.hi; y = p.y;
  }
  const last = m ? lay.column[e.to].lo : x1;
  d += curve(x, y, Math.min(last, tip), y1, r.turns[r.through.length].m) + `L${tip} ${y1}`;
  return { d, pill: r.pill, box: r.through.map((p) => [p.x, p.y]) };
}

function draw(nodes, edges, lay, moved) {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const wires = edges.filter((e) => lay.routes.has(e.id)).map((e) => ({ e, ...wire(e, byId, lay, moved), w: lay.pills.get(e.id) }));
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  const hold = (x, y) => { x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y); };
  for (const n of nodes) { const p = moved[n.id] || lay.at[n.id]; hold(p.x, p.y); hold(p.x + n.w, p.y + n.h); }
  for (const w of wires) {
    for (const [x, y] of w.box) hold(x, y);
    if (w.pill) { hold(w.pill.x - w.w / 2, w.pill.y - PILL_H / 2); hold(w.pill.x + w.w / 2, w.pill.y + PILL_H / 2); }
  }
  return { wires, bounds: nodes.length ? { x: x0, y: y0, w: x1 - x0, h: y1 - y0 } : { x: 0, y: 0, w: 1, h: 1 } };
}

// ---------------------------------------------------------------------------------------------------- reading order
const byPlace = (a, b) => Math.round(a.x) - Math.round(b.x) || a.y - b.y;  // left to right, then top to bottom
const add = (map, key, value) => (map.get(key) || map.set(key, []).get(key)).push(value);

// The boxes and the names on the wires in the order they stand in the document, which is the order Tab goes through
// them: a box, the names of the wires that leave it, then the boxes that come `after` it (those of one way together,
// the ways in the order of their names), then the next box. The first box of the data is always first; the boxes no
// wire touches are last. It goes by where the layout put things, so a drag does not change it.
function inOrder(nodes, wires, lay) {
  const spot = (w) => lay.routes.get(w.e.id).pill;
  const names = new Map(), followers = new Map(), ids = new Set(nodes.map((n) => n.id));
  for (const w of wires.filter((w) => w.e.text && w.pill).sort((a, b) => byPlace(spot(a), spot(b)))) add(names, w.e.from, w);
  const heads = [];
  for (const n of nodes) {
    if (n !== nodes[0] && n.after !== n.id && ids.has(n.after)) add(followers, n.after, n);
    else heads.push(n);
  }
  const rank = (n) => (n === nodes[0] ? 0 : lay.loose.has(n.id) ? 2 : 1);
  heads.sort((a, b) => rank(a) - rank(b) || byPlace(lay.at[a.id], lay.at[b.id]));
  const order = [], seen = new Set();
  const put = (n) => {
    if (seen.has(n.id)) return;
    seen.add(n.id);
    const ways = (names.get(n.id) || NONE).map((w) => w.e.id);
    order.push({ node: n }, ...(names.get(n.id) || NONE).map((w) => ({ name: w })));
    [...(followers.get(n.id) || NONE)].sort((a, b) => ways.indexOf(a.way) - ways.indexOf(b.way)).forEach(put);
  };
  heads.forEach(put);
  nodes.forEach(put);  // any that came after each other in a ring
  return order;
}

// ---------------------------------------------------------------------------------------------------------- the view
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

// the whole graph, centred, as large as it fits (never larger than it is)
function fitted(bounds, width, height, most = 1) {
  const zoom = clamp(Math.min((width - PAD.left - PAD.right) / bounds.w, (height - PAD.top - PAD.bottom) / bounds.h), ZOOM.min, most);
  return { zoom, x: PAD.left + (width - PAD.left - PAD.right - bounds.w * zoom) / 2 - bounds.x * zoom,
    y: PAD.top + (height - PAD.top - PAD.bottom - bounds.h * zoom) / 2 - bounds.y * zoom };
}

// The first view and the height of the box: the whole graph when that can be read, else its start at full size (a
// little smaller in a narrow box), no box of the first column cut at the left
// `roomy`: a graph that is drawn in keeps the box at its most, whatever it holds now, so there is room for more
function firstView(nodes, lay, moved, bounds, width, roomy) {
  const narrow = width < NARROW;
  const within = (h) => Math.min(h, Math.round(window.innerHeight * HEIGHT.window));
  const tall = (zoom, most) => roomy ? most : clamp(Math.ceil(bounds.h * zoom) + PAD.top + PAD.bottom, Math.min(HEIGHT.min, most), most);
  const most = within(narrow ? HEIGHT.narrow : roomy ? HEIGHT.long : HEIGHT.fitted);
  const whole = Math.min((width - PAD.left - PAD.right) / bounds.w, (most - PAD.top - PAD.bottom) / bounds.h);
  // the current box is never left under the overview, bottom left
  const uncovered = (view, height) => {
    const n = nodes.find((x) => x.current);
    if (!n || narrow) return { height, view };
    const q = moved[n.id] || lay.at[n.id], left = view.x + q.x * view.zoom, bottom = view.y + (q.y + n.h) * view.zoom;
    const over = bottom - (height - MAP.h - MAP.gap);
    return { height, view: left < MAP.w + MAP.gap && over > 0 ? { ...view, y: view.y - over } : view };
  };
  if (whole >= ZOOM.fit) {
    const height = tall(Math.min(1, whole), most);
    return uncovered(fitted(bounds, width, height), height);
  }
  const zoom = narrow ? ZOOM.narrow : ZOOM.wide, height = tall(zoom, within(narrow ? HEIGHT.narrow : HEIGHT.long));
  const where = (n) => moved[n.id] || lay.at[n.id];
  const current = nodes.find((n) => n.current), first = current || nodes[0], p = where(first);
  let left = Math.min(...nodes.map((n) => where(n).x));
  const seen = (width - PAD.left - PAD.right) / zoom;
  if (current && p.x + current.w > left + seen) {  // the current box is further on: open where it is seen, at a column
    const aim = Math.min(p.x + current.w / 2 - seen / 2, bounds.x + bounds.w - seen);  // in the middle, if it can be
    const columns = nodes.map((n) => where(n).x).filter((x) => x >= p.x + current.w - seen && x <= p.x);
    left = columns.length ? columns.reduce((a, b) => (Math.abs(b - aim) < Math.abs(a - aim) ? b : a)) : p.x;
    // the current box's own column: room before it for the wire that leads in, and no more than the gap between columns
    if (left === p.x) left = Math.max(aim, p.x - (COLUMNS - 8));
  }
  let top = Infinity, bottom = -Infinity;  // what the first screenful shows of the flow, to stand in the middle of the box
  for (const n of nodes) {
    const q = where(n);
    if (!lay.loose.has(n.id) && q.x >= left - 1 && q.x + n.w / 2 <= left + (width - PAD.left) / zoom) { top = Math.min(top, q.y); bottom = Math.max(bottom, q.y + n.h); }
  }
  const room = height - PAD.top - PAD.bottom, middle = PAD.top + room / 2;
  let y = middle - (top + bottom) / 2 * zoom;
  if ((bottom - top) * zoom > room) y = middle - (p.y + first.h / 2) * zoom;  // too tall: the start, or the current box, in the middle
  y = clamp(y, PAD.top - p.y * zoom, height - PAD.bottom - (p.y + first.h) * zoom);
  return uncovered({ zoom, x: PAD.left - left * zoom, y }, height);
}

// positions a person dragged, kept in their browser and only for the same boxes
const ids = (nodes) => JSON.stringify(nodes.map((n) => n.id).sort());
function kept(key, nodes) {
  if (!key) return {};
  try {
    const got = JSON.parse(window.localStorage.getItem(key));
    if (!got || got.ids !== ids(nodes)) return {};
    return Object.fromEntries(Object.entries(got.at).filter(([, p]) => Number.isFinite(p.x) && Number.isFinite(p.y)));
  } catch (e) { return {}; }
}
function keep(key, nodes, moved) {
  if (!key) return;
  try {
    if (Object.keys(moved).length) window.localStorage.setItem(key, JSON.stringify({ ids: ids(nodes), at: moved }));
    else window.localStorage.removeItem(key);
  } catch (e) { /* no storage here (private window, blocked): the drawing works without it */ }
}

// ---------------------------------------------------------------------------------------------------------- the parts
const cls = (...names) => names.filter(Boolean).join(" ");

// a pickable thing is a button: a click, Enter or Space picks it (the keyboard says so, so the page can move focus on)
function picks(pick, onPick, selected) {
  return {
    type: "button", role: "button", tabIndex: 0, "data-pick": pick, "aria-pressed": selected === pick,
    onClick: () => onPick(pick, {}),
    onKeyDown: (ev) => {
      if (ev.key !== "Enter" && ev.key !== " ") return;
      ev.preventDefault(); ev.stopPropagation();
      if (!ev.repeat) onPick(pick, { keyboard: true });
    },
    onKeyUp: (ev) => { if (ev.key === " ") ev.preventDefault(); },
  };
}

const Mark = ({ mark }) => <span className={cls("ng-mark", "ki-box", mark.k && "k-" + mark.k)} aria-hidden="true">{mark.t}</span>;
// `tag` ({t, k}): a word on a thing, which is then ringed (`ng-flag-<k>`, in the page's stylesheet)
const flag = (tag) => tag && "ng-flag ng-flag-" + tag.k;
const Tag = ({ tag }) => (tag ? <span className={"ng-tag ng-tag-" + tag.k}>{tag.t}</span> : null);
// the zoom, for the stylesheet: a ring keeps its width on the screen however far out the view is
function Zoom({ box }) {
  const { zoom } = useViewport();
  useEffect(() => { box.current.style.setProperty("--ng-zoom", zoom); }, [zoom]);
  return null;
}
const Lines = ({ lines }) => lines.map((l, i) => <span key={i} className={cls("ng-l", l.s && "s")}>{l.t ?? l}</span>);

// A card that is one thing: a link (`href`), a button (`pick`), or neither, a named part of the drawing. All three are
// stops for Tab, so the keyboard goes over the drawing and what it stands on is brought into view.
function Box({ node: n, own, selected, onPick, children }) {
  const common = { className: own, "data-node": n.id, title: n.tip, "aria-label": n.label };
  if (n.href) return <a {...common} href={n.href} draggable={false}>{children}</a>;
  if (n.pick) return <button {...common} {...picks(n.pick, onPick, selected)}>{children}</button>;
  return <div {...common} className={cls(own, "ng-still")} role="group" tabIndex={0}>{children}</div>;
}

const Card = memo(function Card({ data }) {
  const { node: n, selected, onPick, into, out, editing } = data;
  const joins = editing && !!n.connect;  // its ports give and take wires
  const own = cls("ng-node", "ng-k-" + n.kind, "ng-tone-" + (n.tone || "default"), n.on && "sel", n.dim && "dim",
    n.current && "current", flag(n.tag));
  const title = [].concat(n.title || []);
  let body;
  if (n.pill) {
    body = <Box node={n} own={cls(own, "ng-pill")} selected={selected} onPick={onPick}><span className="ng-l">{title[0]}</span><Tag tag={n.tag} /></Box>;
  } else if (!n.rows) {
    const lines = n.lines || NONE;
    body = <Box node={n} own={cls(own, "ng-step", !n.mark && "ng-unmarked")} selected={selected} onPick={onPick}>
      <span className="ng-head">{n.mark ? <Mark mark={n.mark} /> : null}<span className="ng-titles"><Lines lines={title} /></span>
        {n.ai ? <span className="ng-ai ai">AI</span> : null}</span>
      {lines.length ? <span className="ng-body"><Lines lines={lines} /></span> : null}<Tag tag={n.tag} /></Box>;
  } else {
    body = <div className={cls(own, "ng-panel")} data-node={n.id} title={n.tip}>
      <button className="ng-head" aria-label={n.label} {...picks(n.pick, onPick, selected)}>
        <span className="ng-l ng-title">{title[0]}</span>{n.note ? <span className="ng-note">{n.note}</span> : null}</button><Tag tag={n.tag} />
      <div className="ng-body">
        {n.rows.map((r, i) => <div key={i} className={cls("ng-row", r.mark ? "" : "plain", r.on && "sel", flag(r.tag))} style={{ height: r.h }}
          title={r.title} {...(!r.pick ? {} : editing ? { ...picks(r.pick, onPick, selected), "aria-label": r.label }
            : { onClick: () => onPick(r.pick, {}) })}>
          {r.mark ? <Mark mark={r.mark} /> : null}<span className="ng-text"><Lines lines={r.lines} /></span>
          <Tag tag={r.tag} />{r.ai ? <span className="ng-ai ai">AI</span> : null}</div>)}
        {(n.lines || NONE).map((l, i) => <div key={"l" + i} className="ng-empty">{l}</div>)}
      </div></div>;
  }
  return <>
    <Handle type="target" position={Position.Left} isConnectable={joins} isConnectableStart={false}
      className={cls("ng-port", "in", !into && !joins && "unused")} />
    {body}
    <Handle type="source" position={Position.Right} isConnectable={joins} isConnectableEnd={false}
      className={cls("ng-port", "out", !out && !joins && "unused")} />
  </>;
});

const HEADS = ["way", "auto", "alt", "fail", "sel", "trail", "dim"];
const headOf = (e) => (e.num || e.trail ? "trail" : e.on ? "sel" : e.dim ? "dim" : e.fail ? "fail" : e.auto ? "auto" : e.alt || e.muted ? "alt" : "way");
const kinds = (e) => cls(e.cond && "cond", e.auto && "auto", e.alt && "alt", e.muted && "muted", e.fail && "fail", e.on && "sel",
  (e.num || e.trail) && "trail", e.dim && "dim");

const Wire = memo(function Wire({ data }) {
  return <>
    <path className={cls("ng-edge", kinds(data.e))} d={data.d} markerEnd={`url(#${data.head})`} data-from={data.e.from}
      data-to={data.e.to ?? ""} data-wire={data.e.id} />
    {data.e.tip ? <path className="ng-hit" d={data.d} data-hit={data.e.id}><title>{data.e.tip}</title></path> : null}
  </>;
});

// a name on a wire: a part of the drawing of its own, so it can stand in the document after the box its wire leaves
const Name = memo(function Name({ data }) {
  const { wire: w, selected, onPick } = data;
  const e = w.e, own = cls("ng-label", "nopan", kinds(e), flag(e.tag));
  const inside = <>
    {e.num ? <span className="ng-num" aria-hidden={e.label ? "true" : undefined}>{e.num}</span> : null}
    {e.auto ? <span className="auto-t">auto</span> : null}
    {e.count ? <><span className="ng-mark ki-t" aria-hidden="true">A</span><span className="n-t">{e.count}</span></> : null}
    <span className="ng-l">{e.text}</span><Tag tag={e.tag} /></>;
  if (!e.pick) {
    return <span className={own} title={e.tip || e.text} data-wire={e.id} role={e.label ? "img" : undefined}
      aria-label={e.label}>{inside}</span>;
  }
  return <button className={own} title={e.tip || e.text} data-wire={e.id} aria-label={e.label || e.tip || e.text}
    {...picks(e.pick, onPick, selected)}>{inside}</button>;
});

const nodeTypes = { card: Card, name: Name }, edgeTypes = { wire: Wire };
const at = (ev) => { const p = ev.changedTouches ? ev.changedTouches[0] : ev; return [p.clientX, p.clientY]; };
const DRAWN = 16;  // the least a pointer travels from a port for it to be a wire, and not a press
let graphs = 0;

function Graph({ nodes, edges, label, skip = "Skip the graph", selected, onPick, onConnect, onDelete, storageKey, pointer }) {
  const box = useRef(null), after = useRef(null), from = useRef(null);
  const editing = !!onConnect;
  const flow = useReactFlow();
  const [uid] = useState(() => "ng" + (++graphs));
  const [width, setWidth] = useState(0);
  const [moved, setMoved] = useState(() => kept(storageKey, nodes));
  const [fine] = useState(() => !window.matchMedia("(pointer: coarse)").matches);  // a finger pans; it does not drag boxes
  const zoomKey = useKeyPress(["Meta", "Control"]);
  const geometry = JSON.stringify([nodes.map((n) => [n.id, n.w, n.h]), edges.map((e) => [e.id, e.from, e.to, e.back, e.text, e.num, e.count, e.auto])]);
  const lay = useMemo(() => arrange(nodes, edges, editing), [geometry]);
  const { wires, bounds } = draw(nodes, edges, lay, moved);
  const [first, setFirst] = useState(null);

  useLayoutEffect(() => {  // the size of the box, and the first view of it, before anything is shown
    const w = box.current.clientWidth || 800;
    setWidth(w);
    setFirst(firstView(nodes, lay, moved, bounds, w, editing));
    const resized = () => setWidth(box.current.clientWidth || w);
    window.addEventListener("resize", resized);
    return () => window.removeEventListener("resize", resized);
  }, []);

  useLayoutEffect(() => {  // the boxes are read as a page's parts are, not as an application that takes every key
    const f = box.current.querySelector(".react-flow");
    if (f) f.removeAttribute("role");
  });

  // a graph that is drawn in keeps its view when what it holds changes: what is marked (else what is nearest the middle)
  // stays where it is on the screen, dragged boxes with it, and then what is marked is brought into sight
  const seen = useRef(null);
  useLayoutEffect(() => {
    if (!editing || !first) return;
    const was = seen.current;
    seen.current = lay;
    if (!was || was === lay) return;
    const marked = nodes.find((n) => n.on || (n.rows || NONE).some((r) => r.on));
    const view = flow.getViewport(), width = box.current.clientWidth, height = box.current.clientHeight;
    const off = (id) => Math.hypot(was.at[id].x * view.zoom + view.x - width / 2, was.at[id].y * view.zoom + view.y - height / 2);
    const both = nodes.map((n) => n.id).filter((id) => was.at[id]);
    const anchor = marked && was.at[marked.id] ? marked.id : both.sort((a, b) => off(a) - off(b))[0];
    const dx = anchor && !moved[anchor] ? lay.at[anchor].x - was.at[anchor].x : 0;
    const dy = anchor && !moved[anchor] ? lay.at[anchor].y - was.at[anchor].y : 0;
    const next = Object.fromEntries(Object.entries(moved).map(([id, p]) => [id, { x: p.x + dx, y: p.y + dy }]));
    if (dx || dy) setMoved(next);
    let x = view.x - dx * view.zoom, y = view.y - dy * view.zoom;
    const name = !marked && wires.find((w) => w.e.pick === selected && w.pill);
    const p = marked ? next[marked.id] || lay.at[marked.id] : name ? { x: name.pill.x - name.w / 2, y: name.pill.y - PILL_H / 2 } : null;
    if (p) {  // no further than it takes
      const w = (marked ? marked.w : name.w) * view.zoom, h = (marked ? marked.h : PILL_H) * view.zoom;
      x += Math.max(0, PAD.left - (p.x * view.zoom + x)) - Math.max(0, p.x * view.zoom + x + w - (width - PAD.right));
      y -= Math.max(0, p.y * view.zoom + y + h - (height - PAD.bottom));
      y += Math.max(0, PAD.top - (p.y * view.zoom + y));
    }
    if (width) flow.setViewport({ zoom: view.zoom, x, y });
  }, [lay, first]);

  useEffect(() => {  // one finger: up and down is the page's, across is the graph's; two fingers zoom
    const el = box.current;
    let start = null, upright = null;
    const down = (ev) => {  // a finger on a port draws a wire, whichever way it goes
      start = ev.touches.length === 1 && !ev.target.closest(".ng-port.connectable") ? at(ev.touches[0]) : null;
      upright = null;
    };
    const move = (ev) => {
      if (!start || ev.touches.length !== 1) return;
      const dx = ev.touches[0].clientX - start[0], dy = ev.touches[0].clientY - start[1];
      if (upright === null && (dx || dy)) upright = Math.abs(dy) > Math.abs(dx);
      if (upright) ev.stopPropagation();  // React Flow never sees it, so it does not keep the page from scrolling
    };
    el.addEventListener("touchstart", down, { capture: true, passive: true });
    el.addEventListener("touchmove", move, { capture: true, passive: true });
    return () => { el.removeEventListener("touchstart", down, { capture: true }); el.removeEventListener("touchmove", move, { capture: true }); };
  }, []);

  useEffect(() => {  // whether the last thing done was with a pointer: then what takes focus is not moved to
    const down = () => { pointer.current = true; }, key = () => { pointer.current = false; };
    document.addEventListener("pointerdown", down, true);
    document.addEventListener("keydown", key, true);
    return () => { document.removeEventListener("pointerdown", down, true); document.removeEventListener("keydown", key, true); };
  }, []);
  // what takes the keyboard's focus out of sight is brought into view
  const onFocus = (ev) => {
    const n = ev.target;
    for (let p = n.parentElement; p && box.current.contains(p); p = p.parentElement) { p.scrollLeft = 0; p.scrollTop = 0; }
    if (pointer.current || !n.closest(".react-flow__viewport")) return;
    const r = n.getBoundingClientRect(), v = box.current.getBoundingClientRect();
    const covered = [...box.current.querySelectorAll(".react-flow__panel")].some((p) => {
      const q = p.getBoundingClientRect();
      return r.left < q.right && r.right > q.left && r.top < q.bottom && r.bottom > q.top;
    });
    if (!covered && r.left >= v.left && r.right <= v.right && r.top >= v.top && r.bottom <= v.bottom) return;
    const now = flow.getViewport();
    flow.setViewport({ zoom: now.zoom, x: now.x + (v.left + v.width / 2) - (r.left + r.width / 2),
      y: now.y + (v.top + v.height / 2) - (r.top + r.height / 2) });
    // the browser has already scrolled the page to where it was, maybe past the graph: bring the graph back too
    box.current.scrollIntoView({ block: "nearest" });
  };

  const connected = (ev, c) => {  // let go on a box that takes wires, or near such a port
    const to = at(ev), start = from.current;
    from.current = null;
    if (!start || !c.fromNode || Math.hypot(to[0] - start[0], to[1] - start[1]) < DRAWN) return;
    const under = document.elementFromPoint(to[0], to[1]);
    const card = under && box.current.contains(under) && under.closest(".react-flow__node-card");
    const id = card ? card.dataset.id : c.isValid && c.toNode ? c.toNode.id : null;
    if (nodes.some((n) => n.id === id && n.connect)) onConnect(c.fromNode.id, id);
  };
  const remove = (ev) => {  // Delete or Backspace on something that can be picked
    const on = ev.target.closest("[data-pick]");
    if (!onDelete || !on || (ev.key !== "Delete" && ev.key !== "Backspace") || ev.ctrlKey || ev.metaKey || ev.altKey) return;
    ev.preventDefault();
    onDelete(on.dataset.pick);
  };

  const settle = (id, position) => {
    const next = { ...moved };
    if (Math.abs(position.x - lay.at[id].x) < 1 && Math.abs(position.y - lay.at[id].y) < 1) delete next[id];
    else next[id] = { x: position.x, y: position.y };
    setMoved(next);
    return next;
  };
  const into = new Set(wires.map((w) => w.e.to)), out = new Set(wires.map((w) => w.e.from));
  const none = { "aria-roledescription": undefined };
  const rfNodes = inOrder(nodes, wires, lay).map(({ node: n, name: w }) => (n ? {
    id: n.id, type: "card", position: moved[n.id] || lay.at[n.id], width: n.w, height: n.h, measured: { width: n.w, height: n.h },
    handles: [{ type: "target", position: Position.Left, x: 0, y: n.h / 2 }, { type: "source", position: Position.Right, x: n.w, y: n.h / 2 }],
    data: { node: n, selected, onPick, into: into.has(n.id), out: out.has(n.id), editing },
    // for the overview, which draws no rows: a box is flagged there when it or a row of it is
    className: cls("ng-tone-" + (n.tone || "default"), n.current && "current", flag(n.tag), ...(n.rows || NONE).map((r) => flag(r.tag))),
    domAttributes: none,
  } : {
    id: "ng-name:" + w.e.id, type: "name", position: { x: w.pill.x - w.w / 2, y: w.pill.y - PILL_H / 2 }, width: w.w, height: PILL_H,
    measured: { width: w.w, height: PILL_H }, handles: NONE, draggable: false, zIndex: 1,  // over the boxes
    data: { wire: w, selected, onPick }, className: cls("ng-name", flag(w.e.tag)), domAttributes: none,
  }));
  const rfEdges = wires.map((w) => ({
    id: w.e.id, source: w.e.from, target: w.e.to ?? w.e.from, type: "wire", data: { e: w.e, d: w.d, head: `${uid}-${headOf(w.e)}` },
    domAttributes: { "aria-hidden": true },
  }));

  return (
    <div className="ng" ref={box} role="group" aria-label={label} style={{ height: first ? first.height : HEIGHT.min }} onFocus={onFocus}
      onKeyDown={remove}>
      <a className="skip ng-skip" href={`#${uid}-after`} onClick={(ev) => { ev.preventDefault(); after.current.focus(); }}>{skip}</a>
      <svg className="ng-defs" aria-hidden="true"><defs>
        {HEADS.map((k) => <marker key={k} id={`${uid}-${k}`} className={"ng-head " + k} viewBox="0 0 10 10" refX="8" refY="5"
          markerWidth="9" markerHeight="9" markerUnits="userSpaceOnUse" orient="auto"><path d="M0 0L10 5L0 10z" /></marker>)}
      </defs></svg>
      {first ? <ReactFlow id={uid} nodes={rfNodes} edges={rfEdges} nodeTypes={nodeTypes} edgeTypes={edgeTypes}
        defaultViewport={first.view} minZoom={ZOOM.min} maxZoom={ZOOM.max}
        onNodesChange={(changes) => {
          for (const c of changes) if (c.type === "position" && c.position && c.dragging) settle(c.id, c.position);
        }}
        onNodeDragStop={(ev, node) => keep(storageKey, nodes, settle(node.id, node.position))}
        nodesDraggable={fine} nodeDragThreshold={4} nodesConnectable={editing} nodesFocusable={false} edgesFocusable={false}
        connectOnClick={false} connectionRadius={24} onConnectStart={(ev) => { from.current = at(ev); }} onConnectEnd={connected}
        onPaneClick={editing ? () => onPick(null, {}) : undefined}
        elementsSelectable={false} disableKeyboardA11y autoPanOnNodeFocus={false}
        deleteKeyCode={null} selectionKeyCode={null} multiSelectionKeyCode={null} panActivationKeyCode={null}
        zoomActivationKeyCode={["Meta", "Control"]} zoomOnScroll={false} preventScrolling={zoomKey} zoomOnPinch
        zoomOnDoubleClick={false} panOnDrag>
        <Zoom box={box} />
        <Background gap={20} size={1.5} />
        <Controls position="top-right" orientation="horizontal" showInteractive={false} showFitView={false} aria-label="View of the graph">
          <ControlButton className="ng-fit" title="Fit the whole graph" aria-label="Fit the whole graph"
            onClick={() => flow.setViewport(fitted(bounds, box.current.clientWidth, box.current.clientHeight))}>Fit</ControlButton>
          <ControlButton className="ng-tidy" title="Put every box back where the layout has it"
            onClick={() => { setMoved({}); keep(storageKey, nodes, {}); }}>Tidy up</ControlButton>
        </Controls>
        {width >= NARROW ? <MiniMap position="bottom-left" pannable zoomable ariaLabel="Overview of the graph"
          style={{ width: MAP.w, height: MAP.h }} nodeClassName={(n) => n.className} nodeBorderRadius={12} /> : null}
      </ReactFlow> : null}
      <span className="ng-after" id={`${uid}-after`} tabIndex={-1} ref={after} />
    </div>
  );
}

function styleOnce() {
  if (document.querySelector("style[data-nodegraph]")) return;
  const s = document.createElement("style");
  s.setAttribute("data-nodegraph", "");
  s.textContent = flowCss + OWN_CSS;
  document.head.append(s);
}

function create(el, props) {
  styleOnce();
  el.textContent = "";
  let failed = null;  // a drawing that cannot be made is thrown to the caller, which says so on the page
  const root = createRoot(el, { onUncaughtError: (err) => { failed = err; } });
  let now = { ...props };
  const pointer = { current: false };
  const render = () => {
    failed = null;
    flushSync(() => root.render(
      <ReactFlowProvider><Graph {...now} pointer={pointer} onPick={(pick, how) => now.onPick && now.onPick(pick, how)} /></ReactFlowProvider>));
    if (failed) throw failed;
  };
  render();
  return {
    update(next) { now = { ...now, ...next }; render(); },
    focus(pick) {
      const n = el.querySelector(`[data-pick="${CSS.escape(pick)}"]`);
      if (n) { pointer.current = false; n.focus({ preventScroll: true }); }  // focus asked for: it is brought into view
      return !!n;
    },
    destroy() { root.unmount(); el.textContent = ""; },
  };
}

window.NovaNodeGraph = { create };
