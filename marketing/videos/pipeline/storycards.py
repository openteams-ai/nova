"""Story cards: the full-frame graphics between the hub scenes (STORY.md, "Story cards").

    html(spec, theme) -> str             one card, as a whole page (1920x1080; nothing is loaded from outside it); the
                                         theme is "dark" (the series') or "light" (pipeline/themes.py)
    plan(spec, n_sentences) -> {k: n}    as sentence k (1-based) starts, call window.reveal(n) on that page

A spec is the `card = {...}` of a scene in a directions file. Its `kind` picks the card:

    problem   title, sub, lines, foot, clock ("30 days": a quiet deadline at the right), clock_at, opening
    map       title, sub, stages [{name, who, does}], between
    terms     title, sub, rows [{word, paper, who, more}], between: a business's word and another's word for it
    workflow  title, sub, lanes [{name, sub, joins, states [{name, who, does, signed}]}], between: whole workflows
    chapter   title, line, from, to
    recap     title, sub, columns [{who, head, sub, tag, items}], line, between
    close     title (the platform's name, brand.NAME), beats (the series' three), cta
    title     title, lines (a line is its words, or [words, "small"], or [words, "cta"])

`who` is agent, person or hub: the callouts' colours (a rule's amber is there too); any other word is drawn plain,
in slate with a dot (a column for something that is none of them). A map's legend names the kinds its stages use (and
the hub, for its line between) and no others: a map with no agent's stage has no "An agent". Every field but `kind`
may be left out. A problem card is made for five lines at most and a map for seven stages; given more, they are set
smaller, and the preview (storycards_preview.py) says when a card no longer fits. In a recap, an item that starts
with a number shows it large ("3 decisions"); a number further in ("Routed 7 steps") is set larger where it stands.

`sub` is a small line under a title (where a quote comes from, whose words the lines are), or under a column's head.
A column's `tag` is a label on its rule ("Proposed"). A recap's `between` is its last line set between its two
columns and joined to both, where `line` sets it under them (with more or fewer than two columns, it goes under them
too).

A `workflow` card shows every state of every lane from the start, quiet, and a state takes its actor's colour as its
part is revealed (the parts are the states, lane after lane). Lanes stand side by side while they have eight states or
fewer between them, then start a new row; `joins` is the words on the line that leads into a lane on a new row. A
state that is `signed` has the rule's shield on its mark. A `terms` card's parts are its rows, each followed by its
`more` (short words that build at the row's right).

A problem card's `opening` is the close's supernova (pipeline/closing.py) over the card until the sentence `until`:
{title, beats (up to three), reveal (the sentence each beat comes in at; the title comes with the first), until}.

How a card builds. Everything that builds has a step number, and the page gives:

    window.STEPS       the last step's number (0: nothing builds)
    window.reveal(n)   shows every step up to n. The same n, or a lower one, changes nothing. It returns the
                       milliseconds the build takes to settle (0 when nothing changed).
    window.audit()     what a still of it measures: the smallest type, what is outside the frame's margin

Step 0 is on the page when it opens: the title (and a map's legend, where a chapter comes from, a clock that is not
timed). The parts that build are the lines of a problem card, the stages of a map, the columns of a recap, the beats
of the close, the hand-over of a chapter (its arrow and where it leads), and a title card's lines when it has a
`reveal`. What ends the card comes last, as a step of its own: the foot, the line between, the recap's line (or its
line between), the chapter's line, the call to action. A title's sub-line is there from the start with it; a
column's sub-head and tag come in with the column.

`reveal` says when, against the scene's sentences as the build counts them (an ellipsis ends one too):

    reveal = [5, 6, 7, 7]    part i shows as sentence reveal[i] starts; parts that share a sentence share a step
    foot_at = 9              the sentence what ends the card shows at (also between_at, line_at, cta_at, last_at);
                             left out, it is the sentence after the last part's
    clock_at = 4             the sentence a problem card's clock shows at, with a list or "sentences" (left out, or
                             with no reveal: it is there from the start)
    reveal = "sentences"     a step a sentence, from sentence 1: part k as sentence k starts, then what ends the card
                             (or that at foot_at). In a scene with fewer sentences than steps, they share them evenly.
    (no reveal)              the steps are spread evenly over the scene's sentences (over the ones before foot_at,
                             when it is given). The close is the exception: its beats come on the scene's last three
                             sentences, as they are spoken. A title card with no reveal shows whole.

A card whose scene says a sentence or two before it names the first part wants a list: the preview lists each card
of a directions file against its scene's sentences. Whatever is asked, the last step is reached by the last sentence.

When one call brings in several steps they come 0.3 s apart. On a problem card the lines the last call brought in
are bright and the ones before them are dimmed, so the eye follows the voice; the foot, in a call of its own, leaves
them all dimmed. reveal(1e9) shows the finished card at once, as the steps one by one leave it.

The page is still while nothing is revealed, every state of it reads as a still, and its motion is a fade with a
16 px rise. Its content stays above the burned-in captions (their box starts at y = 836; the cards end by 800).

    python3 marketing/videos/pipeline/storycards.py     the colours' contrast on the ground, and plan()'s examples
"""
from __future__ import annotations

import json
import re
from html import escape

try:
    from .brand import NAME
    from . import closing
    from . import themes as T
except ImportError:  # run as a script (its checks, below): brand.py and themes.py are beside it
    from brand import NAME
    import closing
    import themes as T

KINDS = ("problem", "map", "terms", "workflow", "chapter", "recap", "close", "title")
W, H = 1920, 1080
MARGIN = 0.05           # of the frame, each side: nothing is drawn outside it
SMALLEST = 30           # px: no type under this
CAPTIONS = 800          # px from the top: the cards end here; the burned-in captions' box starts at 836
GROUND = T.CARDS["dark"]["ground"]   # the series' (dark) ground; a theme's own is T.CARDS[theme]["ground"]
BEATS = [("agent", "Agents prepare."), ("person", "People decide."), ("hub", f"{NAME} does the rest.")]
HEADS = {"person": "People", "agent": "The agent", "hub": NAME, "rule": "The rules"}
LEGEND = [("agent", "An agent"), ("person", "A person"), ("hub", NAME)]

# Who acts, in the callouts' colours (agent #7c3aed, person #0f766e, the hub #2563eb, a rule #b45309), for each theme in
# pipeline/themes.py (CARDS[theme]["actors"]). `fill` is a mark (a node, a rule across a column, a wash); `tint` is
# that colour for type and thin strokes. Dark: the fills pass on the ground (15.9 apart at the least in OKLab x100;
# 6.6 for red-green colour blindness, which is allowed only because a fill never stands alone: each has its glyph and
# its name), the tints are 15.5 apart at the least and 6.3:1 or more against the ground; the person's is one step
# lighter than the callout's (teal 700 is dull there) and so is the hub's (blue 600 is too near the agent's violet).
# Anything else ("other") is slate, no hue at all. Light: the fills are the callouts' own colours and the tints one step
# darker, so type has its 4.5:1 on the ground and on a wash. Every pair is checked: `python3 storycards.py`.
ACTORS = T.CARDS["dark"]["actors"]

