// A stand-in for the page's document: what D3's selections and Plot need to build a picture, and nothing that shows or loads one.
// An element is given to the frame as JSON ({tag, attrs, children}: toJSON), which draws it from its own list of shapes.
const SVG = "http://www.w3.org/2000/svg";
const STYLED = /^(fill|stroke|opacity|font|text-anchor|visibility|letter-spacing|paint-order|color$)/;   // what a style may say as an attribute

// the frame is white: Plot's own words for a colour that follows the page, as the colour they are there
const light = (value) => value.replace(/\bvar\(--plot-background\)/g, "white").replace(/\blight-dark\(([^,()]+),[^()]*\)/g, "$1");

class Text {
  constructor(text) { this.data = String(text); this.nodeType = 3; this.parentNode = null; }
  get textContent() { return this.data; }
  set textContent(text) { this.data = String(text); }
  get ownerDocument() { return document; }
  get nextSibling() { return beside(this, 1); }
  get previousSibling() { return beside(this, -1); }
  remove() { if (this.parentNode) this.parentNode.removeChild(this); }
  cloneNode() { return new Text(this.data); }
  toJSON() { return this.data; }
}

const beside = (node, by) => {
  const among = node.parentNode ? node.parentNode.childNodes : [];
  return among[among.indexOf(node) + by] || null;
};

