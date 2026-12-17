// Callouts, a cursor and title cards for the recording only. Added to each page by the recorder (an init script):
// nothing here is part of Nova, and nothing here changes what a page does. The layer is a manual popover so
// it sits in the top layer, above an open <dialog>; it takes no pointer events.
(() => {
  if (window.__phv || window !== window.top) return;  // the page itself, not a frame in it (an office document's editor)
  const KIND = {
    agent: { name: "Agent at work", color: "#7c3aed", soft: "rgba(124,58,237,.16)" },
    person: { name: "Person decides", color: "#0f766e", soft: "rgba(15,118,110,.16)" },
    automation: { name: "Automation", color: "#2563eb", soft: "rgba(37,99,235,.16)" },
    rule: { name: "Rule", color: "#b45309", soft: "rgba(180,83,9,.16)" },
  };
  const STRIP = 44;  // the stage strip's height (px)
  // The burned-in captions' band at the foot of the 1080 px screen: a two-line cue's box reaches 244 px up, a
  // one-line cue's 196 (pipeline/assemble.py's style, measured). Callout labels, the inset and an open dialog keep
  // above it; a target below it is scrolled up before it is boxed or clicked.
  const CAPTIONS = 250;
  const TITLE = 54;  // an inset's title bar's height (px)
  const css = `
  #phv-root{position:fixed;inset:0;width:100vw;height:100vh;max-width:none;max-height:none;margin:0;padding:0;
    border:0;background:transparent;overflow:visible;pointer-events:none;z-index:2147483647;color:inherit}
  #phv-root *{box-sizing:border-box;font-family:Inter,"Segoe UI",system-ui,-apple-system,sans-serif}
  .phv-box{position:fixed;border:4px solid var(--c);border-radius:10px;box-shadow:0 0 0 6px var(--s);
    opacity:0;transform:scale(1.04);transition:opacity .35s ease,transform .35s ease}
  .phv-box.on{opacity:1;transform:scale(1)}
  .phv-tag{position:fixed;width:max-content;max-width:560px;padding:9px 16px 10px;border-radius:10px;background:var(--c);color:#fff;
    font-size:22px;line-height:1.25;font-weight:600;box-shadow:0 6px 22px rgba(0,0,0,.22);opacity:0;
    transform:translateY(6px);transition:opacity .35s ease .08s,transform .35s ease .08s}
  .phv-tag.on{opacity:1;transform:none}
  .phv-tag small{display:block;font-size:14px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;
    opacity:.85;margin-bottom:2px}
  .phv-cursor{position:fixed;left:0;top:0;width:30px;height:30px;transition:transform .7s cubic-bezier(.4,.1,.2,1);
    filter:drop-shadow(0 2px 3px rgba(0,0,0,.35))}
  .phv-lower{position:fixed;left:40px;bottom:290px;max-width:900px;padding:12px 22px 13px;border-radius:10px;
    background:var(--lower-bg);color:var(--lower-ink);font-size:26px;line-height:1.3;font-weight:600;
    box-shadow:0 6px 22px rgba(0,0,0,.25),0 0 0 1px var(--lower-edge);border-left:6px solid #0f766e;opacity:0;
    transition:opacity .4s ease,top .45s ease}
  .phv-lower.on{opacity:1}
  .phv-ripple{position:fixed;width:44px;height:44px;margin:-22px 0 0 -22px;border-radius:50%;
    border:3px solid rgba(51,65,85,.75);animation:phv-r .55s ease-out forwards}
  @keyframes phv-r{from{transform:scale(.3);opacity:1}to{transform:scale(1.4);opacity:0}}
  .phv-strip{position:fixed;left:0;right:0;top:0;height:${STRIP}px;display:flex;align-items:center;
    justify-content:center;padding:0 24px;background:var(--strip-bg);box-shadow:var(--strip-shadow);
    transform:translateY(-100%);opacity:0;transition:transform .45s ease,opacity .45s ease}
  .phv-strip.on{transform:none;opacity:1}
  .phv-strip.on.hid{opacity:0;transition:opacity .6s ease}
  .phv-strip.still,.phv-strip.still *{transition:none!important;animation:none!important}
  .phv-row{display:flex;align-items:center;transition:opacity .25s ease}
  .phv-row.out,.phv-name.out{opacity:0}
  .phv-name{position:absolute;left:24px;top:0;bottom:0;display:flex;align-items:center;color:var(--strip-name);font-size:15px;
    font-weight:700;letter-spacing:.1em;text-transform:uppercase;white-space:nowrap;transition:opacity .25s ease}
  .phv-name::after{content:"";width:2px;height:22px;margin-left:16px;background:var(--strip-rule)}
  .phv-name:empty{display:none}
  .phv-chip{display:inline-flex;align-items:center;height:30px;padding:0 var(--pad,14px);border-radius:15px;
    border:1.5px solid var(--chip-edge);color:var(--chip-ink);font-size:var(--fs,17px);font-weight:600;white-space:nowrap;
    transition:background-color .45s ease,color .45s ease,border-color .45s ease,box-shadow .45s ease,opacity .45s ease}
  .phv-tick{display:inline-block;max-width:0;opacity:0;overflow:hidden;color:var(--tick);font-weight:700;
    transition:max-width .45s ease,opacity .45s ease,margin .45s ease}
  .phv-chip.done{color:var(--chip-done-ink);border-color:transparent;background:var(--chip-done-bg)}
  .phv-chip.done .phv-tick{max-width:24px;opacity:1;margin-right:7px}
  .phv-chip.now{color:var(--chip-now-ink);background:var(--chip-now-bg);border-color:var(--chip-now-bg);box-shadow:0 0 0 4px var(--chip-now-glow);
    animation:phv-ring 2.8s ease-in-out infinite}
  .phv-chip.now.pulse{animation:phv-pulse .7s ease,phv-ring 2.8s ease-in-out infinite}
  .phv-chip.future{opacity:.55;border-style:dashed}
  @keyframes phv-ring{0%,100%{box-shadow:0 0 0 4px var(--chip-now-glow)}50%{box-shadow:0 0 0 9px var(--chip-now-glow-far)}}
  .phv-level{display:inline-flex;align-items:center}
  .phv-level-name{color:var(--level-name);font-size:13px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;
    white-space:nowrap;margin-right:10px}
  .phv-level-stage{color:var(--level-ink);font-size:var(--fs,17px);font-weight:600;white-space:nowrap}
  .phv-level-sep{color:var(--level-sep);font-size:20px;margin:0 14px}
  @keyframes phv-pulse{0%{transform:scale(1)}35%{transform:scale(1.12)}100%{transform:scale(1)}}
  .phv-sep{width:var(--sep,22px);height:2px;margin:0 5px;background:var(--sep-bg);
    transition:background-color .45s ease}
  .phv-sep.done{background:var(--tick)}
  .phv-in{position:fixed;left:0;top:0;border-radius:16px;overflow:hidden;background:var(--in-bg);
    box-shadow:var(--in-shadow);opacity:0;transform:translateY(14px);
    transition:opacity .4s ease,transform .4s ease}
  .phv-in.on{opacity:1;transform:none}
  .phv-in.on.hid{opacity:0;transition:opacity .6s ease}
  .phv-in.still,.phv-in.still *{transition:none!important}
  .phv-in-title{display:flex;align-items:center;gap:14px;height:${TITLE}px;padding:0 22px;background:var(--in-bar);
    color:var(--in-bar-ink);font-size:22px;white-space:nowrap}
  .phv-in-title i{flex:none;width:12px;height:12px;border-radius:50%;background:var(--in-dot)}
  .phv-in-title b{margin-left:8px;overflow:hidden;text-overflow:ellipsis;font-weight:400}
  .phv-in-title em{flex:none;margin-left:auto;padding-left:12px;color:var(--in-meta);font-style:normal;font-size:18px}
  #phv-root .phv-in-title b,#phv-root .phv-in-body,#phv-root .phv-in-body *{
    font-family:"Ubuntu Mono","DejaVu Sans Mono",monospace}
  .phv-in-page{position:relative;background:#fff}
  .phv-in-page img{display:block;width:100%;height:100%}
  .phv-in-page span{position:absolute;color:transparent;white-space:nowrap;overflow:hidden;font-size:1px}
  .phv-in-body{position:relative;overflow:hidden;padding:18px 0 22px}
  .phv-ln{display:block;padding:0 26px 0 20px;border-left:6px solid transparent;color:var(--ln);font-size:20px;
    line-height:1.45;white-space:pre-wrap}
  .phv-ln.c{color:var(--ln-c)}
  .phv-ln.lit{background:var(--ln-lit-bg);border-left-color:var(--ln-lit-edge);color:var(--ln-lit-ink);font-weight:700}
  .phv-k{color:var(--syn-k)}.phv-s{color:var(--syn-s)}.phv-h{color:var(--syn-h)}
  .phv-in.more::after{content:"";position:absolute;left:0;right:0;bottom:0;height:64px;
    background:linear-gradient(var(--in-fade-0),var(--in-fade-1))}`;
  let root, cursor, raf, lowerEl;
  const boxes = new Map();
  const store = (k, v) => { try { v === undefined ? 0 : sessionStorage.setItem(k, JSON.stringify(v));
    return JSON.parse(sessionStorage.getItem(k)); } catch (e) { return null; } };

  function ensure() {
    if (root && root.isConnected) return root;
    const st = document.createElement("style"); st.id = "phv-style"; st.textContent = css;
    document.head.appendChild(st);
    root = document.createElement("div"); root.id = "phv-root"; root.setAttribute("popover", "manual");
    // this video's look: the recorder sets window.__phvPalette (pipeline/themes.py, OVERLAY) before this script
    for (const [k, v] of Object.entries(window.__phvPalette || {})) root.style.setProperty("--" + k, v);
    document.documentElement.appendChild(root);
    cursor = document.createElement("div"); cursor.className = "phv-cursor";
    cursor.innerHTML = '<svg viewBox="0 0 24 24" width="30" height="30"><path d="M4 2l15 11-6.5 1 3.8 7.2-2.9 1.5-3.8-7.3L4 20z" fill="#111" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/></svg>';
    root.appendChild(cursor);
    const said = store("phv-lower");  // a lower third stays up across pages until it is taken down
    if (said) showLower(said, true);
    const at = store("phv-cursor") || [1500, 760];
    cursor.style.transition = "none"; cursor.style.transform = `translate(${at[0]}px,${at[1]}px)`;
    cursor.offsetWidth; cursor.style.transition = "";
    raise();
    drawStrip(false);  // the recorder's strip, as it stood when this page loaded (window.__phvStrip)
    drawInset(false);  // and its inset (window.__phvInset)
    return root;
  }

  // ---- the stage strip: the workflow's states as chips across the top of the page, the current one lit and the
  // ones before it ticked. The recorder keeps its state (window.__phvStrip, set on every page by an init script), so
  // it outlasts pages, people and the portal. Never on a card (a file: page) or under a cover. While it is up, the
  // page is moved down by its height (the recording only), so it hides nothing: the hub's sticky and fixed bars keep
  // their places below it.
  let stripEl, shiftEl, covered = false, swapTimer, shiftTimer;
  const stripState = () => window.__phvStrip || { track: [], stage: null, on: false, name: null };
  // A nested strip (state.levels: [{name, track, stage}, ...]): the levels down to the deepest one with a stage lit
  // (the first at least) are shown; the earlier ones as "Name  Stage", the last as "Name" and its stages' chips.
  const shownLevels = (s) => { const L = s.levels || []; let n = 1;
    L.forEach((l, i) => { if (l.stage) n = i + 1; }); return L.slice(0, n); };
  const stripUp = () => { const s = stripState(); return !!(s.on && s.track && s.track.length) &&
    location.protocol !== "file:"; };
  const stripRoom = () => (stripUp() ? STRIP : 0);  // the room the strip takes at the top of the viewport
  function pageRules(fn) {  // fn(rule) for each of the page's style rules that holds now (@media and @supports too)
    const walk = (rules) => {
      for (const r of rules) {
        if (r.cssRules && r.conditionText !== undefined) {
          let holds = true;
          try { holds = r.type === CSSRule.MEDIA_RULE ? matchMedia(r.conditionText).matches : CSS.supports(r.conditionText); }
          catch (e) {}
          if (holds) walk(r.cssRules);
          continue;
        }
        if (r.selectorText && r.style && !r.selectorText.includes("::")) fn(r);
      }
    };
    for (const sheet of document.styleSheets) {
      const own = sheet.ownerNode;  // the overlay's own styles (its strip, cursor and callouts) stay where they are
      if (own && (own.id === "phv-style" || (own.closest && own.closest("#phv-root")))) continue;
      let rules; try { rules = sheet.cssRules; } catch (e) { continue; }
      if (rules) walk(rules);
    }
  }
  function shorter(r, h) {  // a rule's vh heights, h px shorter
    let decl = "";
    for (const p of ["height", "max-height"]) {
      const v = r.style.getPropertyValue(p).trim();
      if (/\dvh\b/.test(v)) decl += `${p}:calc(${v} - ${h}px)!important;`;
    }
    return decl;
  }
  function stickyRules(h) {  // every sticky or fixed rule with a top, moved down by h (its vh heights shortened)
    let out = "";
    pageRules((r) => {
      const pos = r.style.getPropertyValue("position").trim(), top = r.style.getPropertyValue("top").trim();
      if ((pos !== "sticky" && pos !== "fixed") || !top || top === "auto") return;
      out += `:is(${r.selectorText}){top:calc(${top} + ${h}px)!important;${shorter(r, h)}}\n`;
    });
    return out;
  }
  // ---- an open dialog keeps clear of the captions: in the recording it is centred between the strip (or the top
  // of the screen) and the captions' room, and its height, and each vh height the page gives inside a dialog, is
  // that much shorter, so a tall dialog scrolls inside itself, as on a shorter screen, instead of running under the
  // captions. A target low in it is scrolled into view inside it before it is boxed or clicked (scrollTo).
  let fitEl;
  function fitDialogs() {
    if (!root) return;
    if (!fitEl) { fitEl = document.createElement("style"); fitEl.id = "phv-fit"; root.appendChild(fitEl); }
    const top = stripRoom(), cut = top + CAPTIONS;
    let out = `dialog:modal{top:${top}px!important;bottom:${CAPTIONS}px!important;` +
      `max-height:calc(100vh - ${cut}px - 2em - 6px)!important}\n`;
    pageRules((r) => {
      if (!/(^|[\s>+~,(])dialog(?![\w-])/i.test(r.selectorText)) return;
      const decl = shorter(r, cut);
      if (decl) out += `:is(${r.selectorText}){${decl}}\n`;
    });
    fitEl.textContent = out;
  }
  function shift(on, animate) {  // the page moved down by the strip's height, or back
    if (!shiftEl) { shiftEl = document.createElement("style"); shiftEl.id = "phv-shift"; root.appendChild(shiftEl); }
    const was = shiftEl.dataset.on === "1";
    clearTimeout(shiftTimer);
    const ease = animate && was !== on ? "html{transition:padding-top .45s ease!important}\n" : "";
    if (on) {
      shiftEl.textContent = ease + `html{padding-top:${STRIP}px!important}\n` + stickyRules(STRIP);
    } else {
      shiftEl.textContent = was && animate ? ease + "html{padding-top:0!important}" : "";
    }
    shiftEl.dataset.on = on ? "1" : "";
    if (ease) shiftTimer = setTimeout(() => { shiftEl.textContent = shiftEl.textContent.replace(ease, ""); }, 600);
  }
  function chips(row, track, named, title, levels) {  // named: the strip's name at its left, whose room the centred chips leave
    row.textContent = "";
    named.textContent = title || "";
    const room = innerWidth - 48 - (named.textContent ? 2 * (named.offsetWidth + 20) : 0);
    let holder = row;
    (levels || []).forEach((l, i) => {
      if (i) { const x = document.createElement("span"); x.className = "phv-level-sep"; x.textContent = "›"; row.appendChild(x); }
      const lv = document.createElement("span"); lv.className = "phv-level";
      const nm = document.createElement("span"); nm.className = "phv-level-name"; nm.textContent = l.name; lv.appendChild(nm);
      if (i < levels.length - 1) {
        const st = document.createElement("span"); st.className = "phv-level-stage"; st.textContent = l.stage || ""; lv.appendChild(st);
      } else holder = lv;
      row.appendChild(lv);
    });
    track.forEach((name, i) => {
      if (i) { const sep = document.createElement("span"); sep.className = "phv-sep"; holder.appendChild(sep); }
      const c = document.createElement("span"); c.className = "phv-chip";
      const tick = document.createElement("span"); tick.className = "phv-tick"; tick.textContent = "✓";
      c.appendChild(tick); c.appendChild(document.createTextNode(name)); holder.appendChild(c);
    });
    for (const [fs, pad, sep] of [[17, 14, 22], [16, 12, 16], [15, 11, 12], [14, 10, 8], [13, 8, 6], [12, 7, 4]]) {
      stripEl.style.setProperty("--fs", fs + "px"); stripEl.style.setProperty("--pad", pad + "px");
      stripEl.style.setProperty("--sep", sep + "px");
      if (row.scrollWidth <= room) break;  // the whole track fits on one line (ticks included)
    }
  }
  function light(row, stage, animate) {
    const s = stripState(), cur = (s.track || []).indexOf(stage);
    row.querySelectorAll(".phv-chip").forEach((c, i) => {
      const was = c.classList.contains("now");
      c.classList.toggle("done", cur >= 0 && i < cur);
      c.classList.toggle("now", i === cur);
      c.classList.toggle("future", cur < 0 || i > cur);
      if (animate && i === cur && !was) { c.classList.remove("pulse"); c.offsetWidth; c.classList.add("pulse"); }
    });
    row.querySelectorAll(".phv-sep").forEach((p, i) => p.classList.toggle("done", cur >= 0 && i < cur));
  }
  function drawStrip(animate) {
    if (!root) return;
    const up = stripUp();
    if (location.protocol === "file:") return;
    shift(up, animate);
    fitDialogs();
    if (!stripEl) {
      if (!up) return;
      stripEl = document.createElement("div"); stripEl.className = "phv-strip";
      const named = document.createElement("div"); named.className = "phv-name"; stripEl.appendChild(named);
      const row = document.createElement("div"); row.className = "phv-row"; stripEl.appendChild(row);
      root.appendChild(stripEl);
    }
    const s = stripState(), row = stripEl.querySelector(".phv-row"), named = stripEl.querySelector(".phv-name");
    const lv = shownLevels(s);  // the nested strip's earlier levels' stages are part of what is drawn, the last one's are lit
    const key = JSON.stringify([s.name || "", s.track || [], lv.map((l, i) => [l.name, i < lv.length - 1 ? l.stage : null])]);
    if (!animate) stripEl.classList.add("still");
    clearTimeout(swapTimer); row.classList.remove("out"); named.classList.remove("out");
    const fill = () => { stripEl.dataset.track = key; chips(row, s.track, named, s.name, lv); light(row, s.stage, false); };
    if (up && stripEl.dataset.track !== key) {
      if (animate && stripEl.classList.contains("on")) {  // a new workflow's strip: its name and chips cross-fade
        row.classList.add("out"); named.classList.add("out");
        swapTimer = setTimeout(() => { fill(); row.classList.remove("out"); named.classList.remove("out"); }, 260);
      } else fill();
    } else if (up) light(row, s.stage, animate);
    stripEl.offsetWidth;  // laid out as it was, so coming up (or going) is a transition
    stripEl.classList.toggle("on", up); stripEl.classList.toggle("hid", covered);
    if (!animate) { stripEl.offsetWidth; stripEl.classList.remove("still"); }
    placeLower(); layoutInset();  // under the strip, wherever its top now is
  }
  // ---- the lower third: bottom left, its foot 290 px up (above the captions), unless the recorder says otherwise
  // (window.__phvLowerAt, from the directions' lower_at): "top" (under the strip) or its foot's height in px.
  const lowerAt = () => (window.__phvLowerAt === undefined || window.__phvLowerAt === null ? "bottom" : window.__phvLowerAt);
  function placeLower() {
    if (!lowerEl) return;
    const at = lowerAt();
    if (at === "top") Object.assign(lowerEl.style, { top: stripRoom() + 24 + "px", bottom: "auto" });
    else Object.assign(lowerEl.style, { top: "auto", bottom: (typeof at === "number" ? at : 290) + "px" });
    lowerEl.dataset.at = String(at);
  }
  function showLower(text, now) {
    if (!lowerEl) { lowerEl = document.createElement("div"); lowerEl.className = "phv-lower"; root.appendChild(lowerEl); }
    lowerEl.textContent = text;
    placeLower();
    const el = lowerEl;
    if (now) el.classList.add("on"); else requestAnimationFrame(() => el.classList.add("on"));
  }
  const lowerUp = () => !!(lowerEl && lowerEl.classList.contains("on"));
  function relower(text) {  // these words at the lower third's place now: one up elsewhere fades out as they fade in
    if (lowerUp() && lowerEl.dataset.at !== String(lowerAt())) {
      const old = lowerEl; lowerEl = null;
      old.classList.remove("on"); setTimeout(() => old.remove(), 450);
    }
    showLower(text, false);
  }

  // ---- an inset: a file laid over the page for a few sentences, a PDF's page or a text file's lines (pipeline/
  // inset.py builds it; the recorder keeps it as window.__phvInset on every page until it is taken down). It sits on
  // the right (or left, or centre) between the strip and the captions' room, under the callouts, the cursor and the
  // lower third; a callout boxes a part of it by an inset= target. Never on a card (a file: page); it fades under a
  // cover, as the strip does.
  let insetEl;
  const insetState = () => window.__phvInset || null;
  const SIDE = 60, FILE_W = 1000;  // its distance from the screen's side; a text file's width
  function insetBand() {  // [its top, the height it may take]
    const top = stripRoom() + 28;
    return [top, innerHeight - CAPTIONS - 12 - top];
  }
  function drawInset(animate) {
    if (!root || location.protocol === "file:") return;
    const s = insetState();
    if (insetEl && (!s || insetEl.dataset.key !== s.key)) {  // the one before goes
      const old = insetEl; insetEl = null;
      if (animate) { old.classList.remove("on"); setTimeout(() => old.remove(), 450); } else old.remove();
    }
    if (!s) return;
    if (!insetEl) {
      const el = insetEl = document.createElement("div");
      el.className = `phv-in phv-in-${s.kind}` + (animate ? "" : " still");
      el.dataset.key = s.key;
      el.innerHTML = s.html;
      root.insertBefore(el, root.firstChild);  // first in the layer: under everything else in it
      const body = el.querySelector(".phv-in-body");
      if (body) body.addEventListener("scroll", () => more(el, body));
      layoutInset();
      const show = () => {
        if (insetEl !== el) return;
        el.offsetWidth; el.classList.add("on");
        if (!animate) { el.offsetWidth; el.classList.remove("still"); }
      };
      const img = el.querySelector("img");  // a PDF's page fades in drawn, not as an empty box
      if (animate && img && img.decode) img.decode().then(show, show); else show();
    } else layoutInset();
    insetEl.classList.toggle("hid", covered);
  }
  function more(el, body) {  // a fade at the foot while the file goes on below its window
    el.classList.toggle("more", body.scrollTop + body.clientHeight < body.scrollHeight - 2);
  }
  function layoutInset() {
    const s = insetState();
    if (!insetEl || !s) return;
    const [top, room] = insetBand(), most = innerWidth - 2 * SIDE;
    let w;
    if (s.kind === "pdf") {  // the page as tall as there is room for, no wider than the screen allows
      let h = Math.max(120, Math.min(s.h, room - TITLE));
      w = Math.round(s.w * h / s.h);
      if (w > most) { w = most; h = Math.round(s.h * w / s.w); }
      const pg = insetEl.querySelector(".phv-in-page");
      if (pg) Object.assign(pg.style, { width: w + "px", height: h + "px" });
    } else {  // the file's window: its lit lines in the middle when it is longer than the room
      w = Math.min(FILE_W, most);
      const body = insetEl.querySelector(".phv-in-body");
      if (body) {
        body.style.maxHeight = room - TITLE + "px";
        const lit = [...body.querySelectorAll(".phv-ln.lit")];
        if (lit.length && body.scrollHeight > body.clientHeight) {
          const a = lit[0].offsetTop, b = lit[lit.length - 1].offsetTop + lit[lit.length - 1].offsetHeight;
          body.scrollTop = Math.max(0, (a + b) / 2 - body.clientHeight / 2);
        }
        more(insetEl, body);
      }
    }
    const left = s.side === "left" ? SIDE : s.side === "center" ? Math.round((innerWidth - w) / 2) : innerWidth - SIDE - w;
    Object.assign(insetEl.style, { left: left + "px", top: top + "px", width: w + "px" });
    const name = insetEl.querySelector(".phv-in-title b");  // a long name gets smaller before it is cut short
    if (name) {
      name.style.fontSize = "";
      for (let f = 21; f >= 15 && name.scrollWidth > name.clientWidth + 1; f--) name.style.fontSize = f + "px";
    }
  }
  const insetUp = () => !!(insetEl && insetEl.classList.contains("on") && !insetEl.classList.contains("hid"));
  function insetPart(text) {  // inset=<words>: the smallest line (or paragraph) of the inset holding them; inset=: all
    if (!insetEl) return null;
    if (!text.trim()) return insetEl;
    const wants = text.split(" && ").map(norm);
    let best = null, bestLen = 1e9;
    for (const el of insetEl.querySelectorAll(".phv-in-page span, .phv-ln, .phv-in-title b")) {
      const t = norm(el.textContent || "");
      if (wants.every((w) => t.includes(w)) && t.length < bestLen) { best = el; bestLen = t.length; }
    }
    return best;
  }
  function clipped(el, r) {  // cut off by a box that scrolls (a dialog's body), though the screen has room for it
    for (let n = el.parentElement; n && n !== document.body && n !== document.documentElement; n = n.parentElement) {
      if (n.scrollHeight > n.clientHeight + 1 && getComputedStyle(n).overflowY !== "visible") {
        const b = n.getBoundingClientRect();
        if (r.top < b.top - 1 || r.bottom > b.bottom + 1) return true;
      }
      if (n.tagName === "DIALOG") break;
    }
    return false;
  }
  function raise() {  // the last thing shown in the top layer is on top: show the layer again over a new dialog
    try { if (root.matches(":popover-open")) root.hidePopover(); root.showPopover(); } catch (e) {}
  }
  function visible(el) {
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    const s = getComputedStyle(el);
    return s.visibility !== "hidden" && s.display !== "none" && s.opacity !== "0";
  }
  const norm = (s) => s.replace(/[“”]/g, '"').replace(/[‘’]/g, "'").replace(/\s+/g, " ").trim().toLowerCase();
  function find(target) {
    // css=..., row=<a field's label> (the label and its value or box), exact=<an element's whole text>, or text:
    // the smallest visible element whose text holds it. In an open dialog, only the dialog. inset=<words>: a part
    // of the inset (insetPart).
    if (!target) return null;
    if (target.startsWith("css=")) {
      return [...document.querySelectorAll(target.slice(4))].find(visible) || null;
    }
    if (target.startsWith("inset=")) return insetPart(target.slice(6));
    if (target.startsWith("row=")) return row(target.slice(4));
    const exact = target.startsWith("exact=");
    // "A && B": the smallest element holding every part (a history row: its step and who did it)
    const wants = target.replace(/^(text|exact)=/, "").split(" && ").map(norm);
    const scope = document.querySelector("dialog[open]") || document.body;
    let best = null, bestLen = 1e9;
    for (const el of scope.querySelectorAll("*")) {
      if (el.closest("#phv-root") || ["SCRIPT", "STYLE", "SVG", "PATH"].includes(el.tagName.toUpperCase())) continue;
      const t = norm(el.innerText || el.value || "");
      const ok = exact ? t === wants[0] : wants.every((w) => t.includes(w));
      // shortest text wins; on a tie, the inner element (a table cell's link, not the cell)
      const better = t.length < bestLen || (t.length === bestLen && best && best.contains(el));
      if (ok && better && visible(el)) { best = el; bestLen = t.length; }
    }
    return best;
  }
  function row(label) {  // a field: its label with its value (a table row, a dt and its dd) or its input
    const want = norm(label);
    const scope = document.querySelector("dialog[open]") || document.body;
    let best = null, bestLen = 1e9;
    for (const el of scope.querySelectorAll("th, dt, label, legend")) {
      const t = norm(el.innerText || "");
      if (t.startsWith(want) && t.length < bestLen && visible(el)) { best = el; bestLen = t.length; }
    }
    if (!best) return null;
    const tr = best.closest("tr");
    if (tr) return tr;
    if (best.tagName === "LEGEND") return best.closest("fieldset");
    if (best.tagName === "DT") return best.nextElementSibling ? [best, best.nextElementSibling] : best;
    const ctl = (best.htmlFor && document.getElementById(best.htmlFor)) ||
      best.querySelector("input, select, textarea");
    if (ctl && ctl !== best) return [best, ctl];
    for (let n = best.nextElementSibling; n; n = n.nextElementSibling) {
      if (n.matches("input, select, textarea, fieldset") || n.querySelector("input, select, textarea")) return [best, n];
      if (n.matches("label")) break;
    }
    return best;
  }
  function rect(el) {  // one element's box, or the box around several
    if (!Array.isArray(el)) return el.getBoundingClientRect();
    const rs = el.filter(Boolean).map((e) => e.getBoundingClientRect());
    const l = Math.min(...rs.map((r) => r.left)), t = Math.min(...rs.map((r) => r.top));
    const r = Math.max(...rs.map((r) => r.right)), b = Math.max(...rs.map((r) => r.bottom));
    return { left: l, top: t, right: r, bottom: b, width: r - l, height: b - t };
  }
  // ---- a callout's label goes beside its box, where there is room: above it (lined up with the box's left edge, or
  // its right), below it (the same), right of it or left of it. Each place is scored by what the label would cover
  // there, worst first: its own box; the other callouts' boxes and the labels placed before it; what the scene uses
  // next while this one is up (the recorder's `avoid`: the targets it shows, clicks or types into, up to the next
  // callout's); the lower third; the captions' room at the bottom; the stage strip and the screen's edges. The first
  // place with the least to cover wins, and the label stays there while nothing comes under it, so it doesn't jump
  // about as the page scrolls. `place` (above, below, left or right) chooses the side.
  const GAP = 12, EDGE = 8;
  const SPOTS = [["above", "start"], ["above", "end"], ["below", "start"], ["below", "end"], ["right"], ["left"]];
  const grow = (r, d) => ({ left: r.left - d, top: r.top - d, right: r.right + d, bottom: r.bottom + d });
  const area = (a, b) => Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left)) *
    Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));
  function spot([side, align], bx, tw, th, top) {
    if (side === "above" || side === "below") {
      const x = align === "end" ? bx.right - tw : bx.left;
      return { x: Math.min(Math.max(EDGE, x), innerWidth - tw - EDGE),
               y: side === "above" ? bx.top - th - GAP : bx.bottom + GAP };
    }
    const mid = (bx.top + bx.bottom) / 2 - th / 2;  // level with the box's middle, kept between the strip and captions
    return { x: side === "right" ? bx.right + GAP : bx.left - tw - GAP,
             y: Math.max(top, Math.min(mid, innerHeight - CAPTIONS - th)) };
  }
  function place(b) {
    const r = b.el ? rect(b.el) : null;
    if (!r) return;
    const pad = 8, bx = grow(r, pad);
    Object.assign(b.box.style, { left: bx.left + "px", top: bx.top + "px", width: bx.right - bx.left + "px",
                                 height: bx.bottom - bx.top + "px" });
    const tw = b.tag.offsetWidth, th = b.tag.offsetHeight, vw = innerWidth, vh = innerHeight;
    const top = EDGE + stripRoom(), far = 1e5;  // never under the stage strip
    const keep = [[grow(bx, 6), 20, "its own box"]];  // [a rectangle, its weight, what it is]
    let before = true;
    for (const [id, o] of boxes) {
      if (o === b) { before = false; continue; }
      if (o.drawn) keep.push([grow(o.drawn, 6), 8, `callout ${id}'s box`]);
      if (before && o.at) keep.push([grow(o.at, 4), 8, `callout ${id}'s label`]);
    }
    for (const n of b.near) {
      const first = Array.isArray(n) ? n[0] : n;
      if (!first || !first.isConnected) continue;
      const nr = rect(n);
      if (nr.width + nr.height >= 2) keep.push([grow(nr, 4), 6, "what the scene uses next"]);
    }
    if (lowerUp()) keep.push([grow(lowerEl.getBoundingClientRect(), 4), 6, "the lower third"]);
    if (insetUp()) {  // what the inset shows; a little less, for a label on a part of it
      const first = Array.isArray(b.el) ? b.el[0] : b.el;
      keep.push([grow(insetEl.getBoundingClientRect(), 4), insetEl.contains(first) ? 3 : 6, "the inset"]);
    }
    keep.push([{ left: -far, top: vh - CAPTIONS, right: far, bottom: far }, 4, "the captions' room"],
              [{ left: -far, top: -far, right: far, bottom: top }, 10, stripRoom() ? "the stage strip" : "the screen's edge"],
              [{ left: -far, top: vh, right: far, bottom: far }, 8, "the screen's edge"],
              [{ left: -far, top: -far, right: 0, bottom: far }, 12, "the screen's edge"],
              [{ left: vw, top: -far, right: far, bottom: far }, 12, "the screen's edge"]);
    const at = (p) => ({ left: p.x, top: p.y, right: p.x + tw, bottom: p.y + th });
    const cost = (p) => keep.reduce((n, [k, w]) => n + w * area(at(p), k), 0);
    const asked = SPOTS.filter(([side]) => side === b.place), cands = asked.length ? asked : SPOTS;
    let best = null;
    cands.forEach((sp, i) => {
      const p = spot(sp, bx, tw, th, top), c = cost(p) + i;  // + i: on a tie, the earlier place
      if (!best || c < best.c) best = { sp, p, c };
    });
    const was = cands.find((sp) => b.sp && sp.join() === b.sp.join());
    if (was) {  // where it was, unless somewhere else is clearly better now
      const p = spot(was, bx, tw, th, top), c = cost(p) + cands.indexOf(was);
      if (c <= best.c + 600) best = { sp: was, p, c };
    }
    b.sp = best.sp;
    const x = Math.min(Math.max(EDGE, best.p.x), vw - tw - EDGE), y = Math.min(Math.max(top, best.p.y), vh - th - EDGE);
    Object.assign(b.tag.style, { left: x + "px", top: y + "px" });
    b.drawn = bx; b.at = at({ x, y });
    b.covers = [...new Set(keep.filter(([k]) => area(b.at, k) > 0).map(([, , what]) => what))];
  }
  function loop() { boxes.forEach(place); raf = requestAnimationFrame(loop); }

  window.__phv = {
    find: (t) => !!find(t),
    el(target, clickable) {  // the element itself, for the recorder to click or type into
      let el = find(target);
      if (!el || !clickable) return el;
      if (Array.isArray(el)) el = el[el.length - 1];  // a field: its input
      return el.closest("button, a, summary, label, select, input, textarea, [role=button], [contenteditable]") || el;
    },
    raise() { ensure(); raise(); },
    inView(target) {  // between the strip (and a lower third at the top) and the captions, and not scrolled away
      const el = typeof target === "string" ? find(target) : target;
      if (!el) return true;
      const r = rect(el), first = Array.isArray(el) ? el[0] : el;
      if (insetEl && insetEl.contains(first)) {  // a part of the inset: in view unless its window has moved off it
        const body = insetEl.querySelector(".phv-in-body");
        if (!body || !body.contains(first)) return true;
        const b = body.getBoundingClientRect();
        return r.top >= b.top && r.bottom <= b.bottom;
      }
      let top = 70 + stripRoom();
      if (lowerUp() && lowerEl.dataset.at === "top") top = Math.max(top, lowerEl.getBoundingClientRect().bottom + 10);
      if (first.closest("dialog") && clipped(first, r)) return false;
      return r.top >= top && r.bottom <= innerHeight - CAPTIONS;
    },
    scrollTo(target) {  // bring the target to the middle of the viewport, smoothly
      const el = typeof target === "string" ? find(target) : target;
      if (!el) return;
      const first = Array.isArray(el) ? el[0] : el;
      if (insetEl && insetEl.contains(first)) {  // a line of the inset: its window moves to it; the page stays
        const body = insetEl.querySelector(".phv-in-body");
        if (body && body.contains(first)) {
          const b = body.getBoundingClientRect(), r = first.getBoundingClientRect();
          body.scrollBy({ top: r.top + r.height / 2 - (b.top + b.height / 2), behavior: "smooth" });
        }
        return;
      }
      if (first.closest("dialog")) return first.scrollIntoView({ behavior: "smooth", block: "center" });
      // as a person scrolls, by the wheel: Nova puts a page with an office file back where it was when it moves before
      // anyone has touched it (holdOfficeScroll)
      window.dispatchEvent(new WheelEvent("wheel"));
      const r = rect(el), se = document.scrollingElement || document.documentElement;
      let by = r.top + r.height / 2 - innerHeight * 0.45;
      const free = se.scrollHeight - innerHeight - scrollY;  // how far the page can scroll down from here
      if (by > free) {
        // near the page's end: as far as it goes, and at least far enough to clear the captions, with an empty strip
        // past the end for the rest (only as tall as that, and only ever taller while this page is up, so the page
        // never jumps back)
        by = Math.max(free, Math.min(by, r.bottom - (innerHeight - CAPTIONS - 40)));
        if (by > free) {
          let room = document.getElementById("phv-room");
          if (!room) {
            room = document.createElement("div"); room.id = "phv-room";
            room.style.cssText = "position:absolute;left:0;width:1px;height:1px;visibility:hidden;pointer-events:none";
            document.documentElement.appendChild(room);
          }
          room.style.top = `${Math.ceil(scrollY + by + innerHeight) - 1}px`;
        }
      }
      scrollBy({ top: by, behavior: "smooth" });
    },
    point(target) {  // the centre of the target, in the viewport
      const el = typeof target === "string" ? find(target) : target;
      if (!el) return null;
      const r = rect(el);
      return [r.left + Math.min(r.width / 2, 60), r.top + r.height / 2];
    },
    box(id, target, label, kind, opts) {
      // opts: {place: "above", "below", "left" or "right" (else wherever there's most room), avoid: [targets or
      // elements its label keeps clear of]}
      ensure(); raise();
      const el = typeof target === "string" ? find(target) : target;
      const k = KIND[kind] || KIND.rule;
      const box = document.createElement("div"); box.className = "phv-box";
      const tag = document.createElement("div"); tag.className = "phv-tag";
      tag.innerHTML = `<small>${k.name}</small>`; tag.appendChild(document.createTextNode(label));
      for (const n of [box, tag]) { n.style.setProperty("--c", k.color); n.style.setProperty("--s", k.soft); }
      if (!el) {  // nothing to box: the label alone, top right
        box.style.display = "none";
        Object.assign(tag.style, { right: "40px", top: 96 + stripRoom() + "px" });
      }
      const near = [];
      for (const t of (opts && opts.avoid) || []) {
        let n = null;
        try { n = typeof t === "string" ? find(t) : t; } catch (e) {}
        if (n) near.push(n);
      }
      root.appendChild(box); root.appendChild(tag);
      if (boxes.has(id)) this.unbox(id);
      const b = { el, box, tag, near, place: (opts && opts.place) || null };
      boxes.set(id, b);
      if (el) place(b);
      else { const tr = tag.getBoundingClientRect(); b.at = { left: tr.left, top: tr.top, right: tr.right, bottom: tr.bottom }; }
      requestAnimationFrame(() => { box.classList.add("on"); tag.classList.add("on"); });
      if (!raf) loop();
      return !!el;
    },
    label(id) {  // where callout id's label went ("above start": above the box, lined up with its left), and what it covers
      const b = boxes.get(id);
      if (!b) return null;
      return b.el ? { side: (b.sp || []).join(" "), covers: b.covers || [] } : { side: "alone", covers: [] };
    },
    unbox(id) {
      const ids = id === undefined || id === "all" ? [...boxes.keys()] : [id];
      for (const i of ids) {
        const b = boxes.get(i); if (!b) continue;
        b.box.classList.remove("on"); b.tag.classList.remove("on");
        setTimeout(() => { b.box.remove(); b.tag.remove(); }, 400);
        boxes.delete(i);
      }
    },
    move(x, y, ms) {
      ensure(); raise();
      cursor.style.transitionDuration = (ms || 700) + "ms";
      cursor.style.transform = `translate(${x - 4}px,${y - 2}px)`;
      store("phv-cursor", [x - 4, y - 2]);
    },
    ripple(x, y) {
      ensure();
      const r = document.createElement("div"); r.className = "phv-ripple";
      Object.assign(r.style, { left: x + "px", top: y + "px" });
      root.appendChild(r); setTimeout(() => r.remove(), 700);
    },
    hideCursor(on) { ensure(); cursor.style.display = on ? "none" : ""; },
    lower(text) {  // a lower third (a line of small print; its place: lowerAt), or null to take it down
      ensure(); raise();
      try { text ? sessionStorage.setItem("phv-lower", JSON.stringify(text)) : sessionStorage.removeItem("phv-lower"); }
      catch (e) {}
      if (text) return relower(text);
      if (lowerEl) { const el = lowerEl; lowerEl = null; el.classList.remove("on"); setTimeout(() => el.remove(), 450); }
    },
    lowerAt(where, animate) {  // where the lower third goes ("bottom", "top" or px up), from the recorder
      window.__phvLowerAt = where; ensure();
      if (!lowerEl) return;
      if (animate) relower(lowerEl.textContent); else placeLower();
    },
    strip(state, animate) {  // the stage strip: {track: [...], stage, on, name}, from the recorder (Recorder.strip)
      window.__phvStrip = state; ensure(); raise(); drawStrip(!!animate);
    },
    inset(state, animate) {  // the inset (pipeline/inset.py's state), or null to take it down, from Recorder.inset
      window.__phvInset = state; ensure(); raise(); drawInset(!!animate);
    },
    insetRoom() { return insetBand()[1] - TITLE; },  // the height a PDF's page is drawn at, to fill the room
    covered(on) {  // a card laid over the page (Recorder.cover): the strip and the inset fade with it
      covered = !!on; ensure(); if (stripEl) stripEl.classList.toggle("hid", covered);
      if (insetEl) insetEl.classList.toggle("hid", covered);
    },
    stripRoom,
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", ensure); else ensure();
  // the hub's stylesheets may still be loading at DOMContentLoaded: their sticky bars and dialogs are fitted again
  addEventListener("load", () => {
    if (!root || location.protocol === "file:") return;
    if (stripUp()) shift(true, false);
    fitDialogs();
  });
})();