# One glyph for each, drawn here (24x24, white on the actor's colour): a spark, a person, a hub and what it joins,
# a shield, a dot.
GLYPHS = {
    "agent": '<path d="M12 2.4c.9 5.4 4.2 8.7 9.6 9.6-5.4.9-8.7 4.2-9.6 9.6-.9-5.4-4.2-8.7-9.6-9.6 5.4-.9 8.7-4.2 '
             '9.6-9.6z"/>',
    "person": '<circle cx="12" cy="7.7" r="4"/><path d="M4.2 20.3c.6-4.3 3.8-6.8 7.8-6.8s7.2 2.5 7.8 6.8c.1.7-.4 '
              '1.2-1.1 1.2H5.3c-.7 0-1.2-.5-1.1-1.2z"/>',
    "hub": '<path d="M12 13.6V6M12 13.6l-6.6 3.8M12 13.6l6.6 3.8" fill="none" stroke="currentColor" '
           'stroke-width="1.9" stroke-linecap="round"/><circle cx="12" cy="13.6" r="3.3"/>'
           '<circle cx="12" cy="5.4" r="2.3"/><circle cx="4.9" cy="17.7" r="2.3"/>'
           '<circle cx="19.1" cy="17.7" r="2.3"/>',
    "rule": '<path d="M12 2.6l7.6 2.9v5.7c0 4.6-3 8.4-7.6 10.2-4.6-1.8-7.6-5.6-7.6-10.2V5.5z"/>',
    "other": '<circle cx="12" cy="12" r="4.2"/>',
}
ARROW = '<svg viewBox="0 0 14 24" aria-hidden="true"><path d="M2 2l10 10L2 22"/></svg>'


def _rgb(colour: str) -> tuple[int, int, int]:
    c = colour.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def actor_css(theme: str) -> str:
    """--c the actor's mark, --t its type, --w its mark as "r,g,b" for a wash"""
    return "\n".join(f".{who}{{--c:{a['fill']};--t:{a['tint']};--w:{','.join(map(str, _rgb(a['fill'])))}}}"
                     for who, a in T.CARDS[theme]["actors"].items())


def theme_css(theme: str) -> str:
    """The page's colours as variables on the root: the ground, the inks, the lines, and how strong a wash is."""
    p = T.CARDS[T.check(theme)]
    names = ("ground", "ink", "soft", "muted", "quiet", "line", "divide", "chip", "chip_bg", "cta", "dim", "tick")
    out = "".join(f"--{n.replace('_', '-')}:{p[n]};" for n in names)
    out += "".join(f"--wash-{k}:{w:g};" for k, w in enumerate(p["wash"], 1))
    return f":root{{{out}}}"


