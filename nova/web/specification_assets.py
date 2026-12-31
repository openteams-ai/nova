"""Styles and script of what a specification says, on its page and in its form (``specification_lines.py``). Appended to the site's own after
``nova/web/assets.py``. Without the script a type that is offered is a ticked box and a workflow is a choice, and all of it can be sent."""
from __future__ import annotations

SPECIFICATION_CSS = """
/* the records that are there when a workflow is changed (``state_move_pages.py``) */
.mv-rows{margin:12px 0;padding:0;list-style:none;border-top:1px solid var(--border)}
.mv-row{display:grid;grid-template-columns:minmax(0,3fr) minmax(0,2fr) minmax(0,3fr);gap:4px 16px;align-items:center;margin:0;padding:10px 0;border-bottom:1px solid var(--border)}
.mv-from{min-width:0;overflow-wrap:anywhere}.mv-from b{display:block}.mv-from small{display:block;font-size:12px;color:var(--subtle)}
.mv-to{display:flex;flex-wrap:wrap;gap:4px 8px;align-items:center;min-width:0;margin:0}.mv-to select{flex:1 1 160px;min-width:0;max-width:100%}
.mv-choice{display:flex;gap:8px;align-items:flex-start;margin:8px 0}.mv-choice input{width:auto;flex:none;margin-top:3px}
.mv-choice b{display:block}.mv-choice small{display:block;font-size:12px;color:var(--subtle)}
.mv-effects dt{font-size:13px;color:var(--subtle)}.mv-effects dd{margin:0 0 8px}
@media (max-width:640px){.mv-row{grid-template-columns:minmax(0,1fr)}}
.spec-lines{margin:0;padding:0;list-style:none;border-top:1px solid var(--border)}
.spec-line{display:grid;grid-template-columns:minmax(200px,2fr) 5fr;gap:4px 24px;align-items:start;min-width:0;margin:0;padding:10px 0;border-bottom:1px solid var(--border)}
.spec-what{display:flex;gap:10px;align-items:flex-start;min-width:0;overflow-wrap:anywhere}.spec-what>svg{flex:none;width:20px;height:20px;fill:none;stroke:var(--subtle);stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.spec-what>span{min-width:0}.spec-what b{display:block;font-weight:600;font-size:14px;line-height:20px;color:var(--fg)}
.spec-what small{display:block;font-size:12px;line-height:16px;font-weight:400;color:var(--subtle)}
.spec-mark{flex:none;padding:0 8px;border-radius:999px;background:var(--loz-new-bg);color:var(--loz-new-fg);font-size:12px;line-height:20px;white-space:nowrap}.spec-mark[hidden]{display:none}.spec-left{display:flex;flex-wrap:wrap;gap:4px 8px;align-items:center;margin:8px 0 12px}
.spec-offered{counter-reset:spec}.spec-offered>.spec-line{grid-template-columns:minmax(0,1fr) auto;align-items:center}
.spec-follow{min-width:0}div.spec-follow:has(>.spec-now){display:flex;flex-wrap:wrap;gap:4px 12px;align-items:flex-start}
.spec-now,.spec-said{display:flex;flex-direction:column;gap:4px;flex:1 1 240px;min-width:0}
.spec-name{font-size:14px;line-height:20px;color:var(--fg);overflow-wrap:anywhere}.spec-name b{font-weight:500}.spec-name small{font-size:12px;color:var(--subtle)}
.spec-states{display:flex;flex-wrap:wrap;gap:4px}
.spec-state{display:inline-flex;gap:5px;align-items:center;max-width:100%;padding:0 8px;border:1px solid var(--border);border-radius:999px;color:var(--subtle);font-size:12px;line-height:18px}
.spec-state::before{content:"";flex:none;width:8px;height:8px;border-radius:50%;background:var(--lozb-default-bg)}.spec-state.inprogress::before{background:var(--lozb-inprogress-bg)}
.spec-state.success::before{background:var(--lozb-success-bg)}.spec-state.moved::before{background:var(--lozb-moved-bg)}.spec-state.removed::before{background:var(--lozb-removed-bg)}
.spec-without{font-size:13px;line-height:20px;color:var(--subtle)}.spec-lines+.spec-without{margin:8px 0 0}ul.spec-spaces{display:flex;flex-wrap:wrap;gap:0 20px}.space-pick-one{flex:1 0 100%}.spec-redraw[hidden]{display:none}.spec-new{display:flex;gap:8px;align-items:flex-end}.spec-new>label{flex:1;min-width:0}.spec-new>.btn{flex:0 0 auto}.space-pick-one:not(:has(>label>input:checked))>.space-then{display:none}
ul.space-five{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,160px),1fr));gap:12px}ul.space-five>li>b{display:block}ul.space-five>li{overflow-wrap:anywhere}.space-then{margin:0 0 6px 26px}.space-pick-one .space-then>p{margin-left:0}.space-then-pick{display:block}.space-then-pick span{display:block}.space-pick-one p{margin:0 0 6px 26px}.spaces-using details>summary{cursor:pointer;color:var(--link)}
:is(.set-who,.set-flows) tbody tr>*{vertical-align:baseline}:is(.set-who,.set-flows) tbody th{border-bottom:0}:is(.set-who,.set-flows) tbody tr+tr>*{border-top:1px solid var(--border)}
fieldset:is(.spec-follows,.spec-types,.spec-pick>fieldset){min-width:0;margin:0;padding:0;border:0}.spec-follow fieldset{min-width:0;margin:0;padding:0;border:0}
fieldset:is(.spec-follows,.spec-types){margin-top:12px}fieldset:is(.spec-follows,.spec-types)>legend{padding:0;font-size:14px;line-height:20px;font-weight:600;color:var(--fg)}
fieldset:is(.spec-follows,.spec-types)>p{margin:0 0 8px;font-size:13px;line-height:20px}
.spec-pick{margin:0;padding:0;border:1px solid transparent;border-radius:var(--radius-md)}
.spec-pick>summary{display:flex;flex-wrap:wrap;gap:4px 12px;align-items:flex-start;margin:-6px -8px;padding:6px 8px;list-style:none;border-radius:var(--radius-md);cursor:pointer}
.spec-pick>summary::-webkit-details-marker{display:none}.spec-pick>summary:hover{background:var(--hover)}.spec-pick>summary:focus-visible{outline:2px solid var(--brand);outline-offset:0}
.spec-change{flex:none;color:var(--link);font-size:14px;line-height:20px}.spec-pick>summary:hover .spec-change{text-decoration:underline}
.spec-pick[open]{margin-bottom:4px}.spec-pick[open]>summary{margin-bottom:0}.spec-pick>fieldset{display:grid;gap:4px;margin-top:8px}
form .spec-opt{display:flex;gap:4px;align-items:flex-start;margin:0;padding:8px 10px;border:1px solid var(--border);border-radius:var(--radius-md);background:var(--surface);font-weight:400;cursor:pointer}
.spec-opt:hover{background:var(--hover)}.spec-opt:has(input:checked){border-color:var(--brand);box-shadow:inset 0 0 0 1px var(--brand)}
.spec-opt:has(input:focus-visible){outline:2px solid var(--brand);outline-offset:2px}.spec-opt input{flex:none;margin-top:2px}
.spec-not{margin:8px 0 4px;font-size:13px;line-height:20px;color:var(--subtle)}.spec-not p{margin:0;font-weight:600}.spec-not ul{margin:0;padding-left:20px}.spec-not b{font-weight:600}
form:has(input[name=offers][value=listed]:checked) .when-every,form:not(:has(input[name=offers][value=listed]:checked)) .when-listed{display:none}
ol.spec-ticks{margin:0;padding:0;list-style:none;border-top:1px solid var(--border)}
.spec-ticks>li{display:flex;gap:8px;align-items:center;margin:0;padding:6px 0;border-bottom:1px solid var(--border)}.spec-ticks>li[hidden]{display:none}
form .spec-tick{display:flex;flex:1 1 auto;gap:8px;align-items:flex-start;min-width:0;margin:0;font-weight:400;cursor:pointer}.spec-tick>input{flex:none;margin:2px 0 0}
.spec-ordered .spec-tick{cursor:default}.spec-ordered .spec-tick>input{display:none}
.spec-of{flex:0 0 100%;order:3;min-width:0}details.spec-of>summary{cursor:pointer;color:var(--link);font-size:13px;line-height:20px;padding:2px 0 2px 24px}
details.spec-of>:not(summary){margin-left:24px}.spec-of h4{margin:8px 0 4px;font-size:13px;line-height:20px}.spec-offered>.spec-line>.spec-of{grid-column:1/-1;display:grid;gap:8px;padding-left:30px}
.spec-ticks>li:has(>.spec-of){flex-wrap:wrap}.spec-types .spec-ticks>li:not(:has(>.spec-tick>input:checked))>.spec-acts{display:none}
form:has(input[name=offers][value=listed]:checked) .spec-ticks>li:not(:has(>.spec-tick>input:checked))>.spec-of{display:none}
.spec-acts{display:flex;flex:none;gap:2px}.spec-acts button{width:32px;height:32px;min-height:0;padding:0;font-size:16px;line-height:1}
.spec-acts button:disabled{background:none;opacity:.35}.spec-none{margin:0;padding:10px 0;color:var(--subtle)}
form label.spec-add{display:block;max-width:480px;margin:12px 0 0}
.spec-says>h3{margin:20px 0 6px;font-size:14px;line-height:20px;display:flex;flex-wrap:wrap;gap:4px 8px;align-items:center}
.spec-slots{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px 16px;min-width:0}.spec-slots>.spec-usual-all{grid-column:1/-1;margin:0;font-size:13px;line-height:20px}small.spec-not-used{display:block;font-size:12px;line-height:16px;color:var(--subtle)}.spec-slot{display:flex;flex-direction:column;gap:2px;align-items:flex-start;min-width:0;font-size:14px;line-height:20px;overflow-wrap:anywhere}
.spec-slot-name{font-size:12px;line-height:16px;font-weight:600;color:var(--subtle)}.spec-slot b{font-weight:500}.spec-slot select{width:100%;margin:0}.spec-usual{color:var(--subtle)}.spec-acts{display:flex;flex-wrap:wrap;gap:4px 12px;margin-top:4px}
.spec-panel{max-width:360px;margin:0;padding:8px 12px;list-style:none;border:1px solid var(--border);border-radius:var(--radius-md);background:var(--sunken)}
.spec-panel ul{margin:0;padding:0;list-style:none}.spec-panel li{margin:0}.spec-panel li:not(.spec-panel-head){display:flex;gap:8px;align-items:center;padding:4px 0;font-size:14px;line-height:20px;overflow-wrap:anywhere}
.spec-panel-head{padding:4px 0}.spec-panel-head>b{font-size:12px;line-height:16px;font-weight:600;color:var(--subtle)}
.spec-panel svg{flex:none;width:16px;height:16px;fill:none;stroke:var(--subtle);stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.spec-panel-rows>li{flex-wrap:wrap;align-items:flex-end;padding:8px 0}.spec-panel-rows label{display:block;flex:1 1 180px;min-width:0;margin:0;font-weight:400}.spec-panel-rows label.p-shows{flex:0 1 240px}
.spec-panel-rows label>span{display:block;font-size:12px;line-height:16px;font-weight:600;color:var(--subtle)}.spec-panel-rows :is(input,select){width:100%;margin:0}
.spec-panel-rows .spec-acts{margin-left:auto}.spec-panel-rows>li:not(:has(.p-shows option[value=kind]:checked)) .p-type,.spec-panel-rows>li:not(:has(.p-shows :is(option[value=kind],option[value=view]):checked)) .p-view,
.spec-panel-rows>li:not(:has(.p-shows option[value=heading]:checked)) .p-text{display:none}
.spec-more-lines{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0 0}
.spec-may .spec-no,.spec-may .spec-not-used{margin:6px 0 0;font-size:13px;line-height:20px;color:var(--subtle)}.spec-may{padding:12px 0 14px;border-bottom:1px solid var(--border)}.permission-lines+p{margin-top:12px}.spec-may-of{display:flex;gap:8px 16px;align-items:center;justify-content:space-between}.spec-may-of h3{margin:0;min-width:0;font-size:14px;line-height:20px;overflow-wrap:anywhere}
.spec-may dl{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr));gap:4px 32px;margin:6px 0 0}.spec-may dl>div{display:grid;grid-template-columns:80px minmax(0,1fr);gap:8px;align-items:start;padding:3px 0}
.spec-may dt{margin:0;font-size:13px;line-height:24px;font-weight:600;color:var(--subtle)}.spec-may dd{display:flex;flex-wrap:wrap;gap:4px 8px;align-items:center;margin:0;min-height:24px;min-width:0;font-size:14px;line-height:20px;overflow-wrap:anywhere}
.spec-fields{margin:8px 0 0;padding-left:12px;border-left:3px solid var(--border)}.spec-fields h4{margin:0;font-size:13px;line-height:20px}.spec-fields h5{margin:0;font-size:14px;line-height:20px;min-width:0;overflow-wrap:anywhere}.spec-field-list{list-style:none;margin:0;padding:0}.spec-field-list>li{padding:6px 0 0}.spec-fields p{margin:6px 0 0}
ul.spec-tags{display:flex;flex-wrap:wrap;gap:4px;margin:0;padding:0;list-style:none}.spec-tags li{margin:0;padding:0;min-width:0}.spec-tags .chip{height:auto;min-height:24px;max-width:100%;padding:0 8px;font-size:13px;line-height:20px;overflow-wrap:anywhere}
fieldset.spec-who>p{flex:0 0 100%;margin:0}.spec-who .pick{flex:0 0 100%;min-width:0}.spec-who .pick>label{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}fieldset.spec-who:has(>.by-word>input:checked) :is(.pick,.pick-from){display:none}
ul.spec-steps{display:grid;gap:8px;margin:0 0 8px;padding:0;max-width:80ch}.spec-steps li{margin:0;padding:0;overflow-wrap:anywhere}.spec-does>p{margin:0 0 8px}
.spec-reach{margin:0 0 16px}.spec-reach>p{margin:0 0 4px}
@media (max-width:640px){
.spec-line{grid-template-columns:minmax(0,1fr);gap:6px}.spec-line>.spec-follow{padding-left:30px}
.spec-line>.spec-slots{grid-template-columns:minmax(0,1fr);padding-left:30px}.spec-of .spec-slots,.spec-line>.spec-of>.spec-slots{grid-template-columns:minmax(0,1fr)}.spec-panel-rows label,.spec-panel-rows label.p-shows{flex:1 1 100%}.spec-slot select,.spec-panel-rows :is(input,select){min-height:44px}
.spec-pick>summary,details.spec-of>summary{min-height:44px}details.spec-of>summary{display:list-item;align-content:center;padding-left:0}details.spec-of>:not(summary),.spec-offered>.spec-line>.spec-of{margin-left:0;padding-left:0}.spec-acts button{width:44px;height:44px}.spec-now,.spec-said{flex-basis:180px}
}
"""

