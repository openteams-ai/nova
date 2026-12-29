"""A record's page on a phone, with a keyboard and in the dark (#610): nothing runs off the side at 390 px, what is pressed is at least
44 px high, Tab goes down the page as it is read, and every word can be read on what it stands on, in both themes."""
import json

import pytest

from chrome_helper import chrome_tab
from conftest import M, tree_org, visit_run
from dmstree import doc, folder, pdf, ref, space
from nova.live import live_of
from nova.web.server import App
from test_record_head import KEYS, UNTIL, site  # noqa: F401
from test_web import _ellen

# What can be pressed in the page's own part and is lower than 44 px: how far up and down from its middle a finger still finds it (its middle's own px and a rounded edge aside). A link
# inside a sentence (a p) is read, as WCAG has it, and one hidden from everybody but the mouse has its like beside it.
SMALL = """(() => {
  const out = [], within = (n, x, y) => { const at = document.elementFromPoint(x, y); return !!at && (n === at || n.contains(at) || at.contains(n) && at.tagName === "LABEL"); };
  for (const n of document.querySelectorAll("main a[href], main button, main summary, main input:not([type=hidden]), main select, main textarea")) {
    if (n.closest("p:not(.rec-alert):not(.rec-file-head), .doc-wrap, .doc-skip, [aria-hidden=true]") || !n.checkVisibility({ visibilityProperty: true, opacityProperty: true })) continue;
    n.scrollIntoView({ block: "center" });
    const b = n.getClientRects()[0]; if (!b || b.width < 2) continue;
    const x = b.left + Math.min(b.width / 2, 40), y = b.top + b.height / 2; let up = 0, down = 0;
    while (up < 44 && within(n, x, y - up - 1)) up++;
    while (down < 44 && within(n, x, y + down + 1)) down++;
    if (up + down < 42) out.push([n.tagName, n.textContent.trim().slice(0, 30), n.closest("[class]").className, up, down]);
  }
  return out; })()"""

# Each word's colour against what it stands on (WCAG's contrast): those under 4.5, or under 3 where they are large.
FAINT = """(() => {
  const rgb = (c) => { const m = c.match(/[\\d.]+/g).map(Number); return [m[0], m[1], m[2], m.length > 3 ? m[3] : 1]; };
  const over = (a, b) => [0, 1, 2].map((i) => a[i] * a[3] + b[i] * (1 - a[3])).concat(1);
  const light = (c) => { const [r, g, b] = c.slice(0, 3).map((v) => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; }); return .2126 * r + .7152 * g + .0722 * b; };
  const ground = (n) => { const up = []; for (let x = n; x; x = x.parentElement) up.push(rgb(getComputedStyle(x).backgroundColor)); return up.reverse().reduce((b, a) => over(a, b), [255, 255, 255, 1]); };
  const out = {}, walk = document.createTreeWalker(document.querySelector("main"), NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) {
    const t = walk.currentNode, n = t.parentElement;
    if (!t.data.trim() || !n.checkVisibility({ visibilityProperty: true }) || n.closest(".visually-hidden, script, style, [aria-hidden=true], :disabled, [aria-disabled=true]")) continue;
    const s = getComputedStyle(n), back = ground(n), a = light(over(rgb(s.color), back)), b = light(back), size = parseFloat(s.fontSize);
    const c = (Math.max(a, b) + .05) / (Math.min(a, b) + .05), need = size >= 24 || size >= 18.66 && s.fontWeight >= 700 ? 3 : 4.5;
    if (c < need) out[t.data.trim().slice(0, 30)] = [n.className, s.color, back.slice(0, 3).map(Math.round).join(), +c.toFixed(2)];
  }
  return out; })()"""
OPEN_ALL = "document.querySelectorAll('main .kv-foot details, main .rl-more, main .wfs-how, main .c-reply').forEach((d) => { d.open = true; })"


@pytest.fixture()
def pages(hub):
    """The pages looked at: a visit, a customer with all that is kept, a document with its file, a folder with one in it that holds some."""
    tree_org(hub)
    ellen = _ellen(hub)
    live_of(hub).comment(M(hub, "amara"), ellen, "Is the belt worn?")
    drafts = ref(folder(hub, "sam", "Drafts", ref(space(hub, "Projects"))))
    kept = ref(doc(hub, "sam", "Rota", drafts, ("Rota.pdf", pdf("one"))))
    doc(hub, "sam", "Last year", ref(folder(hub, "sam", "Kept", drafts)))
    return {"visit": ("amara", App(hub).record_href(hub.engine.run(visit_run(hub)["id"])["record"])),
            "customer": ("amara", f"/records/{ellen}"), "document": ("sam", f"/records/{kept}"),
            "folder": ("sam", f"/records/{drafts}")}