CSS = """
*{box-sizing:border-box}
html,body{margin:0;width:100%;height:100%;background:var(--ground);color:var(--ink);overflow:hidden;
  font-family:"Ubuntu Sans","Ubuntu","DejaVu Sans",sans-serif;font-kerning:normal;text-rendering:geometricPrecision}
body{--s:1}
h1,h2,p,ol,ul,li{margin:0;padding:0;list-style:none;font-weight:400}

/* the frame: the content starts at the left margin of the series' cards; the script below centres it, and keeps
   it above the captions */
.content{position:absolute;left:180px;right:180px;top:64px}
.bar{width:96px;height:8px;border-radius:4px;background:linear-gradient(90deg,#7c3aed,#0f766e);
  margin-bottom:calc(var(--s)*40px)}
.brand{position:absolute;left:180px;bottom:90px;font-size:30px;color:var(--quiet);letter-spacing:.04em}
h1{font-weight:700;letter-spacing:-.02em;line-height:1.08;text-wrap:balance}
.disc{display:inline-grid;place-items:center;flex:none;width:var(--z,56px);height:var(--z,56px);border-radius:50%;
  background:var(--c);color:#fff}
.disc svg{width:56%;height:56%;fill:currentColor;display:block}
/* a small line under a title: where a quote comes from, whose words the lines are */
.subline{font-size:max(30px,calc(var(--s)*36px));line-height:1.3;color:var(--quiet);margin-top:calc(var(--s)*16px);
  max-width:1400px;text-wrap:balance}

/* what builds: off until its step is revealed. --d is its place in its own step, --b its step's place in the call */
[data-step]{opacity:0;transform:translateY(16px);
  transition:opacity .6s ease calc(var(--d,0s) + var(--b,0s)),transform .6s ease calc(var(--d,0s) + var(--b,0s))}
[data-step].on{opacity:1;transform:none}
[data-step="0"]{opacity:1;transform:none;transition:none;animation:in .7s ease var(--d,0s) both}
@keyframes in{from{opacity:0;transform:translateY(16px)}to{opacity:1;transform:none}}
/* a line that draws on (a map's path, a chapter's arrow): left to right, then its head */
.draws{position:relative;opacity:1;transform:none;transition:none}
.draws i{position:absolute;height:4px;border-radius:2px;background:currentColor;transform:scaleX(0);
  transform-origin:left center;transition:transform .5s ease var(--b,0s)}
.draws svg{position:absolute;width:14px;height:24px;fill:none;stroke:currentColor;stroke-width:4;
  stroke-linecap:round;stroke-linejoin:round;opacity:0;transition:opacity .3s ease calc(.38s + var(--b,0s))}
.draws.on i{transform:scaleX(1)}
.draws.on svg{opacity:1}

/* problem */
.k-problem h1{font-size:max(44px,calc(var(--s)*92px));margin-bottom:calc(var(--s)*46px)}
.k-problem h1.t2{font-size:max(44px,calc(var(--s)*76px))}
.k-problem h1.t3{font-size:max(44px,calc(var(--s)*62px));line-height:1.12}
.k-problem h1.with-sub{margin-bottom:0}
.k-problem .subline{margin-top:calc(var(--s)*18px);margin-bottom:calc(var(--s)*44px)}
.k-problem .body{position:relative;--clock:max(280px,calc(var(--s)*330px))}
.lines{display:flex;flex-direction:column;gap:calc(var(--s)*20px)}
.has-clock .lines{padding-right:calc(var(--clock) + 60px);min-height:var(--clock);justify-content:center}
.lines li{display:flex;align-items:baseline;gap:26px;font-size:max(32px,calc(var(--s)*46px));line-height:1.24}
.lines li i{flex:none;width:12px;height:12px;border-radius:50%;background:var(--quiet);position:relative;top:-.2em;
  transition:opacity .6s ease,background-color .6s ease}
.lines li span{text-wrap:balance;transition:opacity .6s ease}
.lines li.now i{background:var(--ink)}
.lines li.on:not(.now) i,.lines li.on:not(.now) span{opacity:var(--dim)}
.foot{margin-top:calc(var(--s)*44px);padding-top:calc(var(--s)*36px);border-top:2px solid var(--divide);
  font-size:max(34px,calc(var(--s)*50px));line-height:1.2;font-weight:700;letter-spacing:-.01em;text-wrap:balance}
.clockbox{position:absolute;right:0;top:50%;width:var(--clock);height:var(--clock);
  margin-top:calc(var(--clock)/-2)}
.clock,.clock svg{width:100%;height:100%;display:block;overflow:visible}
.clock .tk{stroke:var(--tick)}.clock .tk.lit{stroke:var(--ink)}
.clock .big{fill:var(--muted)}.clock .unit{fill:var(--quiet)}

/* map */
.k-map h1,.k-recap h1{font-size:max(40px,calc(var(--s)*68px))}
.k-map h1.t3,.k-recap h1.t3{font-size:max(40px,calc(var(--s)*56px));line-height:1.12}
.legend{display:flex;gap:44px;margin-top:calc(var(--s)*26px);font-size:30px;line-height:1.2;color:var(--muted)}
.legend span.key{display:inline-flex;align-items:center;gap:14px;white-space:nowrap}
.legend .disc{--z:38px}
.path{display:grid;grid-template-columns:repeat(var(--n),minmax(0,1fr));margin:calc(var(--s)*58px) -60px 0;
  --z:calc(var(--s)*var(--node)*1px)}
.path .node{grid-row:1;justify-self:center;height:var(--z)}
.path .node .disc{box-shadow:0 0 0 6px rgba(var(--w),.22)}
.path .nm{grid-row:2;text-align:center;padding:calc(var(--s)*22px) 8px 0;font-weight:700;letter-spacing:-.005em;
  font-size:max(30px,calc(var(--s)*var(--name)*1px));line-height:1.14;text-wrap:balance}
.path .does{grid-row:3;text-align:center;padding:calc(var(--s)*8px) 10px 0;color:var(--muted);
  font-size:max(30px,calc(var(--s)*var(--does)*1px));line-height:1.22;text-wrap:balance}
.path .link{grid-row:1;height:var(--z);color:var(--line);transition:color .7s ease calc(var(--m,0s) + .1s)}
.path .link i{top:calc(50% - 2px);left:calc(25% + var(--z)/2 + 18px);right:calc(25% + var(--z)/2 + 22px)}
.path .link svg{top:calc(50% - 12px);right:calc(25% + var(--z)/2 + 16px)}
.path.at .link{color:var(--c)}
.between{display:flex;align-items:center;gap:24px;margin-top:calc(var(--s)*54px);padding:calc(var(--s)*22px) 34px;
  border-radius:14px;border-left:6px solid var(--c);background:rgba(var(--w),var(--wash-1));color:var(--t);
  font-size:max(32px,calc(var(--s)*40px));line-height:1.22;font-weight:500}
.between .disc{--z:calc(var(--s)*60px)}
.between span.t{text-wrap:balance}

/* terms: a business's word, the line to the other's word for it, and what more it is */
.k-terms h1{font-size:max(40px,calc(var(--s)*68px))}
.terms{display:grid;grid-template-columns:auto 150px auto 1fr;align-items:center;row-gap:calc(var(--s)*26px);
  margin-top:calc(var(--s)*50px)}
.terms .word{display:flex;align-items:center;gap:26px;font-size:max(34px,calc(var(--s)*50px));line-height:1.15;font-weight:700;
  letter-spacing:-.01em;grid-column:1}
.terms .word .disc{--z:calc(var(--s)*64px)}
.terms .to{grid-column:2;height:28px;color:var(--line)}
.terms .to i{left:30px;right:36px;top:12px}.terms .to svg{right:30px;top:2px}
.terms .paper{grid-column:3;font-size:max(32px,calc(var(--s)*44px));line-height:1.15;color:var(--quiet)}
.terms .more{grid-column:4;display:flex;flex-wrap:wrap;gap:14px;padding-left:44px}
.terms .more span{padding:8px 22px 10px;border-radius:999px;border:2px solid var(--t);color:var(--t);font-size:30px;
  line-height:1.2;font-weight:600;background:rgba(var(--w),var(--wash-1))}

/* workflow: every state there from the start, quiet; each takes its actor's colour as it is said */
.k-workflow h1{font-size:max(40px,calc(var(--s)*60px))}
.top{display:flex;align-items:flex-end;justify-content:space-between;gap:40px;margin:0 -60px}
.k-workflow .bar{margin-bottom:calc(var(--s)*22px);margin-left:-60px}
.k-workflow .legend{margin:0 0 6px;gap:34px}
.lanes{margin:calc(var(--s)*26px) -84px 0}
.row{display:flex;align-items:stretch;gap:56px}
.lane{position:relative;flex:var(--n) 1 0;border:2px solid var(--divide);border-radius:18px;
  padding:calc(var(--s)*16px) 10px calc(var(--s)*18px);transition:border-color .7s ease var(--m,0s)}
.lane.at{border-color:var(--line)}
.lane header{display:flex;align-items:baseline;gap:18px;padding:0 14px;margin-bottom:calc(var(--s)*16px);white-space:nowrap}
.lane header b{font-size:max(32px,calc(var(--s)*36px));letter-spacing:-.01em}
.lane header span{font-size:30px;color:var(--quiet)}
.states{display:grid;grid-template-columns:repeat(var(--n),minmax(0,1fr));--z:calc(var(--s)*74px)}
.st{position:relative;text-align:center;padding:0 3px}
.st .mk{position:relative;display:inline-block;height:var(--z)}
.st .mk>.disc{transition:background-color .7s ease var(--m,0s),color .7s ease var(--m,0s),box-shadow .7s ease var(--m,0s);
  background:var(--chip-bg);color:var(--quiet);box-shadow:inset 0 0 0 2px var(--divide)}
.st.at .mk>.disc{background:var(--c);color:#fff;box-shadow:0 0 0 6px rgba(var(--w),.2)}
.st .seal{position:absolute;right:-16px;bottom:-8px;opacity:0;transition:opacity .6s ease calc(var(--m,0s) + .25s)}
.st.at .seal{opacity:1}
.st .seal .disc{--z:calc(var(--s)*40px);box-shadow:0 0 0 3px var(--ground)}
.st .nm2{font-size:30px;line-height:1.1;font-weight:700;letter-spacing:-.02em;margin-top:calc(var(--s)*12px);min-height:2.2em;
  color:var(--quiet);transition:color .7s ease var(--m,0s)}
.st .dz{font-size:30px;line-height:1.12;letter-spacing:-.02em;margin-top:calc(var(--s)*6px);color:var(--quiet)}
.st.at .nm2{color:var(--ink)}.st.at .dz{color:var(--muted)}
.st .ln{position:absolute;top:calc(var(--z)/2 - 2px);right:calc(50% + var(--z)/2 + 14px);left:calc(-50% + var(--z)/2 + 14px);
  height:4px;border-radius:2px;background:var(--divide);transition:background-color .7s ease var(--m,0s)}
.st.at .ln{background:var(--line)}
.hop{position:absolute;right:-56px;width:56px;top:50%;height:4px;background:var(--line)}
.hop::after,.drop .d2::after{content:"";position:absolute;width:12px;height:12px;border:solid var(--line);border-width:4px 4px 0 0}
.hop::after{right:1px;top:-6px;transform:rotate(45deg)}
.drop{position:relative;height:56px}
.drop i{position:absolute;background:var(--line)}
.drop .d1{right:7%;width:4px;top:0;height:28px}.drop .d0{left:6%;right:7%;height:4px;top:26px}
.drop .d2{left:6%;width:4px;top:26px;height:30px}.drop .d2::after{bottom:1px;left:-6px;transform:rotate(135deg)}
.drop p{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);padding:0 22px;background:var(--ground);
  font-size:30px;line-height:1.1;color:var(--muted);white-space:nowrap}
.k-workflow .between{margin:calc(var(--s)*20px) -84px 0;padding-top:calc(var(--s)*12px);padding-bottom:calc(var(--s)*12px)}

/* a problem card's opening: the supernova over it, gone at its step */
.opening{position:fixed;inset:0;width:100%;height:100%;border:0;z-index:5;transition:opacity .9s ease,visibility 0s .9s}
.opening.gone{opacity:0;visibility:hidden}

/* recap: a rule and a head for each actor; the hub's column is the one that is filled */
.cols{display:grid;gap:36px;margin-top:calc(var(--s)*46px);align-items:stretch}
.col{position:relative;border-top:6px solid var(--c);padding:calc(var(--s)*26px) 20px calc(var(--s)*30px) 0}
.col.main{border-radius:4px 4px 14px 14px;background:rgba(var(--w),var(--wash-2));padding-left:34px;padding-right:34px}
.col header{display:flex;align-items:center;gap:18px;margin-bottom:calc(var(--s)*20px)}
.col header .disc{--z:calc(var(--s)*56px)}
.col h2{font-size:max(32px,calc(var(--s)*42px));font-weight:700;color:var(--t);letter-spacing:-.01em;line-height:1.1;
  text-wrap:balance}
.col p.sub{font-size:max(30px,calc(var(--s)*34px));line-height:1.2;color:var(--t);text-wrap:balance;
  margin:calc(var(--s)*-4px) 0 calc(var(--s)*18px)}
.col.other p.sub{color:var(--quiet)}  /* slate's tint is the items' colour: the quiet one keeps it a sub-head */
/* a column's tag sits on its rule, over the line; every column of the card moves down to leave it room */
.col .tag{position:absolute;left:0;top:-3px;transform:translateY(-50%);padding:5px 18px 7px;border-radius:999px;
  border:2px solid var(--t);background:var(--ground);color:var(--t);font-size:30px;line-height:1.2;font-weight:700;
  letter-spacing:.08em;text-transform:uppercase;white-space:nowrap}
.col.main .tag{left:34px}
.cols.tagged{margin-top:calc(var(--s)*46px + 26px)}
.cols.tagged .col{padding-top:calc(var(--s)*26px + 30px)}
/* the line between two columns: a box joined to both, the line drawing on across it and the box coming in over it */
.bridge{align-self:center;padding:0 40px;color:var(--line)}
.bridge i{left:-36px;right:-36px;top:calc(50% - 2px)}
.bridge p{position:relative;padding:calc(var(--s)*22px) 24px;border:2px solid var(--line);border-radius:14px;
  background:var(--ground);color:var(--ink);text-align:center;font-size:max(30px,calc(var(--s)*38px));line-height:1.22;
  font-weight:600;letter-spacing:-.01em;text-wrap:balance;opacity:0;transform:translateY(12px);
  transition:opacity .6s ease calc(.35s + var(--b,0s)),transform .6s ease calc(.35s + var(--b,0s))}
.bridge.on p{opacity:1;transform:none}
.col li{opacity:0;transform:translateY(12px);
  transition:opacity .5s ease calc(var(--i)*.11s + .22s + var(--b,0s)),
             transform .5s ease calc(var(--i)*.11s + .22s + var(--b,0s))}
.col.on li{opacity:1;transform:none}
.col li.stat{display:flex;align-items:baseline;gap:18px;line-height:1;margin-top:calc(var(--s)*var(--gap)*1px)}
.col li.stat b{font-size:max(34px,calc(var(--s)*var(--num)*1px));font-weight:700;letter-spacing:-.03em;
  color:var(--t)}
.col li.stat span{font-size:max(30px,calc(var(--s)*var(--lab)*1px));color:var(--soft);line-height:1.15}
.col li.say{font-size:max(30px,calc(var(--s)*var(--say)*1px));line-height:1.2;color:var(--soft);
  margin-top:calc(var(--s)*var(--gap)*1px);text-wrap:balance}
.col li.say b{font-weight:700;color:var(--t);font-size:1.28em;line-height:0;letter-spacing:-.02em}
.col.main li.say{color:var(--ink)}
.col li.none{font-size:32px;font-style:italic;color:var(--quiet);margin-top:calc(var(--s)*14px)}
.k-recap .line{margin-top:calc(var(--s)*44px);font-size:max(40px,calc(var(--s)*66px));font-weight:700;
  letter-spacing:-.02em;line-height:1.1;text-wrap:balance}

/* chapter */
.k-chapter h1{font-size:max(44px,calc(var(--s)*100px));margin-bottom:calc(var(--s)*30px);max-width:1500px}
.k-chapter h1.t2{font-size:max(44px,calc(var(--s)*80px))}
.k-chapter h1.t3{font-size:max(44px,calc(var(--s)*64px));line-height:1.12}
.k-chapter .sub{font-size:max(34px,calc(var(--s)*46px));line-height:1.3;color:var(--muted);max-width:1400px;
  text-wrap:balance}
.hand{display:flex;align-items:center;flex-wrap:wrap;gap:14px 0;margin-bottom:calc(var(--s)*44px)}
.chip{display:inline-block;padding:13px 30px 15px;border-radius:999px;border:2px solid var(--chip);
  background:var(--chip-bg);font-size:36px;line-height:1.15;font-weight:600;color:var(--muted)}
.chip.to{border-color:var(--t);background:rgba(var(--w),var(--wash-3));color:var(--ink)}
.arrow{width:150px;height:28px;flex:none;color:var(--c)}
.arrow i{left:18px;right:22px;top:12px}
.arrow svg{right:16px;top:2px}

/* close */
.k-close h1{font-size:max(80px,calc(var(--s)*168px));letter-spacing:-.035em;line-height:1;
  margin-bottom:calc(var(--s)*36px)}
.beats{font-size:max(40px,calc(var(--s)*58px));line-height:1.25;font-weight:600;letter-spacing:-.01em}
.beats span{display:inline-block;color:var(--t);margin-right:.32em}
.cta{font-size:38px;line-height:1.35;min-height:1.35em;margin-top:calc(var(--s)*30px);font-weight:500}

/* title: the series' plain card */
.k-title h1{font-size:max(44px,calc(var(--s)*104px));line-height:1.05;margin-bottom:calc(var(--s)*34px)}
.k-title h1.long{font-size:max(44px,calc(var(--s)*72px));line-height:1.12;max-width:1500px}
.k-title p{font-size:max(34px,calc(var(--s)*46px));line-height:1.35;margin-bottom:calc(var(--s)*18px);color:var(--muted);
  max-width:1400px}
.k-title p.small{font-size:max(30px,calc(var(--s)*32px));color:var(--quiet)}
.k-title p.cta{font-size:38px;min-height:1.35em;margin:calc(var(--s)*22px) 0 0;color:var(--cta)}
.k-title .bar{margin-bottom:calc(var(--s)*44px)}
"""