SPECIFICATION_JS = r"""
// What a specification says, in its form (``specification_lines.py``).
(function () {
  "use strict";
  const { el } = window.PH;

  // Rows that a person puts in an order: each with the ways to move it and to take it out. ``o``: ``now()`` the rows there are, ``title(li)``,
  // ``take(li)`` takes one out, ``changed(words)`` draws them again and says it, ``after()`` where the cursor goes when none is left.
  function ordered(o) {
    const button = (li, act, sign, go) => el("button", { type: "button", class: "subtle", "data-act": act, onclick: go }, sign);
    const at = (li, act) => li.querySelector("[data-act=" + act + "]");
    function move(li, by) {
      const all = o.now(), i = all.indexOf(li), to = all[i + by];
      if (!to) return;
      if (by < 0) to.before(li); else to.after(li);
      o.changed(o.title(li) + ": " + (i + by + 1) + " of " + all.length + ".");
      const [same, other] = by < 0 ? ["up", "down"] : ["down", "up"];   // at the end of the way the other one has the cursor
      (at(li, same).disabled ? at(li, other) : at(li, same)).focus();
    }
    function out(li) {
      const all = o.now(), next = all[all.indexOf(li) + 1] || all[all.indexOf(li) - 1], words = o.title(li);
      o.take(li);
      o.changed(words + ": taken out.");
      (next ? at(next, "out") : o.after()).focus();
    }
    return {
      acts: (li) => li.append(el("span", { class: "spec-acts" }, button(li, "up", "↑", () => move(li, -1)), button(li, "down", "↓", () => move(li, 1)),
        button(li, "out", "×", () => out(li)))),
      draw: () => o.now().forEach((li, i, all) => {
        at(li, "up").disabled = i === 0; at(li, "down").disabled = i === all.length - 1;
        for (const [act, words] of [["up", "Move up"], ["down", "Move down"], ["out", "Remove"]]) { at(li, act).title = words; at(li, act).setAttribute("aria-label", words + ": " + o.title(li)); }
      }),
    };
  }

  // The types a space offers: the ticked ones, in their order, and a search that adds one. The boxes stay and are what is sent, each named for
  // its place.
  function offered(set) {
    if (set.dataset.ready) return;
    set.dataset.ready = "1";
    const list = set.querySelector(".spec-ticks"), name = set.dataset.specTypes, rows = [...list.children];
    const box = (li) => li.querySelector("input[type=checkbox]"), title = (li) => li.dataset.name;
    const say = el("p", { class: "visually-hidden", role: "status" }), none = el("p", { class: "spec-none" }, "No type is chosen yet.");
    const on = () => [...list.children].filter((li) => box(li).checked);
    // where every type is offered and a row has more to say, the others stand there too, after those chosen
    const form = set.closest("form"), all = () => rows.some((li) => li.querySelector(".spec-of"))
      && !form.querySelector("input[name=offers][value=listed]:checked");
    const more = el("select", { "data-picker": "" }, el("option", { value: "" }, "Search types of record"),
      ...rows.map((li) => el("option", { value: box(li).value, "data-line": li.dataset.about || null, "data-from": li.dataset.from || null },
        li.dataset.from ? `${title(li)} (from ${li.dataset.from})` : title(li))));
    const order = ordered({ now: on, title, take: (li) => { box(li).checked = false; }, changed, after: () => more });
    function draw() {
      const now = on(), off = [...list.children].filter((li) => !box(li).checked);
      now.forEach((li) => { li.hidden = false; });
      off.forEach((li) => { li.hidden = !all(); });
      [...now, ...off].forEach((li, i) => { box(li).name = name + "." + i + ".type"; });
      rows.forEach((li, i) => {   // one that is in already says so, and is not chosen again
        const o = more.options[i + 1];
        o.disabled = box(li).checked;
        if (o.disabled) o.dataset.off = "in already"; else delete o.dataset.off;
      });
      none.hidden = now.length > 0;
      order.draw();
    }
    function changed(words) { draw(); say.textContent = words; list.dispatchEvent(new Event("change", { bubbles: true })); }
    function add(li) {
      const last = on().pop();
      if (last) last.after(li); else list.prepend(li);
      box(li).checked = true;
      changed(title(li) + ": added.");
      li.scrollIntoView({ block: "nearest" });
    }
    set.classList.add("spec-ordered");
    rows.forEach(order.acts);
    more.addEventListener("change", () => {
      const li = rows.find((x) => box(x).value === more.value);
      more.value = "";
      if (li) add(li);
    });
    set.append(none, el("label", { class: "spec-add" }, "Add a type", more), say);
    form.addEventListener("change", (ev) => { if (ev.target.name === "offers") draw(); });
    draw();
  }

  // What the left panel lists: its lines, in an order. The blank one that the page has for whoever has no script is what "Add a line" adds.
  function panel(set) {
    if (set.dataset.ready) return;
    set.dataset.ready = "1";
    const list = set.querySelector(".spec-panel-rows"), usual = [...set.querySelector("template").content.children], name = set.dataset.specPanel;
    const now = () => [...list.children], say = el("p", { class: "visually-hidden", role: "status" });
    const title = (li) => { const s = li.querySelector(".p-shows select"), t = li.querySelector(".p-text input").value;
      return s.value === "heading" && t ? "the heading " + t : s.value ? s.selectedOptions[0].text : "a line that says nothing yet"; };
    const more = el("button", { type: "button", class: "btn subtle", onclick: () => { const li = blank(); put(li); changed("A line more."); li.querySelector("select").focus(); } }, "Add a line");
    const start = el("button", { type: "button", class: "btn subtle", onclick: () => { usual.forEach((x) => put(x.cloneNode(true))); changed("Standard's lines are here to change."); now()[0].querySelector("select").focus(); } },
      "Start with what Standard lists");
    const order = ordered({ now, title, take: (li) => li.remove(), changed, after: () => more });
    function blank() {
      const li = usual[0].cloneNode(true);
      li.querySelectorAll("select,input").forEach((x) => { x.value = ""; });
      return li;
    }
    function put(li) { order.acts(li); list.append(li); window.PH.pickers(li); }
    function draw() {
      now().forEach((li, i) => li.querySelectorAll("[name]").forEach((x) => { x.name = name + "." + i + "." + x.name.split(".").pop(); }));
      more.disabled = now().length >= +set.dataset.max; start.hidden = now().length > 0;
      order.draw();
    }
    function changed(words) { draw(); say.textContent = words; list.dispatchEvent(new Event("change", { bubbles: true })); }
    list.querySelectorAll("[data-new]").forEach((li) => li.remove());
    now().forEach(order.acts);
    list.addEventListener("change", (ev) => { if (ev.target !== list) order.draw(); });
    set.append(el("div", { class: "spec-more-lines" }, more, start), say);
    draw();
  }

  // A screen chosen for a type: whether that is what Standard has.
  document.addEventListener("change", (ev) => {
    const slot = ev.target.closest && ev.target.closest(".spec-slot"), mark = slot && slot.querySelector(".spec-mark");
    if (mark) mark.hidden = !ev.target.selectedOptions[0].hasAttribute("data-unlike");
  });

  // What was chosen for a line is said where it stands closed; a click on it closes the choices, the arrow keys go on through them.
  document.addEventListener("change", (ev) => {
    const at = ev.target.closest && ev.target.closest(".spec-opt"), pick = at && at.closest(".spec-pick");
    if (!pick) return;
    pick.querySelector(".spec-now").innerHTML = at.querySelector(".spec-said").innerHTML;
    const mark = pick.querySelector("summary .spec-mark");
    if (mark) mark.hidden = !ev.target.hasAttribute("data-unlike");
  });
  document.addEventListener("click", (ev) => {
    const at = ev.target.closest && ev.target.closest(".spec-opt"), pick = at && ev.detail && at.closest(".spec-pick");
    if (pick) setTimeout(() => { pick.open = false; pick.querySelector("summary").focus(); });
  });

  // The record specification that a form is for: another one chosen, the form comes back for it, with what was typed.
  function redraws(select) {
    if (select.dataset.ready) return;
    select.dataset.ready = "1";
    const button = select.form.querySelector("button[name=_redraw]");
    button.hidden = true;
    select.addEventListener("change", () => select.form.requestSubmit(button));
  }

  window.PH.onDrawn((root) => { root.querySelectorAll("select[data-redraws]").forEach(redraws); root.querySelectorAll("[data-spec-types]").forEach(offered); root.querySelectorAll("[data-spec-panel]").forEach(panel); });
})();
"""