@pytest.mark.integration   # a browser
def test_on_a_phone_nothing_runs_off_the_side_and_what_is_pressed_is_44_px_high(pages, site):  # noqa: F811
    for name, (who, at) in pages.items():
        for more in ("", "?tab=links", "?tab=history", "?tab=work"):
            with chrome_tab(f"{site}{at}{more}", cookie=("nova_as", who), window=(390, 844)) as (_, _, run):
                assert run("document.documentElement.scrollWidth <= document.documentElement.clientWidth"), (name, more)
                small = run(SMALL)
                assert small == [], (name, more, small)
                run("document.querySelector('.c-new textarea').focus()")
                for menu in range(run("document.querySelectorAll('main .rec-menu > summary').length")):
                    run(f"document.querySelectorAll('main .rec-menu > summary')[{menu}].click()")
                    items = run("[...document.querySelectorAll('main .rec-menu[open] > ul :is(a, button)')].map((n) => { const b = n.getBoundingClientRect(); return [n.textContent.trim(), Math.round(b.height), b.left >= 0 && b.right <= innerWidth]; })")
                    assert items and all(h >= 44 and seen for _, h, seen in items), (name, items)


@pytest.mark.integration   # a browser
def test_on_a_phone_what_is_pressed_in_the_forms_a_record_opens_is_44_px_high(pages, site):  # noqa: F811
    who, at = pages["customer"]
    with chrome_tab(f"{site}{at}", cookie=("nova_as", who), window=(390, 844)) as (_, _, run):
        for menu, item in ((".rec-add", "Hazard"), (".rec-menu:not(.rec-add)", "Export")):
            run(f"""(() => {{ const m = document.querySelector('main {menu}'); m.open = true;
                [...m.querySelectorAll('a, button')].find((n) => n.textContent.trim() === {json.dumps(item)}).click(); }})()""")
            assert run(UNTIL % "document.querySelector('dialog.form-modal[open] .fm-body :is(form, ul.pick)')"), item
            assert run("document.documentElement.scrollWidth <= document.documentElement.clientWidth"), item
            assert run(SMALL.replace('"main ', '"dialog[open] ').replace(", main ", ", dialog[open] ")) == [], item
            run("document.querySelector('dialog[open] .fm-close').click()")


@pytest.mark.integration   # a browser
def test_tab_goes_down_the_page_as_it_is_read(pages, site):  # noqa: F811
    for name, (who, at) in pages.items():
        with chrome_tab(f"{site}{at}", cookie=("nova_as", who), window=(1280, 800)) as (chrome, tab, run):
            run("(() => { const m = document.querySelector('main'); m.tabIndex = -1; m.focus({ preventScroll: true }); })()")
            stops = []
            while len(stops) < 120:
                for kind in ("keyDown", "keyUp"):
                    chrome.call("Input.dispatchKeyEvent", {"type": kind, **KEYS["Tab"]}, tab)
                got = run("""(() => { const n = document.activeElement; if (!n.closest("main")) return null; const b = n.getBoundingClientRect(), p = n.closest(".wf-strip, .pagehead, .rec-line, .rec-file, .crumbs, #tabs, .rec-tab, .page-comments, .held");
                  const o = p ? p.getBoundingClientRect() : b; return [Math.round(o.top + scrollY), n.textContent.trim().slice(0, 30) || n.className, n.tagName === "IFRAME" || getComputedStyle(n).outlineStyle !== "none" || getComputedStyle(n).boxShadow !== "none"]; })()""")
                if got is None:
                    break
                stops.append(got)
            tops = [t for t, _, _ in stops]
            assert len(stops) > 8 and tops == sorted(tops), (name, stops)
            assert all(ring for _, _, ring in stops), (name, [s for s in stops if not s[2]])   # where the keyboard is can be seen


@pytest.mark.integration   # a browser
def test_every_word_can_be_read_in_the_light_and_in_the_dark(pages, site):  # noqa: F811
    for name, (who, at) in pages.items():
        with chrome_tab(f"{site}{at}", cookie=("nova_as", who), window=(1280, 800)) as (_, _, run):
            run(OPEN_ALL)
            for theme in ("light", "dark"):
                run(f"document.documentElement.dataset.theme = {json.dumps(theme)}")
                ground = run("getComputedStyle(document.body).backgroundColor")
                assert (sum(map(int, ground.split("(")[1].split(")")[0].split(",")[:3])) < 200) is (theme == "dark"), ground
                assert run(FAINT) == {}, (name, theme)