# The page's own script: where the content sits, reveal() and audit(). The layout is done once, before the first
# paint, with everything in place (what has not been revealed is only transparent), so nothing moves when a step
# comes in. After that nothing runs until reveal() is called.
JS = """
(function () {
  var d = document, body = d.body, content = d.querySelector('.content');
  var TOP = 64, SAFE = {captions}, MID = 540, GAP = 0.3;

  // The content at full size, or as much smaller as it takes to end above the captions (type keeps its floor).
  function tall() { return content.getBoundingClientRect().height; }
  function scale(s) { body.style.setProperty('--s', s); }
  if (tall() > SAFE - TOP) {
    var lo = 0.5, hi = 1;
    for (var i = 0; i < 9; i++) {
      var mid = (lo + hi) / 2;
      scale(mid);
      if (tall() > SAFE - TOP) hi = mid; else lo = mid;
    }
    scale(lo);
  }
  // A stage's name that is wider than its column: smaller, then narrower letters.
  d.querySelectorAll('.path .nm').forEach(function (e) {
    var size = parseFloat(getComputedStyle(e).fontSize), width = 100;
    while (e.scrollWidth > e.clientWidth + 1 && size > {smallest}) { size -= 1; e.style.fontSize = size + 'px'; }
    while (e.scrollWidth > e.clientWidth + 1 && width > 75) { width -= 5; e.style.fontStretch = width + '%'; }
  });
  // Centred on the frame, or higher: it ends above the captions.
  var h = tall();
  content.style.top = Math.round(Math.max(TOP, Math.min(MID - h / 2, SAFE - h))) + 'px';

  var els = [].slice.call(d.querySelectorAll('[data-step]'));
  var marks = [].slice.call(d.querySelectorAll('[data-at]'));
  var last = 0, cur = 0;
  els.forEach(function (e) { e._k = parseInt(e.getAttribute('data-step'), 10) || 0; if (e._k > last) last = e._k; });
  function secs(e, name, or) { var v = parseFloat(e.style.getPropertyValue(name)); return isNaN(v) ? or : v; }

  window.STEPS = last;
  window.reveal = function (n) {
    n = Number(n);
    var to = Math.min(Math.floor(n), last);
    if (!(to > cur)) return 0;                      // the same step, a lower one, or not a number: nothing changes
    var whole = n > last, from = cur, wait = 0;     // past the last step: the finished card, at once
    cur = to;
    function behind(k) { return whole ? 0 : (k - from - 1) * GAP; }   // seconds after the call's first step
    els.forEach(function (e) {
      var k = e._k;
      if (k > from && k <= to) {
        e.style.setProperty('--b', behind(k) + 's');
        e.classList.add('on');
        wait = Math.max(wait, behind(k) + secs(e, '--d', 0) + secs(e, '--settle', 0.6));
      }
      // what this call brought in is "now"; on the finished card, only its last step
      e.classList.toggle('now', whole ? k === last : k > from && k <= to);
    });
    marks.forEach(function (e) {  // a state that follows a step: the path takes the hub's colour with the line between
      var k = parseInt(e.getAttribute('data-at'), 10);
      if (k > from && k <= to) {
        e.style.setProperty('--m', behind(k) + 's');  // its own delay: what is inside keeps the --b it came in with
        e.classList.add('at');
        wait = Math.max(wait, behind(k) + 0.8);
      }
    });
    var op = d.querySelector('.opening');  // the supernova over a problem card: its own steps, then it goes
    if (op) {
      var until = parseInt(op.getAttribute('data-until'), 10), own = JSON.parse(op.getAttribute('data-own'));
      for (var q = from + 1; q <= to; q++) if (own[q] && op.contentWindow.reveal) wait = Math.max(wait, op.contentWindow.reveal(own[q]) / 1000);
      if (whole) op.style.transition = 'none';
      if (to >= until) { op.classList.add('gone'); wait = Math.max(wait, 0.9); }
    }
    body.setAttribute('data-shown', cur);
    return Math.round((wait + 0.15) * 1000);
  };

  // A still, measured: the smallest type showing, anything outside the frame's margin, and how low the content
  // goes. For the preview; the recording does not call it.
  window.audit = function () {
    var W = innerWidth, H = innerHeight, mx = W * {margin}, my = H * {margin}, out = [], small = 1e9, low = 0;
    function box(r, what) {
      if (r.width < 1 || r.height < 1) return;
      if (r.left < mx - 0.5 || r.right > W - mx + 0.5 || r.top < my - 0.5 || r.bottom > H - my + 0.5) out.push(what);
    }
    function shown(e) {  // not waiting for its step (what waits is transparent, and 16 px low)
      for (; e && e !== body; e = e.parentElement) if (getComputedStyle(e).opacity === '0') return false;
      return true;
    }
    var walk = d.createTreeWalker(body, NodeFilter.SHOW_TEXT);
    for (var t = walk.nextNode(); t; t = walk.nextNode()) {
      var p = t.parentElement, said = t.nodeValue.trim().slice(0, 40);
      if (!said || !p || p.closest('script,style,#phv-root') || !shown(p)) continue;
      var size = parseFloat(getComputedStyle(p).fontSize), svg = p.ownerSVGElement;
      if (svg && svg.viewBox.baseVal.width) size *= svg.getBoundingClientRect().width / svg.viewBox.baseVal.width;
      if (size < small) small = size;
      var range = d.createRange(); range.selectNodeContents(t);
      var r = range.getBoundingClientRect();
      box(r, said);
      var block = !svg && getComputedStyle(p).display !== 'inline';
      if (block && p.scrollWidth > p.clientWidth + 1) out.push('too wide: ' + said);
    }
    d.querySelectorAll('.disc,.clock,.bar,.col,.between,.chip,.lane').forEach(function (e) {
      if (shown(e)) box(e.getBoundingClientRect(), e.className);
    });
    [].slice.call(content.children).forEach(function (e) {
      if (shown(e)) low = Math.max(low, e.getBoundingClientRect().bottom);
    });
    return {smallest: small === 1e9 ? null : Math.round(small * 10) / 10, outside: out, lowest: Math.round(low),
            scale: +getComputedStyle(body).getPropertyValue('--s'), steps: last, step: cur};
  };
})();
""".replace("{captions}", str(CAPTIONS)).replace("{smallest}", str(SMALLEST)).replace("{margin}", str(MARGIN))