// "g", ".tick", "g.tick", "[aria-label=x]" and lists of them; of "a b", the last: what D3's axes and Plot ask for
function matcher(selector) {
  const wanted = String(selector).split(",").map((one) => {
    const last = one.trim().split(/[\s>]+/).pop();
    return {tag: (/^[a-zA-Z][\w-]*/.exec(last) || [])[0], id: (/#([\w-]+)/.exec(last) || [])[1],
            classes: [...last.matchAll(/\.([\w-]+)/g)].map((m) => m[1]),
            attrs: [...last.matchAll(/\[([\w-]+)(?:=["']?([^"'\]]*)["']?)?\]/g)].map((m) => [m[1], m[2]])};
  });
  return (el) => wanted.some((w) => (!w.tag || w.tag === el.tagName) && (!w.id || w.id === el.getAttribute("id"))
    && w.classes.every((c) => el.classList.contains(c))
    && w.attrs.every(([name, value]) => el.hasAttribute(name) && (value === undefined || el.getAttribute(name) === value)));
}

class Element {
  constructor(tag, ns) {
    this.tagName = this.nodeName = this.localName = String(tag);
    this.namespaceURI = ns;
    this.nodeType = 1;
    this.parentNode = null;
    this.childNodes = [];
    this.attributes = new Map();
    const said = this.said = new Map(), el = this;
    this.style = {
      setProperty: (name, value) => { said.set(name, String(value)); },
      removeProperty: (name) => { said.delete(name); },
      getPropertyValue: (name) => said.get(name) || "",
    };
    this.classList = {
      list: () => (el.getAttribute("class") || "").split(/\s+/).filter(Boolean),
      contains(name) { return this.list().includes(name); },
      add(...names) { el.setAttribute("class", [...new Set([...this.list(), ...names])].join(" ")); },
      remove(...names) { el.setAttribute("class", this.list().filter((n) => !names.includes(n)).join(" ")); },
    };
  }
  get ownerDocument() { return document; }
  get children() { return this.childNodes.filter((n) => n.nodeType === 1); }
  get firstChild() { return this.childNodes[0] || null; }
  get lastChild() { return this.childNodes[this.childNodes.length - 1] || null; }
  get nextSibling() { return beside(this, 1); }
  get previousSibling() { return beside(this, -1); }
  get nextElementSibling() { let n = this.nextSibling; while (n && n.nodeType !== 1) n = n.nextSibling; return n; }
  get parentElement() { return this.parentNode; }
  get textContent() { return this.childNodes.map((n) => n.textContent).join(""); }
  set textContent(text) { this.replaceChildren(...(text === null || text === "" ? [] : [String(text)])); }
  getAttribute(name) { return this.attributes.has(name) ? this.attributes.get(name) : null; }
  getAttributeNS(ns, name) { return this.getAttribute(name); }
  hasAttribute(name) { return this.attributes.has(name); }
  setAttribute(name, value) { this.attributes.set(String(name), String(value)); }
  setAttributeNS(ns, name, value) { this.setAttribute(name, value); }
  removeAttribute(name) { this.attributes.delete(name); }
  removeAttributeNS(ns, name) { this.attributes.delete(name); }
  insertBefore(node, before) {
    if (node === before) return node;
    node.remove();
    const at = before ? this.childNodes.indexOf(before) : -1;
    this.childNodes.splice(at < 0 ? this.childNodes.length : at, 0, node);
    node.parentNode = this;
    return node;
  }
  appendChild(node) { return this.insertBefore(node, null); }
  removeChild(node) {
    const at = this.childNodes.indexOf(node);
    if (at >= 0) { this.childNodes.splice(at, 1); node.parentNode = null; }
    return node;
  }
  append(...nodes) { for (const n of nodes) this.appendChild(n && n.nodeType ? n : new Text(n)); }
  prepend(...nodes) { const first = this.firstChild; for (const n of nodes) this.insertBefore(n && n.nodeType ? n : new Text(n), first); }
  replaceChildren(...nodes) { for (const n of [...this.childNodes]) this.removeChild(n); this.append(...nodes); }
  replaceWith(...nodes) { const up = this.parentNode; for (const n of nodes) up.insertBefore(n, this); this.remove(); }
  remove() { if (this.parentNode) this.parentNode.removeChild(this); }
  cloneNode(deep) {
    const made = new Element(this.tagName, this.namespaceURI);
    for (const [k, v] of this.attributes) made.attributes.set(k, v);
    for (const [k, v] of this.said) made.said.set(k, v);
    if (deep) made.append(...this.childNodes.map((n) => n.cloneNode(true)));
    return made;
  }
  matches(selector) { return matcher(selector)(this); }
  querySelectorAll(selector) {
    const wanted = matcher(selector), found = [];
    const look = (el) => { for (const c of el.children) { if (wanted(c)) found.push(c); look(c); } };
    look(this);
    return found;
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  compareDocumentPosition(other) {   // 4: the other comes after it, 2: before it (what D3 puts elements in order by)
    const up = (n) => { const way = []; for (; n.parentNode; n = n.parentNode) way.unshift(n.parentNode.childNodes.indexOf(n)); return way; };
    if (other === this) return 0;
    const a = up(this), b = up(other), at = a.findIndex((n, i) => n !== b[i]);
    return at < 0 || a[at] < b[at] ? 4 : 2;
  }
  addEventListener() {}   // a picture hears nothing: what opens a row is the frame's
  removeEventListener() {}
  dispatchEvent() { return true; }
  toJSON() {
    if (this.namespaceURI !== SVG) return figure(this);
    if (this.tagName === "image") return ramp(this);
    const attrs = {}, link = /^#?(\d+)$/.exec(this.getAttribute("href") || this.getAttribute("xlink:href") || this.getAttribute("data-row") || "");
    for (const [k, v] of this.said) if (STYLED.test(k)) attrs[k] = light(v);
    for (const [k, v] of this.attributes) if (!(k in attrs)) attrs[k] = light(v);
    return {tag: this.tagName === "a" ? "g" : this.tagName, attrs, children: this.childNodes, ...(link ? {row: +link[1]} : {})};
  }
}

// Plot paints the scale of a legend on a canvas and shows it as an image, which the frame does not: the same colours, side by side
class Canvas extends Element {
  constructor() { super("canvas", null); this.colours = []; }
  getContext() {
    const colours = this.colours;
    return {fillStyle: "", fillRect(x) { colours[x] = this.fillStyle; }};
  }
  toDataURL() { return "ramp:" + this.colours.join("|"); }
}
function ramp(el) {
  const href = el.getAttribute("href") || el.getAttribute("xlink:href") || "", colours = href.startsWith("ramp:") ? href.slice(5).split("|") : [];
  const [x, y, width, height] = ["x", "y", "width", "height"].map((name) => +el.getAttribute(name) || 0), each = width / colours.length;
  return {tag: "g", attrs: {}, children: colours.map((fill, i) => ({tag: "rect", attrs: {x: x + i * each, y, width: each + 0.5, height, fill}, children: []}))};
}

// What Plot gives when a picture has a legend, a title or a caption: HTML around the picture. As one picture: each part under the one before.
function figure(el) {
  const parts = [], WIDE = 640;
  let width = 0, top = 0;
  const put = (node, w, h) => { parts.push({tag: "svg", attrs: {y: top, width: w, height: h, ...node.attrs}, children: node.children}); width = Math.max(width, w); top += h; };
  const line = (text, size) => put({attrs: {}, children: [{tag: "text", attrs: {y: size, "font-size": size, "font-family": "system-ui, sans-serif"}, children: [text]}]}, WIDE, size * 1.6);
  for (const part of el.tagName === "figure" ? el.children : [el]) {
    const swatches = part.querySelectorAll("svg");
    if (part.tagName === "svg") put(part.toJSON(), +part.getAttribute("width") || WIDE, +part.getAttribute("height") || 400);
    else if (swatches.length) {   // the colours and their names, in rows
      const row = [];
      let x = 0, y = 0;
      for (const one of swatches) {
        const name = one.parentNode.textContent, wide = 34 + name.length * 7;
        if (x && x + wide > WIDE) { x = 0; y += 20; }
        row.push({tag: "svg", attrs: {...one.toJSON().attrs, x, y, width: 15, height: 15}, children: one.childNodes.length ? one.childNodes : [{tag: "rect", attrs: {width: "100%", height: "100%"}, children: []}]},
                 {tag: "text", attrs: {x: x + 20, y: y + 12, "font-size": 12, "font-family": "system-ui, sans-serif"}, children: [name]});
        x += wide;
      }
      put({attrs: {}, children: row}, WIDE, y + 26);
    } else if (part.tagName !== "style" && part.textContent) line(part.textContent, /^h/.test(part.tagName) ? 18 : 13);
  }
  return parts.length ? {tag: "svg", attrs: {viewBox: `0 0 ${width} ${top}`, width, height: top}, children: parts} : null;
}

export const document = {
  nodeType: 9,
  createElementNS: (ns, tag) => new Element(tag, ns),
  createElement: (tag) => tag === "canvas" ? new Canvas() : new Element(tag, tag === "svg" ? SVG : "http://www.w3.org/1999/xhtml"),
  createTextNode: (text) => new Text(text),
  createDocumentFragment: () => new Element("g", SVG),
  querySelector: () => null,
  querySelectorAll: () => [],
};
document.documentElement = new Element("html", "http://www.w3.org/1999/xhtml");
document.body = new Element("body", "http://www.w3.org/1999/xhtml");
document.defaultView = {document, getComputedStyle: (el) => el.style, Event: class { constructor(type) { this.type = type; } }};
export const window = {document};