# ------------------------------------------------------------------------------------------------------- words
def words(text) -> str:
    """Escaped, with the standards' names held on one line ("ISO 13485", "21 CFR 820"), as the series' cards do."""
    return escape(_held(text))


def _held(text) -> str:
    return re.sub(r"\b(ISO|CFR|21) (?=\d|CFR)", "\\1\u00a0", "" if text is None else str(text))


def _who(who) -> str:
    who = str(who or "").strip().lower()
    who = {"people": "person", "persons": "person", "agents": "agent", "automation": "hub", "the hub": "hub",
           "rules": "rule"}.get(who, who)
    return who if who in GLYPHS else "other"


def _disc(who: str) -> str:
    return f'<span class="disc"><svg viewBox="0 0 24 24" aria-hidden="true">{GLYPHS[who]}</svg></span>'


def _size(text, sizes=((26, ""), (42, "t2")), last="t3") -> str:
    """A title's class by its length: a long one is set smaller, so two lines of it still fit."""
    n = len(str(text or ""))
    return next((cls for most, cls in sizes if n <= most), last)


def _list(value) -> list:
    return list(value) if isinstance(value, (list, tuple)) else ([] if value in (None, "") else [value])


def _kind(spec: dict) -> str:
    kind = spec.get("kind") or "title"
    if kind not in KINDS:
        raise ValueError(f"a story card's kind is one of {', '.join(KINDS)}; this one is {kind!r}")
    return kind


def _beats(spec: dict) -> list[tuple[str, str]]:
    """The close's beats: the series' three, or the spec's own (words, or {who, text})."""
    out = []
    for k, beat in enumerate(_list(spec.get("beats"))):
        if isinstance(beat, dict):
            out.append((_who(beat.get("who")), str(beat.get("text", ""))))
        else:
            out.append((BEATS[k][0] if k < len(BEATS) else "other", str(beat)))
    return out or BEATS


# ------------------------------------------------------------------------------------------------------- steps
# The build takes a spec's field names from this file's text (cards.story_fields: whatever is read with spec.get or
# spec[...] by a quoted name, and the quoted names that end in _at), and stops on a field that is not among them. So
# each field is read in one of those two forms, by its own name: not through a variable, nor from a list of names.
# And nothing else in this file is written that way: a comment that quoted an example would add a field.
def _parts(spec: dict) -> tuple[int, bool]:
    """(how many parts of this card build, whether something ends it as a step of its own)."""
    kind = _kind(spec)
    if kind == "problem":
        return len(_list(spec.get("lines"))), bool(spec.get("foot"))
    if kind == "map":
        return len(_list(spec.get("stages"))), bool(spec.get("between"))
    if kind == "terms":
        return sum(1 + len(_list(r.get("more"))) for r in _list(spec.get("rows"))), bool(spec.get("between"))
    if kind == "workflow":
        return sum(len(_list(x.get("states"))) for x in _list(spec.get("lanes"))), bool(spec.get("between"))
    if kind == "recap":
        return len(_list(spec.get("columns"))), bool(spec.get("line") or spec.get("between"))
    if kind == "chapter":
        return (1 if spec.get("from") and spec.get("to") else 0), bool(spec.get("line"))
    if kind == "close":
        return len(_beats(spec)), bool(str(spec.get("cta") or "").strip())
    return (len(_list(spec.get("lines"))) if spec.get("reveal") else 0), False


def _opening(spec: dict) -> tuple[list[int], int]:
    """A problem card's opening: the sentence each of its beats comes in at, and the one it is gone at (0: none)."""
    o = spec.get("opening") if spec.get("kind") == "problem" else None
    if not o:
        return [], 0
    beats = _list(o.get("beats"))
    at = ([int(x) for x in _list(o.get("reveal"))] + [1] * len(beats))[:len(beats)]
    return at, int(o.get("until") or max(at + [1]) + 1)


def _last_at(spec: dict) -> int | None:
    given = next((spec[k] for k in ("foot_at", "between_at", "line_at", "cta_at", "last_at") if spec.get(k)), None)
    return int(given) if given else None


def _steps(spec: dict) -> dict:
    """How the card builds: {"parts": the step of each part, "last": the step of what ends it (or None), "clock":
    the step of a problem card's clock (0: there from the start), "steps": how many, "when": the sentence each step
    is given, from step 1 (None: they are spread over the scene's sentences, which plan() is told)}."""
    n, ends = _parts(spec)
    reveal = spec.get("reveal")
    timed = spec.get("kind") == "problem" and str(spec.get("clock") or "").strip() and spec.get("clock_at")
    clock = max(1, int(spec["clock_at"])) if timed else 0  # the sentence the clock is timed to, if it is
    if isinstance(reveal, (list, tuple)) and n:
        at = [int(x) for x in reveal][:n]
        while len(at) < n:  # a short list: the parts it leaves out follow, a sentence each
            at.append((at[-1] if at else 0) + 1)
        beats, until = _opening(spec)
        when = sorted(set(at) | ({clock} if clock else set()) | set(beats) | ({until} if until else set()))
        out = {"parts": [when.index(a) + 1 for a in at], "last": None, "clock": when.index(clock) + 1 if clock else 0,
               "beats": [when.index(a) + 1 for a in beats], "until": when.index(until) + 1 if until else 0}
        if ends:  # last, whatever it is given: at its own sentence or the one after the last part's
            when.append(max(_last_at(spec) or when[-1] + 1, when[-1]))
            out["last"] = len(when)
        return {**out, "when": when, "steps": len(when)}
    steps = n + (1 if ends else 0)
    # a step a sentence: the clock comes with its sentence's step. Spread, no step has a sentence yet: from the start
    clock = min(clock, steps) if reveal == "sentences" else 0
    return {"parts": list(range(1, n + 1)), "last": steps if ends else None, "clock": clock, "steps": steps,
            "when": None}


def plan(spec: dict, n_sentences: int) -> dict[int, int]:
    """{sentence (1-based): the step to reveal as that sentence starts}. The last step is reached by the last
    sentence, whatever the spec says: a part timed past the scene's end comes in on its last sentence."""
    spec = {**(spec or {}), "kind": _kind(spec or {})}
    b = _steps(spec)
    n, steps, parts = int(n_sentences), b["steps"], len(b["parts"])
    if steps < 1 or n < 1:
        return {}

    each = spec.get("reveal") == "sentences"  # asked for a step a sentence from sentence 1; else they are spread

    def over(count: int, sentences: int) -> list[int]:  # a sentence for each of `count` steps, in that many sentences
        if each and count <= sentences:
            return list(range(1, count + 1))
        return [1 + k * sentences // count for k in range(count)]  # evenly: more of them than sentences share

    given = _last_at(spec) if b["last"] else None
    if b["when"] is not None:
        at = list(b["when"])
    elif spec["kind"] == "close" and not spec.get("reveal"):  # as they are spoken: the scene's last sentences
        at = [n - parts + k for k in range(1, parts + 1)] + ([n] if b["last"] else [])
    elif given:  # the parts before it, and it at its own sentence
        at = over(parts, max(1, min(n, given) - 1)) + [given]
    else:
        at = over(steps, n)
    out: dict[int, int] = {}
    reached = 1
    for step, sentence in enumerate(at, 1):
        reached = max(reached, min(max(1, int(sentence)), n))  # in the scene, and never before the step before it
        out[reached] = step
    return out


# ------------------------------------------------------------------------------------------------------- cards
def _step(n: int, delay: float = 0.0, settle: float = 0.0, style: str = "") -> str:
    style = (f"--d:{delay:g}s;" if delay else "") + (f"--settle:{settle:g}s;" if settle else "") + style
    return f' data-step="{n}"' + (f' style="{style}"' if style else "")


def _head(spec: dict, cls: str = "") -> str:
    out = '<div class="bar" data-step="0"></div>'
    sub = str(spec.get("sub") or "").strip()
    if spec.get("title"):
        cls = f"{cls} with-sub".strip() if sub else cls
        out += f'<h1 class="{cls}" data-step="0" style="--d:.1s">{words(spec["title"])}</h1>'
    if sub:
        out += f'<p class="subline" data-step="0" style="--d:.2s">{words(sub)}</p>'
    return out


def _clock(text: str) -> str:
    """A dial with a tick for each day (twelve when there are few, or none are counted), the first one lit, and
    the deadline in the middle."""
    m = re.match(r"\s*(\d+)\s+(\S.*)$", text)
    count = int(m.group(1)) if m else 0
    ticks = count if 12 <= count <= 60 else (60 if count > 60 else 12)
    marks = ""
    for k in range(ticks):
        y1, cls, width = (8, "tk lit", 5) if k == 0 else (12, "tk", 3)
        marks += (f'<line class="{cls}" x1="150" y1="{y1}" x2="150" y2="30" '
                  f'transform="rotate({k * 360 / ticks:.2f} 150 150)" stroke-width="{width}"/>')
    if m:
        label = (f'<text x="150" y="168" class="big" font-size="104" font-weight="700" letter-spacing="-3">'
                 f'{escape(m.group(1))}</text><text class="unit" x="150" y="212" font-size="34">'
                 f'{words(m.group(2))}</text>')
    else:  # words alone ("a year", "end of quarter"): on as many lines as keep them inside the ticks
        rows, row = [], ""
        for word in text.split():
            if row and len(row) + 1 + len(word) > 9:
                rows.append(row)
                row = word
            else:
                row = f"{row} {word}".strip()
        rows = (rows + [row])[:3]
        longest = max(len(r) for r in rows)
        size = 60 if longest <= 6 else 44 if longest <= 9 else 34
        top = 150 - (len(rows) - 1) * size * 0.56 + size * 0.34
        label = "".join(f'<text x="150" y="{top + k * size * 1.12:.0f}" class="big" font-size="{size}" '
                        f'font-weight="700">{words(r)}</text>' for k, r in enumerate(rows))
    return (f'<svg viewBox="0 0 300 300" role="img" aria-label="{escape(text)}" text-anchor="middle" '
            f'stroke-linecap="round">{marks}{label}</svg>')


def _problem(spec: dict, b: dict) -> str:
    clock = str(spec.get("clock") or "").strip()
    seen: dict[int, int] = {}
    items = ""
    for text, step in zip(_list(spec.get("lines")), b["parts"]):
        k = seen[step] = seen.get(step, -1) + 1  # lines that share a step come in one after the other
        items += f'<li{_step(step, 0.3 * k)}><i></i><span>{words(text)}</span></li>'
    body = _head(spec, _size(spec.get("title")))
    body += f'<div class="body{" has-clock" if clock else ""}"><ol class="lines">{items}</ol>'
    if clock:
        body += (f'<div class="clockbox"><div class="clock"{_step(b["clock"], 0 if b["clock"] else 0.35)}>'
                 f'{_clock(clock)}</div></div>')
    body += "</div>"
    if b["last"]:
        body += f'<p class="foot"{_step(b["last"])}>{words(spec["foot"])}</p>'
    return body


def _over(spec: dict, b: dict, theme: str) -> str:
    """A problem card's opening: the close's supernova, a page of its own over the card. Its own step 1 is its title and
    2 on are its beats, so the card's step that brings in beat k reveals k + 2 there."""
    o = spec.get("opening")
    if not o or not b.get("until"):
        return ""
    own: dict[int, int] = {}
    for k, step in enumerate(b["beats"]):
        own[step] = max(own.get(step, 0), k + 2)
    page = closing.html({"title": o.get("title"), "beats": _list(o.get("beats")), "cta": ""}, theme)
    return (f'<iframe class="opening" data-until="{b["until"]}" data-own="{escape(json.dumps(own))}" '
            f'srcdoc="{escape(page)}"></iframe>')


# stages: (the node's size, its name's, what is done there's), in px at full scale
MAP_SIZES = {1: (116, 46, 34), 2: (116, 46, 34), 3: (116, 46, 34), 4: (112, 44, 34), 5: (104, 40, 32),
             6: (94, 36, 30), 7: (86, 32, 30)}


def _map(spec: dict, b: dict) -> str:
    stages = [s if isinstance(s, dict) else {"name": s} for s in _list(spec.get("stages"))]
    n = max(1, len(stages))
    node, name, does = MAP_SIZES.get(n, (max(56, 600 // n), 30, 30))
    body = _head(spec, _size(spec.get("title"), sizes=((40, ""),)))
    on_it = {_who(s.get("who")) for s in stages} | ({"hub"} if b["last"] else set())
    # the actors this map marks, each named once and always in one order (an agent, a person, the hub, a rule): a
    # map with no agent on it names none, so its legend never promises one the video does not show
    keys = [(who, label) for who, label in LEGEND + [("rule", "A rule")] if who in on_it]
    if keys:
        legend = "".join(f'<span class="key {who}">{_disc(who)}{label}</span>' for who, label in keys)
        body += f'<div class="legend" data-step="0" style="--d:.3s">{legend}</div>'
    cells = ""
    for k, (stage, step) in enumerate(zip(stages, b["parts"]), 1):
        who = _who(stage.get("who"))
        d = 0.0
        if k > 1:  # the line from the stage before draws on, and this stage comes in at its end
            d = 0.3
            cells += (f'<div class="link draws" data-step="{step}" style="grid-column:{k - 1} / span 2"><i></i>'
                      f'{ARROW}</div>')
        col = f"grid-column:{k};"
        cells += f'<div class="node {who}"{_step(step, d, style=col)}>{_disc(who)}</div>'
        cells += f'<div class="nm"{_step(step, d + 0.1, style=col)}>{words(stage.get("name"))}</div>'
        cells += f'<div class="does"{_step(step, d + 0.18, style=col)}>{words(stage.get("does"))}</div>'
    lit = f' data-at="{b["last"]}"' if b["last"] else ""  # the path takes the hub's colour with the line between
    body += f'<div class="path hub"{lit} style="--n:{n};--node:{node};--name:{name};--does:{does}">{cells}</div>'
    if b["last"]:
        body += (f'<div class="between hub"{_step(b["last"])}>{_disc("hub")}<span class="t">'
                 f'{words(spec["between"])}</span></div>')
    return body


def _terms(spec: dict, b: dict) -> str:
    body = _head(spec, _size(spec.get("title"), sizes=((40, ""),)))
    cells, parts = "", iter(b["parts"])
    for r, row in enumerate(_list(spec.get("rows")), 1):
        who, step, at = _who(row.get("who")), next(parts), f"grid-row:{r};"
        cells += f'<div class="word {who}"{_step(step, style=at)}>{_disc(who)}{words(row.get("word"))}</div>'
        cells += f'<div class="to draws" data-step="{step}" style="{at}"><i></i>{ARROW}</div>'
        cells += f'<div class="paper"{_step(step, 0.3, style=at)}>{words(row.get("paper"))}</div>'
        more = "".join(f"<span{_step(next(parts))}>{words(m)}</span>" for m in _list(row.get("more")))
        if more:
            cells += f'<div class="more {who}" style="{at}">{more}</div>'
    body += f'<div class="terms">{cells}</div>'
    if b["last"]:
        body += (f'<div class="between hub"{_step(b["last"])}>{_disc("hub")}<span class="t">'
                 f'{words(spec["between"])}</span></div>')
    return body


ACROSS = 8  # states side by side in one row of a workflow card


def _workflow(spec: dict, b: dict) -> str:
    lanes, parts = _list(spec.get("lanes")), iter(b["parts"])
    on_it = {_who(s.get("who")) for x in lanes for s in _list(x.get("states"))}
    keys = [(who, label) for who, label in LEGEND if who in on_it]
    if any(s.get("signed") for x in lanes for s in _list(x.get("states"))):
        keys.append(("rule", "Signed"))
    legend = "".join(f'<span class="key {who}">{_disc(who)}{label}</span>' for who, label in keys)
    body = ('<div class="bar" data-step="0"></div><div class="top">'
            f'<h1 data-step="0" style="--d:.1s">{words(spec.get("title"))}</h1>'
            f'<div class="legend" data-step="0" style="--d:.3s">{legend}</div></div>')
    rows: list[list[str]] = []
    out, across = "", 0
    for x in lanes:
        states = _list(x.get("states"))
        n = len(states)
        steps = [next(parts) for _ in states]
        cells = ""
        for k, (s, step) in enumerate(zip(states, steps)):
            who = _who(s.get("who"))
            seal = f'<span class="seal rule">{_disc("rule")}</span>' if s.get("signed") else ""
            cells += (f'<div class="st {who}" data-at="{step}">' + ('<span class="ln"></span>' if k else "")
                      + f'<div class="mk">{_disc(who)}{seal}</div><div class="nm2">{words(s.get("name"))}</div>'
                      f'<div class="dz">{words(s.get("does"))}</div></div>')
        lane = (f'<section class="lane" data-at="{steps[0] if steps else 1}" style="--n:{n}"><header><b>{words(x.get("name"))}</b>'
                f'<span>{words(x.get("sub"))}</span></header><div class="states">{cells}</div>')
        if rows and across + n <= ACROSS:  # beside the one before it, joined to it
            rows[-1][-1] = rows[-1][-1].replace("</header>", "</header><i class=\"hop\"></i>", 1)
            rows[-1].append(lane + "</section>")
            across += n
        else:
            if rows:
                rows.append(["", f'<div class="drop"><i class="d1"></i><i class="d0"></i><i class="d2"></i>'
                                 f'<p>{words(x.get("joins"))}</p></div>'])
            rows.append([lane + "</section>"])
            across = n
    for r in rows:
        out += r[1] if r[0] == "" else f'<div class="row">{"".join(r)}</div>'
    body += f'<div class="lanes" data-step="0" style="--d:.35s">{out}</div>'
    if b["last"]:
        body += (f'<div class="between hub"{_step(b["last"])}>{_disc("hub")}<span class="t">'
                 f'{words(spec["between"])}</span></div>')
    return body


NUMBER = r"\d+(?:[.,]\d+)*"


def _item(text: str, k: int) -> str:
    """One thing a column says. "3 decisions": a big 3 and "decisions". A number further in ("Routed 7 steps") is
    set larger where it stands."""
    text = str(text).strip()
    m = re.match(rf"({NUMBER})\s+(\S.*)$", text)
    if m:
        return f'<li class="stat" style="--i:{k}"><b>{escape(m.group(1))}</b><span>{words(m.group(2))}</span></li>'
    pieces = re.split(rf"(?<![\w.,])({NUMBER})(?!\w)", _held(text))  # odd pieces are the numbers
    marked = "".join(f"<b>{escape(p)}</b>" if i % 2 else escape(p) for i, p in enumerate(pieces))
    return f'<li class="say" style="--i:{k}">{marked}</li>'


# the most items in a column: (a leading number's size, its words', a plain item's, the space between items)
RECAP_SIZES = {1: (120, 40, 44, 16), 2: (112, 40, 44, 16), 3: (92, 38, 42, 14), 4: (74, 36, 40, 14),
               5: (62, 34, 38, 12)}


def _recap(spec: dict, b: dict) -> str:
    columns = [c if isinstance(c, dict) else {"head": c} for c in _list(spec.get("columns"))]
    kept = [[str(x) for x in _list(c.get("items")) if str(x).strip()] for c in columns]
    num, lab, say, gap = RECAP_SIZES.get(max([len(x) for x in kept] + [1]), (54, 32, 36, 10))
    whos = [_who(c.get("who")) for c in columns]
    main = whos.index("hub") if "hub" in whos else -1  # the hub's column is the point: wider, and filled
    widths = ["1.45fr" if k == main else "1fr" for k in range(len(columns))]
    tagged = False
    cells = []
    for k, (col, who, items, step) in enumerate(zip(columns, whos, kept, b["parts"])):
        rows = "".join(_item(x, i) for i, x in enumerate(items)) or '<li class="none" style="--i:0">none here</li>'
        tag, sub = str(col.get("tag") or "").strip(), str(col.get("sub") or "").strip()
        tagged = tagged or bool(tag)
        cells.append(f'<section class="col {who}{" main" if k == main else ""}"'
                     f'{_step(step, settle=0.75 + 0.11 * max(1, len(items)))}>'
                     + (f'<span class="tag">{words(tag)}</span>' if tag else "")
                     + f'<header>{_disc(who)}<h2>{words(col.get("head") or HEADS.get(who, ""))}</h2></header>'
                     + (f'<p class="sub">{words(sub)}</p>' if sub else "") + f'<ul>{rows}</ul></section>')
    between = str(spec.get("between") or "").strip() if b["last"] else ""
    if between and len(cells) == 2:  # between the two columns, joined to both
        cells.insert(1, f'<div class="bridge draws"{_step(b["last"], settle=0.95)}><i></i>'
                        f'<p>{words(between)}</p></div>')
        widths.insert(1, "1.15fr")
        between = ""
    body = _head(spec, _size(spec.get("title"), sizes=((40, ""),)))
    if cells:
        body += (f'<div class="cols{" tagged" if tagged else ""}" style="grid-template-columns:{" ".join(widths)};'
                 f'--num:{num};--lab:{lab};--say:{say};--gap:{gap}">{"".join(cells)}</div>')
    for text in (str(spec.get("line") or "").strip() if b["last"] else "", between):  # under the columns
        if text:
            body += f'<p class="line"{_step(b["last"])}>{words(text)}</p>'
    return body


def _chapter(spec: dict, b: dict) -> str:
    body = '<div class="bar" data-step="0"></div>'
    src, dst = spec.get("from"), spec.get("to")
    if src and dst:  # where it was, then the arrow draws on to where it goes: the hand-over is the hub's, so its blue
        step = b["parts"][0]
        body += (f'<div class="hand hub"><span class="chip" data-step="0" style="--d:.05s">{words(src)}</span>'
                 f'<span class="arrow draws" data-step="{step}"><i></i>{ARROW}</span>'
                 f'<span class="chip to"{_step(step, 0.35)}>{words(dst)}</span></div>')
    elif src or dst:
        body += f'<div class="hand"><span class="chip" data-step="0" style="--d:.05s">{words(src or dst)}</span></div>'
    if spec.get("title"):
        body += (f'<h1 class="{_size(spec["title"], sizes=((24, ""), (40, "t2")))}" data-step="0" style="--d:.15s">'
                 f'{words(spec["title"])}</h1>')
    if b["last"]:
        body += f'<p class="sub"{_step(b["last"])}>{words(spec["line"])}</p>'
    return body


def _close(spec: dict, b: dict) -> str:
    body = '<div class="bar" data-step="0"></div>'
    body += f'<h1 data-step="0" style="--d:.1s">{words(spec.get("title") or NAME)}</h1>'
    beats = "".join(f'<span class="{who}"{_step(step)}>{words(text)}</span> '
                    for (who, text), step in zip(_beats(spec), b["parts"]))
    body += f'<p class="beats">{beats}</p>'
    # the call to action's line is kept while it is blank, so the card does not move the day it is filled
    cta = words(str(spec.get("cta") or "").strip())
    body += f'<p class="cta"{_step(b["last"]) if b["last"] else ""}>{cta or "&nbsp;"}</p>'
    return body


def _plain(spec: dict, b: dict) -> str:
    title = str(spec.get("title") or "")
    body = '<div class="bar" data-step="0"></div>'
    if title:
        body += f'<h1 class="{"long" if len(title) > 32 else ""}" data-step="0" style="--d:.1s">{words(title)}</h1>'
    for k, line in enumerate(_list(spec.get("lines"))):
        pair = list(line) if isinstance(line, (list, tuple)) else [line]
        text, cls = str(pair[0] if pair else ""), (pair[1] if len(pair) > 1 else "")
        cls = cls if cls in ("small", "cta") else ("small" if len(text) > 60 else "")
        step = b["parts"][k] if b["parts"] else 0
        body += f'<p class="{cls}"{_step(step, 0 if step else (0.6 if cls else 0.35))}>{words(text) or "&nbsp;"}</p>'
    return body


MAKERS = {"problem": _problem, "map": _map, "terms": _terms, "workflow": _workflow, "recap": _recap, "chapter": _chapter, "close": _close, "title": _plain}


def html(spec: dict, theme: str = T.DEFAULT) -> str:
    """One card as a whole page, in the theme's colours (pipeline/themes.py). Open it at 1920x1080; window.reveal(n)
    builds it."""
    spec = {**(spec or {}), "kind": _kind(spec or {})}
    kind = spec["kind"]
    b = _steps(spec)
    body = f'<div class="content">{MAKERS[kind](spec, b)}</div>'
    if kind != "close":  # the close says the name large: not twice
        body += f'<div class="brand">{escape(NAME)}</div>'
    if kind == "problem":
        body += _over(spec, b, theme)
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><title>'
            + escape(str(spec.get("title") or kind)) + "</title><style>" + theme_css(theme) + "\n" + actor_css(theme) + CSS
            + "</style></head>"
            + f'<body class="k-{kind}">' + body + "<script>" + JS + "</script></body></html>")


# ------------------------------------------------------------------------------------------------------- checks
contrast = T.contrast


def colours(theme: str = T.DEFAULT) -> list[tuple[str, str, str, float, float]]:
    """Every colour the cards put on the ground in a theme, with its contrast there and the least it needs: (what,
    colour, on what, contrast, least). Type needs 4.5:1; a mark (a node, a line) and the glyph on a node 3:1."""
    return T.colours(theme)


if __name__ == "__main__":
    for theme in T.THEMES:
        for what, c, on, ratio, least in colours(theme):
            print(f"{'ok ' if ratio >= least else 'LOW'} {theme:5} {ratio:5.2f}:1 (needs {least}:1)  {c} on {on}  {what}")
        for what, c, on, ratio, least in T.overlay_colours(theme):
            print(f"{'ok ' if ratio >= least else 'LOW'} {theme:5} {ratio:5.2f}:1 (needs {least}:1)  {c} on {on}  "
                  f"overlay: {what}")
    card = {"kind": "problem", "lines": ["a", "b", "c", "d"], "foot": "e"}
    for spec, n, want in [
            ({**card, "reveal": [2, 2, 3, 3], "foot_at": 4}, 4, {2: 1, 3: 2, 4: 3}),   # STORY.md's: lines share a step
            ({**card, "reveal": [2, 2, 3, 3], "foot_at": 4}, 3, {2: 1, 3: 3}),         # a short scene: the foot too
            ({**card, "reveal": [5, 6, 7, 8]}, 10, {5: 1, 6: 2, 7: 3, 8: 4, 9: 5}),    # the foot: the sentence after
            ({**card, "reveal": "sentences"}, 10, {1: 1, 2: 2, 3: 3, 4: 4, 5: 5}),     # a step a sentence, from the 1st
            ({**card, "reveal": "sentences"}, 2, {1: 3, 2: 5}),                        # all of it by the last sentence
            ({**card, "reveal": "sentences", "foot_at": 9}, 10, {1: 1, 2: 2, 3: 3, 4: 4, 9: 5}),
            (card, 10, {1: 1, 3: 2, 5: 3, 7: 4, 9: 5}),                                # no reveal: spread over them
            ({**card, "foot_at": 7}, 10, {1: 1, 2: 2, 4: 3, 5: 4, 7: 5}),              # spread over the ones before it
            ({"kind": "close"}, 4, {2: 1, 3: 2, 4: 3}),                                # "Nova.", then the beats
            ({"kind": "close", "reveal": "sentences"}, 4, {1: 1, 2: 2, 3: 3}),
            ({"kind": "recap", "columns": ["a", "b"], "between": "c", "reveal": [2, 3], "line_at": 4}, 4,
             {2: 1, 3: 2, 4: 3}),                                                       # the line between ends it
            ({"kind": "title", "title": "x", "lines": ["y"]}, 3, {})]:                 # shows whole
        got = plan(spec, n)
        said = ", ".join(f"{k}={v!r}" for k, v in spec.items() if k in ("reveal", "foot_at"))
        print(f"{'ok ' if got == want else 'BAD'} plan({spec['kind']}{', ' if said else ''}{said}; {n} sentences) "
              f"= {got}")
