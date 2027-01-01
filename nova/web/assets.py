"""Static assets for the web UI: one stylesheet and one script, served from /static.

The layout follows the familiar shape of a work tracker: a top bar, a sidebar of places, a board of columns, and a
record page with the workflow strip on top, the content next, then the details tabs and comments (no side column). The look borrows common work-tracker
design patterns (tokens, lozenges, section messages, modals); the palette, corners and type are Nebari's (below). The script draws
workflow diagrams, runs the visual workflow editor, the avatar menu and the confirmation dialog. It never evaluates
anything: the editor only builds the definition's JSON text, and the server checks it.
"""

from __future__ import annotations

from pathlib import Path

FONT_DIR = Path(__file__).parent / "fonts"
VENDOR_DIR = Path(__file__).parent / "vendor"
VENDOR_SCRIPTS = ("codemirror.js", "drawing.js", "nodegraph.js")  # vendored scripts (nova/web/vendor/README.md): each is loaded only by a page that asks


def vendor_scripts() -> dict[str, bytes]:
    """The vendored scripts by file name, read once from nova/web/vendor."""
    if not _VENDOR:
        _VENDOR.update({name: (VENDOR_DIR / name).read_bytes() for name in VENDOR_SCRIPTS})
    return _VENDOR


_VENDOR: dict[str, bytes] = {}


def vendor_url(name: str) -> str:
    """The address of a vendored script, with its digest so a changed file is fetched anew (it is cached for a year)."""
    import hashlib
    return f"/static/vendor/{name}?v={hashlib.sha256(vendor_scripts()[name]).hexdigest()[:12]}"


def font_file(path: str) -> bytes | None:
    """The bytes of a bundled font served at /static/fonts/<name>.woff2, or None (one name, no directory climbing)."""
    name = path.rpartition("/")[2]
    if not path.startswith("/static/fonts/") or not name.endswith(".woff2") or name != Path(name).name:
        return None
    try:
        return (FONT_DIR / name).read_bytes()
    except OSError:
        return None


# The look is the Nebari design system (https://github.com/nebari-dev/nebari-design) in its own colours. The accent is
# the blue #4d75fe (the focus ring) stepped on Nebari's lightness ramp (buttons and links a step deeper, #375bfa, so white
# text on them reads); the amber #faa944 marks warnings. From Nebari: the teal
# accent, zinc surfaces and neutral, green, yellow and red ramps (hex values of its globals.css), its light and dark
# semantic roles (canvas, header, card, muted; primary, ring), its 0.625rem radius (--radius and its two smaller steps),
# and its fonts, Geist and IBM Plex Mono. Token names are Nova's own.

# Dark tokens, used twice: for the system preference and for an explicit data-theme="dark".
_DARK = """color-scheme:dark;
--bg:#1a1a1c;--surface:#353538;--raised:#353538;--raised-hover:#47474b;--overlay:#353538;--sunken:#262628;--header:#262628;
--fg:#f8f8f8;--subtle:#d4d4d7;--subtlest:#b7b7bb;--border:#5a5a61;--border-bold:#85858e;
--input-border:#85858e;--control-border:#85858e;--card-edge:#5a5a61;--focus:#7498ff;
--neutral:#3d4956;--neutral-hover:#4e5c6d;--neutral-pressed:#617388;
--disabled-bg:#353538;--disabled-fg:#7a7a84;
--brand:#375bfa;--brand-hover:#253edf;--brand-pressed:#1c31b1;--brand-fg:#ffffff;
--selected-bg:#122154;--selected-fg:#9ab5fc;--link:#9ab5fc;--link-hover:#c3d4fe;
--input-bg:#262628;--input-hover:#1a1a1c;
--danger:#f46f63;--danger-hover:#f29e93;--danger-on:#1a1a1c;--danger-bg:#490e0c;--danger-fg:#f9c6bf;--danger-icon:#f77c71;
--success:#28bc5c;--success-bg:#0a2f15;--success-fg:#afe4b8;--success-icon:#28bc5c;
--warning:#faa944;--warning-bg:#302501;--warning-fg:#f2d26e;--warning-icon:#dcb314;
--info-bg:#122154;--info-fg:#9ab5fc;--info-icon:#7a9dff;
--discovery:#45b2a9;--discovery-bg:#0a2d2a;--discovery-fg:#a1e3dc;
--loz-default-bg:#3d4956;--loz-default-fg:#cfd5db;--loz-inprogress-bg:#122154;--loz-inprogress-fg:#9ab5fc;
--loz-success-bg:#0a2f15;--loz-success-fg:#afe4b8;--loz-removed-bg:#490e0c;--loz-removed-fg:#f9c6bf;
--loz-moved-bg:#302501;--loz-moved-fg:#f2d26e;--loz-new-bg:#0a2d2a;--loz-new-fg:#a1e3dc;
--lozb-default-bg:#93a0ae;--lozb-default-fg:#1a1a1c;--lozb-inprogress-bg:#375bfa;--lozb-inprogress-fg:#ffffff;
--lozb-success-bg:#28bc5c;--lozb-success-fg:#1a1a1c;--lozb-removed-bg:#f46f63;--lozb-removed-fg:#1a1a1c;
--lozb-moved-bg:#faa944;--lozb-moved-fg:#1a1a1c;--lozb-new-bg:#45b2a9;--lozb-new-fg:#1a1a1c;
--ki-task:#7498ff;--ki-gate:#45b2a9;--ki-notice:#dbb14e;--ki-hold:#f46f63;--ki-automation:#93a0ae;--ki-fg:#000000;
--service:#f2d26e;--service-bg:#302501;
--shadow-raised:0 0 0 1px var(--card-edge),0 1px 1px #00000080;
--shadow-bar:0 1px 2px #0000004d;
--shadow-overlay:0 0 0 1px #ffffff1a,0 8px 12px #0000005c,0 0 1px 1px #00000080;
--backdrop:#00000099;
--series-1:#7498ff;--series-2:#45b2a9;--series-3:#dbb14e;--series-4:#c575f4;--series-5:#28bc5c;--series-6:#f46f63;
--series-7:#85858e;--series-8:#cfd5db;--grid:#47474b;
"""

CSS = (r"""
/* Nebari's type: Geist (sans) and IBM Plex Mono (mono), both SIL OFL 1.1, bundled in nova/web/fonts (licences beside
   them) and served from /static/fonts (relative to the stylesheet, so an app prefix keeps them): nothing is fetched from another site. */
@font-face{font-family:'Geist Variable';font-style:normal;font-display:swap;font-weight:100 900;
src:url(fonts/geist-latin-ext-wght-normal.woff2) format('woff2-variations');
unicode-range:U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,U+1D00-1DBF,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C0,U+2113,U+2C60-2C7F,U+A720-A7FF}
@font-face{font-family:'Geist Variable';font-style:normal;font-display:swap;font-weight:100 900;
src:url(fonts/geist-latin-wght-normal.woff2) format('woff2-variations');
unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD}
@font-face{font-family:'IBM Plex Mono';font-style:normal;font-display:swap;font-weight:400;
src:url(fonts/ibm-plex-mono-latin-ext-400-normal.woff2) format('woff2');
unicode-range:U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,U+1D00-1DBF,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C4,U+2113,U+2C60-2C7F,U+A720-A7FF}
@font-face{font-family:'IBM Plex Mono';font-style:normal;font-display:swap;font-weight:400;
src:url(fonts/ibm-plex-mono-latin-400-normal.woff2) format('woff2');
unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD}
@font-face{font-family:'IBM Plex Mono';font-style:normal;font-display:swap;font-weight:500 700;
src:url(fonts/ibm-plex-mono-latin-600-normal.woff2) format('woff2');
unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD}
:root{color-scheme:light;
--bg:#ffffff;--surface:#ffffff;--raised:#ffffff;--raised-hover:#eeeeef;--overlay:#ffffff;--sunken:#f8f8f8;--header:#f8f8f8;
--fg:#262628;--subtle:#5a5a61;--subtlest:#6a6a73;--border:#b7b7bb;--border-bold:#85858e;
--input-border:#85858e;--control-border:#85858e;--card-edge:#b7b7bb;--focus:#4d75fe;
--neutral:#eceff1;--neutral-hover:#cfd5db;--neutral-pressed:#b0b8c2;
--disabled-bg:#eeeeef;--disabled-fg:#92929b;
--brand:#375bfa;--brand-hover:#253edf;--brand-pressed:#1c31b1;--brand-fg:#ffffff;
--selected-bg:#e8efff;--selected-fg:#253edf;--link:#375bfa;--link-hover:#253edf;
--input-bg:#ffffff;--input-hover:#f8f8f8;
--danger:#d2161c;--danger-hover:#ac030f;--danger-on:#ffffff;--danger-bg:#ffe9e5;--danger-fg:#ac030f;--danger-icon:#d2161c;
--success:#03893c;--success-bg:#dbf7df;--success-fg:#006e2e;--success-icon:#03893c;
--warning:#faa944;--warning-bg:#fcedcc;--warning-fg:#725600;--warning-icon:#a78001;
--info-bg:#e8efff;--info-fg:#1c31b1;--info-icon:#375bfa;
--discovery:#319890;--discovery-bg:#d1f8f3;--discovery-fg:#236762;
--loz-default-bg:#eceff1;--loz-default-fg:#4e5c6d;--loz-inprogress-bg:#e8efff;--loz-inprogress-fg:#253edf;
--loz-success-bg:#dbf7df;--loz-success-fg:#006e2e;--loz-removed-bg:#ffe9e5;--loz-removed-fg:#ac030f;
--loz-moved-bg:#fcedcc;--loz-moved-fg:#725600;--loz-new-bg:#d1f8f3;--loz-new-fg:#236762;
--lozb-default-bg:#4e5c6d;--lozb-default-fg:#ffffff;--lozb-inprogress-bg:#375bfa;--lozb-inprogress-fg:#ffffff;
--lozb-success-bg:#03893c;--lozb-success-fg:#ffffff;--lozb-removed-bg:#d2161c;--lozb-removed-fg:#ffffff;
--lozb-moved-bg:#faa944;--lozb-moved-fg:#262628;--lozb-new-bg:#2c817a;--lozb-new-fg:#ffffff;
--ki-task:#375bfa;--ki-gate:#2c817a;--ki-notice:#8e6c03;--ki-hold:#d2161c;--ki-automation:#617388;--ki-fg:#ffffff;
--service:#725600;--service-bg:#fcedcc;
--shadow-raised:0 0 0 1px var(--card-edge),0 1px 2px #0000000f;
--shadow-bar:0 1px 2px #0000000f;
--shadow-overlay:0 0 0 1px #0000000f,0 8px 12px #26262826,0 0 1px #2626284f;
--backdrop:#00000080;
/* a chart's series, in a fixed order (each mode's steps checked against its surface), and its hairline grid */
--series-1:#375bfa;--series-2:#319890;--series-3:#a78001;--series-4:#9547c0;--series-5:#00a148;--series-6:#e93f38;
--series-7:#85858e;--series-8:#3d4956;--grid:#d4d4d7;
--radius:10px;--radius-md:8px;--radius-sm:6px;--radius-xs:2px;--radius-pill:999px;
/* the type scale: seven sizes (see ``on_tokens`` at the end of this file); 28 is a record's title */
--fs-1:12px;--fs-2:14px;--fs-3:16px;--fs-4:20px;--fs-5:24px;--fs-6:28px;--fs-7:32px;
--font-sans:'Geist Variable',ui-sans-serif,system-ui,-apple-system,'Segoe UI',Roboto,'Helvetica Neue',Arial,sans-serif;
--font-mono:'IBM Plex Mono',ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
/* older names, kept so existing markup and the diagram keep working; they follow the tokens above */
--muted:var(--subtlest);--line:var(--border);--line-2:var(--border-bold);--hover:var(--neutral);--brand-soft:var(--selected-bg);
--shadow:var(--shadow-raised);--todo:var(--loz-default-fg);--todo-bg:var(--loz-default-bg);
--prog:var(--loz-inprogress-fg);--prog-bg:var(--loz-inprogress-bg);--wait:var(--loz-moved-fg);--wait-bg:var(--loz-moved-bg);
--done:var(--success-fg);--done-bg:var(--success-bg);--bad:var(--danger-fg);--bad-bg:var(--danger-bg);
--agent:var(--discovery-fg);--agent-bg:var(--discovery-bg);--person:var(--success-fg);--person-bg:var(--success-bg)}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){""" + _DARK + r"""}}
:root[data-theme=dark]{""" + _DARK + r"""}

/* ---- base and type */
*,*::before,*::after{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--fg);font:400 14px/20px var(--font-sans);overflow-wrap:break-word}
a{color:var(--link);text-decoration:none}a:hover{color:var(--link-hover);text-decoration:underline}
h1{font-size:24px;line-height:28px;font-weight:600;margin:0 0 16px}
h2{font-size:16px;line-height:20px;font-weight:600;margin:24px 0 8px}
h3{font-size:14px;line-height:16px;font-weight:600;margin:16px 0 4px}
small,.small{font-size:12px;line-height:16px}
p{margin:0 0 12px}
code{font:12px/16px var(--font-mono);background:var(--neutral);padding:0 4px;
border-radius:var(--radius-sm);overflow-wrap:anywhere}
[hidden]{display:none!important}
:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
/* a focused thing is never under the sticky top bar (WCAG 2.4.11): the page scrolls it clear of the bar and a little more */
html{scroll-padding-top:72px}
/* a placeholder is as legible as the secondary text, in both themes (the browser's own is lighter than 4.5:1 on a dark input) */
::placeholder{color:var(--subtlest);opacity:1}
.visually-hidden{position:absolute!important;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;
clip:rect(0 0 0 0);clip-path:inset(50%);white-space:nowrap;border:0}
.muted{color:var(--subtlest)}.off{color:var(--danger-fg);font-weight:600}
.req{color:var(--danger-fg);font-weight:600;margin-left:4px}
.req-note{font-size:12px;line-height:16px;margin:0}.req-note .req{margin-left:0}

/* ---- top bar */
.top{position:sticky;top:0;z-index:20;display:flex;align-items:center;gap:8px;height:56px;padding:0 12px;
background:var(--header);color:var(--fg);border-bottom:1px solid var(--border)}
.logo{display:flex;align-items:center;gap:8px;font-weight:600;color:var(--fg);white-space:nowrap;padding:4px 8px;
border-radius:var(--radius-md)}
a.logo:hover{background:var(--neutral);color:var(--fg);text-decoration:none}
.logo .mark{min-width:24px;width:auto;height:24px;padding:0 4px;border-radius:var(--radius-sm);background:var(--brand);
color:var(--brand-fg);display:grid;place-items:center;font-size:11px;font-weight:700}
.logo .mark.logo-img{width:24px;min-width:24px;padding:0;background:transparent}
.mark.logo-img img{display:block;width:24px;height:24px;object-fit:contain;border-radius:var(--radius-sm)}
.logo-current{display:flex;align-items:center;gap:8px}
.logo-current .mark.logo-img{display:grid;width:24px;height:24px}
.top form.search{flex:0 1 400px;margin:0 0 0 8px;min-width:0;position:relative}
.search-suggest{position:absolute;left:0;right:0;top:100%;margin-top:2px;z-index:20;background:var(--overlay);
  border-radius:var(--radius-md);box-shadow:var(--shadow-overlay);padding:4px;display:flex;flex-direction:column}
.search-suggest[hidden]{display:none}
.search-suggest a{padding:6px 8px;border-radius:var(--radius-sm);color:var(--fg);text-decoration:none}
.search-suggest a:hover,.search-suggest a:focus-visible{background:var(--raised-hover)}
.q-suggest{max-height:min(320px,50vh);overflow-y:auto}
.q-suggest [role=option]{padding:6px 8px;border-radius:var(--radius-sm);cursor:pointer;overflow-wrap:anywhere}
.q-suggest [role=option] b{font:500 13px/20px var(--font-mono)}.q-suggest [role=option] small{color:var(--subtle);margin-left:8px}
.q-suggest [role=option]:hover{background:var(--raised-hover)}
.q-suggest [aria-selected=true],.q-suggest [aria-selected=true]:hover{background:var(--selected-bg);color:var(--selected-fg);box-shadow:inset 2px 0 0 var(--selected-fg)}
.q-form{max-width:none;margin:0 0 8px}.q-box{position:relative}.q-form textarea{font:14px/22px var(--font-mono);min-height:52px;resize:vertical}
.q-form .q-error{margin:8px 0}.q-error p{margin:0}.q-place{margin-top:8px!important}.q-place code{background:none;padding:0;white-space:pre-wrap;overflow-wrap:anywhere;font-size:13px;line-height:20px}
.q-place mark{background:var(--danger);color:var(--danger-on,#fff);border-radius:var(--radius-sm);padding:0 3px}.q-gap{font-style:italic}
.q-build,.q-help{margin:8px 0}.q-build>summary,.q-help>summary,.q-cols>summary{color:var(--link);font-weight:500}
.q-help[open]>summary{margin-bottom:8px}.q-help code{white-space:pre-wrap;overflow-wrap:anywhere}
.q-rows{max-width:none;padding:8px 0}.q-row{display:flex;flex-wrap:wrap;gap:8px;border:0;margin:0 0 8px;padding:0}
.q-row label{flex:0 1 220px;min-width:0;margin:0}.q-row label>span{font-size:12px;line-height:16px;color:var(--subtle)}
.q-bar{display:flex;flex-wrap:wrap;gap:8px 16px;align-items:baseline;margin:16px 0 8px}.q-count{margin:0;font-weight:600}
.q-cols form{padding:8px 0}.q-cols fieldset{border:0;margin:0 0 8px;padding:0;display:flex;flex-wrap:wrap;gap:4px 16px}
.q-pages{display:flex;align-items:center;gap:12px;margin:16px 0}
@media (max-width:640px){.q-row label{flex:1 1 100%}}
.search-suggest a.all{color:var(--subtle);border-top:1px solid var(--border);margin-top:4px;border-radius:0 0 var(--radius-sm) var(--radius-sm)}
.top form.search input{margin:0}
.top .spacer{flex:1}
.menu-toggle{display:none}
.me{display:flex;align-items:center;gap:8px;white-space:nowrap}
/* avatar menu: <div class="avatar-menu"><button aria-haspopup="menu" aria-expanded="false">..</button><div role="menu" hidden>..</div></div> */
.avatar-menu{position:relative}
.top>a.logo span:not(.mark){max-width:220px;overflow:hidden;text-overflow:ellipsis}
.avatar-menu .menu-sec{padding:8px 16px 2px;font-size:11px;line-height:16px;font-weight:700;text-transform:uppercase;letter-spacing:.04em;color:var(--subtlest)}
h2.pick-head{font-size:14px;line-height:20px;margin:16px 0 2px}h2.pick-head:first-child{margin-top:0}
.avatar-menu>button{display:inline-flex;align-items:center;gap:8px;background:transparent;color:var(--fg);padding:0 8px 0 4px;
height:32px;border-radius:16px;font-weight:500}
.avatar-menu>button .chev{color:var(--subtle)}
.avatar-menu>button:hover,.avatar-menu>button[aria-expanded=true]{background:var(--neutral-hover)}
.avatar-menu>button .av{width:24px;height:24px}
.avatar-menu [role=menu]{position:absolute;right:0;top:calc(100% + 8px);z-index:50;min-width:240px;max-width:calc(100vw - 32px);
padding:4px 0;background:var(--overlay);border-radius:var(--radius);box-shadow:var(--shadow-overlay)}
.avatar-menu .menu-head{padding:8px 16px;border-bottom:1px solid var(--border);margin-bottom:4px}
.avatar-menu .menu-head b{display:block}.avatar-menu .menu-head span{display:block;font-size:12px;line-height:16px;color:var(--subtlest)}
.avatar-menu [role=menuitem]{display:flex;align-items:center;gap:8px;width:100%;min-height:32px;padding:8px 16px;
color:var(--fg);background:transparent;border:0;border-radius:0;font:inherit;text-align:left;text-decoration:none;
box-shadow:inset 2px 0 0 transparent}
.avatar-menu [role=menuitem]:hover,.avatar-menu [role=menuitem]:focus{background:var(--neutral);color:var(--fg);text-decoration:none;
box-shadow:inset 2px 0 0 var(--brand)}
.avatar-menu [role=menuitem]:focus-visible{outline-offset:-2px}
.avatar-menu .menu-form{margin:0}.avatar-menu button[role=menuitem]{cursor:pointer}
.avatar-menu [role=separator],.avatar-menu hr{border:0;border-top:1px solid var(--border);margin:4px 0}

/* ---- shell and sidebar */
/* a second navigation column: a tree type's spaces, then the open space's pages */
.shell.has-subnav{grid-template-columns:280px 340px minmax(0,1fr)}
.subnav{border-right:1px solid var(--border);padding:16px 8px;position:sticky;top:56px;height:calc(100vh - 56px);
overflow-y:auto;background:var(--header)}
.subnav .sec{font-size:12px;line-height:16px;font-weight:600;color:var(--subtlest);margin:12px 8px 4px;list-style:none}
.subnav ul{list-style:none;margin:0;padding:0}.subnav ul ul{padding-left:14px}
.subnav a:not(.ot-name){display:block;padding:4px 8px;border-radius:var(--radius-md);color:var(--subtle);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.subnav a:not(.ot-name):hover{background:var(--neutral);color:var(--fg);text-decoration:none}
.subnav a:not(.ot-name)[aria-current=page]{background:var(--selected,var(--neutral));color:var(--selected-fg,var(--brand));font-weight:600}
.shell{display:grid;grid-template-columns:280px minmax(0,1fr);min-height:calc(100vh - 56px)}
.side{background:var(--header);border-right:1px solid var(--border);padding:16px 8px;position:sticky;top:56px;
height:calc(100vh - 56px);overflow-y:auto}
.side .organization{display:flex;gap:8px;align-items:center;padding:4px 12px 16px}
.side .organization b{display:block}.side .organization span{font-size:12px;line-height:16px;color:var(--subtlest)}
.side .sec{font-size:12px;line-height:16px;font-weight:600;color:var(--subtlest);margin:16px 12px 4px}
.side a.nav,.side .nav a{position:relative;display:flex;align-items:center;gap:8px;padding:8px 12px;border-radius:var(--radius-md);
color:var(--subtle);font-weight:500}
.side a.nav:hover,.side .nav a:hover{background:var(--neutral);color:var(--fg);text-decoration:none}
.side a.nav.on,.side a[aria-current=page]{background:var(--selected-bg);color:var(--selected-fg);
box-shadow:inset 2px 0 0 var(--selected-fg)}
.side a.nav.on:hover,.side a[aria-current=page]:hover{background:var(--selected-bg);color:var(--selected-fg)}
.side a svg{width:16px;height:16px;flex:none;stroke:currentColor;fill:none;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.side .count{margin-left:auto;font-size:12px;line-height:16px;background:var(--neutral);color:var(--fg);border-radius:8px;
padding:0 8px;min-width:24px;text-align:center}
.side a[aria-current=page] .count,.side a.nav.on .count{background:var(--brand);color:var(--brand-fg)}
.side .count.urgent,.side a.nav.on .count.urgent,.side a[aria-current=page] .count.urgent{background:var(--danger);color:var(--danger-on);font-weight:700}
.side .count.also{margin-left:4px}
.side .nav-row{position:relative}.side a.nav-plus{position:absolute;right:4px;top:6px;display:flex;align-items:center;justify-content:center;width:28px;height:28px;border-radius:var(--radius-md);color:var(--subtle)}
.side a.nav-plus:hover{background:var(--neutral);color:var(--fg)}html.side-icons .side a.nav-plus{display:none}
.vh{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
/* the Urgent band: first on Your work and on a chart, at every width */
.urgent-band{border:1px solid var(--danger);border-left-width:4px;border-radius:var(--radius);background:var(--danger-bg);padding:8px 16px;margin:0 0 16px}
.urgent-band h2{margin:4px 0 8px;color:var(--danger-fg);display:flex;align-items:center;gap:8px}
:is(.urgent-band,.late-line) .u-row{padding:8px 0;border-top:1px solid var(--border)}
:is(.urgent-band,.late-line) .u-row:first-child{border-top:0}
:is(.urgent-band,.late-line) .u-head{display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px}
:is(.urgent-band,.late-line) .u-head form{margin-left:auto}
:is(.urgent-band,.late-line) .u-value{color:var(--fg)}
:is(.urgent-band,.late-line) .u-work{display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;margin-top:4px}
:is(.urgent-band,.late-line) .u-go{margin-left:auto}
.late-line{margin:0 0 16px}
.lane.urgent{color:var(--danger-fg)}
.run-now{display:grid;grid-template-columns:max-content 1fr;gap:4px 16px;margin:0}.run-now dt{font-weight:600;color:var(--subtle)}.run-now dd{margin:0}
details.cancel-work>summary{list-style:none;cursor:pointer}details.cancel-work>summary::-webkit-details-marker{display:none}details.cancel-work[open]>summary{margin-bottom:8px}
.side .legal{margin:24px 12px 0;font-size:12px;line-height:16px;color:var(--subtlest)}
main{padding:24px 32px 32px;min-width:0}main:focus{outline:none}
/* ---- the settings pages: a page in groups */
.admin-group{margin:0 0 24px}.admin-group h2{font-size:16px;line-height:20px;margin:0 0 2px}
.admin-group>p{margin:0 0 8px}
.skip{position:absolute;left:8px;top:-48px;z-index:50;background:var(--surface);padding:8px 12px;border-radius:var(--radius-md)}
.skip:focus{top:8px}

/* ---- breadcrumbs: <nav aria-label="Breadcrumbs" class="crumbs"><ol><li><a>..</a></li>..</ol></nav> */
.crumbs{font-size:14px;line-height:20px;color:var(--subtle);margin:0 0 8px}
.crumbs ol{display:flex;flex-wrap:wrap;list-style:none;margin:0;padding:0}
.crumbs li{display:inline-flex;align-items:center;min-width:0}
.crumbs li+li::before{content:"/";content:"/" / "";padding:0 8px;color:var(--subtlest)}
.crumbs a{color:var(--subtle)}.crumbs a:hover{color:var(--subtle);text-decoration:underline}
.crumbs a[aria-current=page]{color:var(--subtle)}
.crumbs span.sep{margin:0 8px;color:var(--subtlest)}
.pagehead{display:flex;flex-wrap:wrap;align-items:flex-start;gap:8px 16px}
.pagehead h1{flex:1;min-width:min(420px,100%)}
.pagehead .actions{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
@media (max-width:640px){.pagehead+:is(section,.card,form,nav){margin-top:16px}}   /* the actions wrap below the heading there, and none of these has room of its own above it */
/* its menu hangs from the heading's right edge, not from its button, which is at the left where the actions wrap (a phone) */
.pagehead{position:relative}.pagehead .actions details.menu-pop{position:static}.pagehead .actions details.menu-pop>ul{top:auto;margin-top:4px}
#proposed-profile .actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}
#proposed-profile td{overflow-wrap:anywhere}#proposed-profile tbody th{vertical-align:top}
.permission-lines tbody th{vertical-align:top;border-bottom:0}.permission-lines tbody tr+tr>*{border-top:1px solid var(--border)}.choice-then{flex:1 0 100%;display:flex;flex-wrap:wrap;gap:4px 12px;align-items:baseline}
@media (max-width:640px){main .tablewrap table.fates,main #proposed-profile table{white-space:normal}main #proposed-profile table{display:table}table.fates thead{display:none}table.fates,table.fates tbody,table.fates tr,table.fates td{display:block}table.fates td{border:0;padding:4px 0}table.fates tr{padding:8px 0;border-bottom:1px solid var(--border)}table.fates select{width:100%}}
.importmap th{text-align:left;vertical-align:top}.importmap select{max-width:100%}.importwords{display:grid;gap:6px;margin-top:8px}.importword{display:flex;flex-wrap:wrap;gap:8px;align-items:center}.importword select{width:auto;flex:1;min-width:0}.importword.unmatched select{border-color:var(--attention,var(--control-border))}
@media (max-width:640px){main .tablewrap table.importmap{white-space:normal}table.importmap thead{display:none}table.importmap,table.importmap tbody,table.importmap tr,table.importmap th,table.importmap td{display:block}table.importmap th,table.importmap td{border:0;padding:4px 0}table.importmap tr{padding:8px 0;border-bottom:1px solid var(--border)}table.importmap td>select{width:100%}}

/* ---- avatars: people round, agents hexagons, services square */
.av{display:inline-grid;place-items:center;width:24px;height:24px;border-radius:50%;font-size:12px;line-height:16px;
font-weight:600;color:#FFFFFF;flex:none;vertical-align:middle;overflow:hidden}
.av.l{width:32px;height:32px}
.av.agent{border-radius:0;clip-path:polygon(25% 3%,75% 3%,100% 50%,75% 97%,25% 97%,0 50%)}
.av.service,.av.automation{border-radius:var(--radius-sm);background:var(--ki-automation)!important;color:var(--ki-fg)}
.av.empty{background:transparent!important;border:2px dashed var(--border-bold);color:var(--subtlest)}
.who{display:inline-flex;align-items:center;gap:8px;vertical-align:middle}

/* ---- badges (labels for kinds and versions) */
.badge{display:inline-block;font-size:12px;line-height:16px;padding:0 4px;border-radius:var(--radius-sm);background:var(--neutral);
color:var(--fg);vertical-align:middle;white-space:nowrap;border:0}
.badge.agent,.badge.proposed,.badge.rt-prompt{background:var(--discovery-bg);color:var(--discovery-fg)}
.badge.person,.badge.signed,.badge.active{background:var(--success-bg);color:var(--success-fg)}
.badge.service,.badge.automation,.badge.rt-python,.badge.rt-external{background:var(--service-bg);color:var(--service)}
.badge.rt-external{background:var(--neutral);color:var(--subtle)}
.badge.urgent,.badge.overdue{background:var(--danger);color:var(--danger-on);font-weight:700}
.badge.due{background:var(--neutral);color:var(--subtle)}
.tile.urgent{box-shadow:inset 3px 0 0 var(--danger)}
/* ---- lozenges: .loz + default|inprogress|success|removed|moved|new, add .bold for the solid look */
.loz,.flag,.risk-low,.risk-medium,.risk-high,.flag-normal,.flag-abnormal,.flag-critical{display:inline-block;max-width:100%;
overflow:hidden;text-overflow:ellipsis;white-space:nowrap;vertical-align:middle;padding:0 4px;border:0;border-radius:var(--radius-sm);
font-size:12px;line-height:16px;font-weight:700;text-transform:uppercase;background:var(--loz-default-bg);color:var(--loz-default-fg)}
.loz.inprogress,.loz.prog{background:var(--loz-inprogress-bg);color:var(--loz-inprogress-fg)}
.loz.words{white-space:normal;max-width:none;overflow:visible}
.loz.success,.loz.done{background:var(--loz-success-bg);color:var(--loz-success-fg)}
.loz.removed,.loz.bad{background:var(--loz-removed-bg);color:var(--loz-removed-fg)}
.loz.moved,.loz.wait{background:var(--loz-moved-bg);color:var(--loz-moved-fg)}
.loz.new{background:var(--loz-new-bg);color:var(--loz-new-fg)}
.loz.bold,.loz.bold.default{background:var(--lozb-default-bg);color:var(--lozb-default-fg)}
.loz.bold.inprogress,.loz.bold.prog{background:var(--lozb-inprogress-bg);color:var(--lozb-inprogress-fg)}
.loz.bold.success,.loz.bold.done{background:var(--lozb-success-bg);color:var(--lozb-success-fg)}
.loz.bold.removed,.loz.bold.bad{background:var(--lozb-removed-bg);color:var(--lozb-removed-fg)}
.loz.bold.moved,.loz.bold.wait{background:var(--lozb-moved-bg);color:var(--lozb-moved-fg)}
.loz.bold.new{background:var(--lozb-new-bg);color:var(--lozb-new-fg)}
/* risk and flags: the word is always printed, colour only repeats it */
.risk-low{background:var(--loz-default-bg);color:var(--loz-default-fg)}
.risk-medium{background:var(--loz-moved-bg);color:var(--loz-moved-fg)}
.risk-high{background:var(--lozb-removed-bg);color:var(--lozb-removed-fg)}
.flag-normal{background:var(--loz-default-bg);color:var(--loz-default-fg)}
.flag-abnormal{background:var(--loz-removed-bg);color:var(--loz-removed-fg);box-shadow:inset 0 0 0 1px var(--danger)}
.flag-critical{background:var(--danger);color:var(--danger-on)}

.ki{display:inline-grid;place-items:center;width:16px;height:16px;border-radius:var(--radius-sm);font-size:12px;line-height:16px;
font-weight:700;color:var(--ki-fg);flex:none;vertical-align:middle}
.ki.task{background:var(--ki-task)}.ki.gate{background:var(--ki-gate)}.ki.notice{background:var(--ki-notice)}
.ki.hold{background:var(--ki-hold)}.ki.automation{background:var(--ki-automation)}
/* waiting: an outlined square, in the text's own colour, so it shows on any surface and differs in shape, not only in colour */
.ki.wait{background:transparent;color:var(--fg);box-shadow:inset 0 0 0 2px var(--fg)}
.key{font-size:12px;line-height:16px;color:var(--subtle);font-weight:600;white-space:nowrap}

/* ---- section messages: .flash success|error|info|warning (role=status), .section-msg ..., and the older .ok/.error/.warn */
.flash,.section-msg,.error,.ok,.warn{position:relative;padding:16px 16px 16px 48px;border-radius:var(--radius-md);margin:0 0 16px;
background:var(--info-bg);color:var(--fg)}
.flash::before,.section-msg::before,.error::before,.ok::before,.warn::before{position:absolute;left:16px;top:16px;
width:20px;height:20px;border-radius:50%;display:grid;place-items:center;font:700 12px/20px var(--font-sans);
content:"i";content:"i" / "";background:var(--info-icon);color:var(--surface)}
.flash.success,.section-msg.success,.ok{background:var(--success-bg)}
.flash.success::before,.section-msg.success::before,.ok::before{content:"\2713";content:"\2713" / "";background:var(--success-icon)}
.flash.error,.section-msg.error,.error{background:var(--danger-bg)}
.flash.error::before,.section-msg.error::before,.error::before{content:"!";content:"!" / "";background:var(--danger-icon)}
.section-msg.warning,.flash.warning,.warn{background:var(--warning-bg)}
.section-msg.warning::before,.flash.warning::before,.warn::before{content:"!";content:"!" / "";background:var(--warning-icon);
border-radius:0;clip-path:polygon(50% 0,100% 100%,0 100%);padding-top:4px}
.flash>:first-child,.section-msg>:first-child,.error>:first-child,.ok>:first-child,.warn>:first-child{margin-top:0}
.flash>:last-child,.section-msg>:last-child,.error>:last-child,.ok>:last-child,.warn>:last-child{margin-bottom:0}
.flash h2,.flash h3,.section-msg h2,.section-msg h3{margin:0 0 8px;font-size:14px;line-height:20px}
.flash ul,.section-msg ul,.error ul{margin:4px 0;padding-left:16px}
.unread-held button{height:auto;min-height:32px;padding-block:6px;white-space:normal;text-align:left}.unread-held li,.unread-keys{overflow-wrap:anywhere}
/* ---- a restriction: what is withheld at the subject's request, and the emergency override */
details.break-glass{margin-top:8px}details.break-glass>summary{cursor:pointer;font-weight:600;color:var(--link)}
.break-glass-form{margin-top:8px;max-width:560px}.break-glass-form textarea{width:100%;box-sizing:border-box}
.withheld-panel{border-left:4px solid var(--warning-icon)}tr.withheld td{color:var(--muted)}
.note{font-size:14px;color:var(--danger-fg)}
nav.tabs{display:flex;flex-wrap:wrap;gap:4px;border-bottom:2px solid var(--border);margin:0 0 16px}nav.tabs a{padding:6px 10px;color:var(--subtle);text-decoration:none;margin-bottom:-2px;border-bottom:2px solid transparent}nav.tabs a:hover{color:var(--fg)}nav.tabs a[aria-current]{color:var(--selected-fg);border-bottom-color:currentColor;font-weight:600}nav.tabs .tab-new::before{content:"+ "}.view-acts{margin-top:16px;align-items:center}.q-save{margin-top:16px}.issue-side h2{font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--subtle);margin:16px 0 4px}.sign{font-size:14px}

/* ---- tables (wrap wide ones in <div class="tablewrap">) */
.tablewrap{--cover:var(--bg);overflow-x:auto;position:relative;max-width:100%;margin:0 0 16px;scrollbar-width:thin;
/* a table wider than its box shows a shadow on the edge that has more (CSS only, none when it all fits): the covers
   scroll with the content (local) and hide the shadows (scroll) at the ends */
background:linear-gradient(to right,var(--cover) 30%,transparent) left center/40px 100% no-repeat local,
linear-gradient(to left,var(--cover) 30%,transparent) right center/40px 100% no-repeat local,
radial-gradient(farthest-side at 0 50%,rgba(0,0,0,.35),transparent) left center/12px 100% no-repeat scroll,
radial-gradient(farthest-side at 100% 50%,rgba(0,0,0,.35),transparent) right center/12px 100% no-repeat scroll}
.card .tablewrap,.dash-cell .tablewrap,.details .tablewrap,.dz-w .tablewrap{--cover:var(--raised)}
.tablewrap::-webkit-scrollbar{height:8px}.tablewrap::-webkit-scrollbar-thumb{background:var(--control-border);border-radius:var(--radius-sm)}
@media print{.tablewrap{background:none;overflow:visible}}
.obsolete-mark{display:none}
@media print{.obsolete-mark{display:block;position:fixed;top:38%;left:0;right:0;text-align:center;font-size:9rem;font-weight:700;letter-spacing:.2em;color:rgba(190,0,0,.28);transform:rotate(-24deg);pointer-events:none;z-index:9999}}
.tablewrap>table{margin:0}
table{width:100%;border-collapse:collapse;border:0;background:transparent;margin:0 0 16px}
th,td{text-align:left;padding:8px;vertical-align:top}
th{font-size:12px;line-height:16px;color:var(--subtle);font-weight:600;border-bottom:2px solid var(--border);vertical-align:bottom}
tbody tr:hover>td,table tr:hover>td{background:var(--neutral)}
.contents tbody th[scope=row]{vertical-align:top;border-bottom:0;font-size:14px;line-height:20px}.contents th.num{text-align:right}
table.kv{width:auto;min-width:50%;margin:0}
.prose{max-width:760px;font-size:16px;line-height:1.6;margin:16px 0}
.prose h2,.prose h3,.prose h4,.prose h5{margin:24px 0 8px;line-height:1.3;scroll-margin-top:64px}
/* three heading steps on the six sizes: h3 16, h4 14 and h5 14 (quieter, lighter, in the secondary colour) */
.prose h2{font-size:20px;font-weight:700}.prose h3{font-size:16px;font-weight:700}.prose h4{font-size:14px;font-weight:700}
.prose h5{font-size:14px;font-weight:500;color:var(--subtle)}
.prose p,.prose ul,.prose ol,.prose blockquote,.prose pre{margin:0 0 12px}
.prose ul,.prose ol{padding-left:24px}
.prose blockquote{border-left:3px solid var(--border-bold);padding:2px 0 2px 12px;color:var(--subtle)}
.prose pre{background:var(--sunken);border-radius:var(--radius);padding:8px 12px;overflow-x:auto;font-size:13px}
.prose code{background:var(--sunken);border-radius:var(--radius-sm);padding:0 3px;font-size:.9em}
.prose pre code{background:none;padding:0}
.prose hr{border:0;border-top:1px solid var(--border);margin:20px 0}
.prose table{margin:0 0 12px}
/* a page's tables: words wrap between words (a cell is as wide as its longest word needs), and one word wider than a cell (an
   address) breaks only there; padding is tight so more columns show */
.prose th,.prose td{padding:6px;overflow-wrap:break-word;word-break:normal;hyphens:manual;max-width:32em}
/* a cell that is one key, id or date (tok) stays on one line; a cell that is a web address (url) breaks anywhere, so it
   gives the room it does not need to the cells beside it */
.prose td.tok{white-space:nowrap}
.prose td.url{overflow-wrap:anywhere;max-width:20em}
.table-hint{margin:-10px 0 12px;font-size:12px;color:var(--subtle)}
.page-body.wide{max-width:none}
.page-body.wide .prose{max-width:none}
.page-body.wide .prose>:not(.tablewrap){max-width:760px}
a.mention{text-decoration:underline;text-decoration-style:dotted;text-underline-offset:3px}
.mention.missing{color:var(--danger-fg);text-decoration:underline dashed;text-underline-offset:3px;}
h2.prose-label{font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--subtle);margin:20px 0 0}
details.editor{margin:8px 0 16px}details.editor>summary{list-style:none;display:inline-block}
details.editor>summary::-webkit-details-marker{display:none}details.editor[open]>summary{margin-bottom:8px}
/* formatted-text editor: a toolbar over an editable page; the Markdown text box under it is the form's value */
.md-field{display:block;margin:12px 0 0}
.md-label{display:block;font-size:12px;line-height:16px;font-weight:600;color:var(--subtle);margin-bottom:4px}
.md-editor{border:2px solid var(--border-input,var(--border));border-radius:var(--radius);background:var(--bg-input,var(--bg))}
.md-editor:focus-within{border-color:var(--brand)}
.md-bar{display:flex;flex-wrap:wrap;align-items:center;gap:2px;padding:4px;border-bottom:1px solid var(--border);
background:var(--surface-sunken,var(--neutral));position:sticky;top:56px;z-index:5}
.md-bar select.md-style{width:auto;margin:0;height:32px;padding:0 8px}
.md-btn,.md-mode{background:transparent;color:var(--fg);border:0;min-width:32px;height:32px;padding:0 8px;border-radius:var(--radius-md);
font-weight:600;font-size:13px}
.md-btn:hover,.md-mode:hover{background:var(--neutral-hover)}
.md-btn[aria-pressed=true],.md-mode[aria-pressed=true]{background:var(--selected,var(--neutral));color:var(--brand)}
.md-btn:disabled{opacity:.4;cursor:not-allowed}
.md-btn[data-act=I]{font-style:italic}.md-btn[data-act=S]{text-decoration:line-through}
.md-sep{width:1px;height:20px;background:var(--border);margin:0 4px}.md-grow{flex:1}
.md-ask{display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding:8px;border-bottom:1px solid var(--border)}
.md-ask[hidden]{display:none}.md-ask-label{font-size:12px;color:var(--subtle)}.md-ask-in{flex:1;min-width:12em;margin:0}
.md-ask-hint{flex-basis:100%;font-size:12px;color:var(--danger-fg)}.md-ask-hint:empty{display:none}
.md-surface{min-height:16em;max-height:70vh;overflow:auto;padding:8px 12px;outline:none}
.md-surface .mention{cursor:default;user-select:all;border-radius:var(--radius-sm);padding:0 2px;background:var(--neutral);color:var(--brand)}
.md-surface table{border-collapse:collapse}.md-surface td,.md-surface th{border:1px solid var(--border);padding:4px 8px;min-width:4em}
.md-surface.md-invalid{box-shadow:inset 0 0 0 2px var(--danger-fg)}
.md-editor textarea.md-source{border:0;border-radius:0;margin:0;width:100%;display:block}
textarea.markdown{font-family:var(--font-mono);font-size:13px;min-height:16em}
/* a page (layout = "page"): one bar of what it is and what can be done, then its text, read or edited in place */
.page-bar{display:flex;flex-direction:column;gap:8px;padding:0 0 12px;margin:0 0 16px;border-bottom:1px solid var(--border)}
.page-meta{display:flex;flex-wrap:wrap;align-items:center;gap:4px 16px;font-size:12px;line-height:20px;color:var(--subtle)}
.page-meta .k{font-weight:600;margin-right:2px}.page-meta a.meta-item{color:var(--subtle)}
.page-meta ul,.page-meta p{display:inline;padding:0;margin:0;list-style:none}.page-meta li{display:inline}
.page-meta li+li::before{content:", "}
.page-controls{display:flex;flex-wrap:wrap;align-items:center;gap:8px}.page-controls .grow{flex:1}
.page-controls nav.tabs{margin:0;border-bottom:0}.page-controls form.inline{margin:0}
.page-body{max-width:780px}
.lozenge.editing-flag{display:inline-flex;align-items:center;gap:5px;flex:none;margin-right:6px;padding:1px 8px 1px 6px;
border:1px solid var(--brand);border-radius:999px;background:var(--loz-inprogress-bg);color:var(--loz-inprogress-fg);
font-size:12px;line-height:16px;font-weight:700;user-select:none;-webkit-user-select:none}
.lozenge.editing-flag::before{content:"";width:6px;height:6px;border-radius:50%;background:var(--brand);flex:none}
details.menu-pop{position:relative}details.menu-pop>summary{list-style:none}
details.menu-pop>summary::-webkit-details-marker{display:none}
details.menu-pop>ul{position:absolute;right:0;top:calc(100% + 4px);z-index:20;min-width:240px;max-height:60vh;overflow:auto;
margin:0;padding:8px 12px;background:var(--raised);border-radius:var(--radius);box-shadow:var(--shadow-overlay,var(--shadow-raised))}
.page-edit{max-width:780px}
.page-edit .page-bar{position:sticky;top:56px;z-index:7;background:var(--bg);padding-top:8px}
.page-title-field label{display:block;font-size:12px;color:var(--subtle)}
.page-title-field input{font-size:24px;line-height:32px;font-weight:500;height:auto;padding:4px 8px;margin-top:2px}
.page-details{margin:8px 0}.page-details>summary{cursor:pointer;color:var(--subtle);font-size:13px}
.page-details-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:0 16px}
.page-text .md-label{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.page-text .md-editor{border:0;background:transparent}
.page-text .md-bar{top:var(--page-bar-bottom,150px);border:1px solid var(--border);border-radius:var(--radius)}
.page-text .md-surface{max-height:none;min-height:60vh;padding:16px 0}
.page-text .md-help{display:block;margin-top:8px}
/* a board: a card is dragged to a column it may move to, or moved with its Move to… list (a plain form) */
.tile.movable{padding:0;-webkit-touch-callout:none}.tile.movable[draggable=true]{cursor:grab}
.tile.movable .tile-link{display:block;padding:12px 12px 4px;color:inherit}
.tile.movable .tile-link:hover{text-decoration:none}
.tile.movable[draggable=true] .tile-link,.tile[draggable=true]:not(.movable){padding-right:28px}  /* the grip is at the top right: a long title wraps clear of it */
.tile .move-to{display:flex;gap:4px;padding:4px 12px 12px;margin:0}
.tile .move-to select{flex:1;min-width:0;width:auto;margin:0;height:32px;font-size:12px}
.tile .move-to button{flex:none;font-size:12px;padding:0 10px}
.tile.dragging{opacity:.5}.tile.pending{opacity:.6;pointer-events:none;outline:2px dashed var(--border);outline-offset:-2px}
.board .col{transition:opacity .1s}
.board .col.drop-ok{outline:2px dashed var(--brand);outline-offset:-2px}
.board .col.drop-over{background:var(--selected-bg);outline-style:solid}
.board .col.drop-no{opacity:.45;cursor:no-drop}
.drag-ghost{position:fixed;z-index:100;pointer-events:none;margin:0;opacity:.9;box-shadow:var(--shadow-overlay);transform:rotate(2deg)}
.touch-dragging,.touch-dragging *{user-select:none;-webkit-user-select:none}
@media (prefers-reduced-motion:reduce){.board .col{transition:none}.drag-ghost{transform:none}}
/* a list or board in manual order: a row is dragged to a place (a section of a list, or the column of a card) */
[data-ranked] [data-place][draggable=true]{cursor:grab}
/* the grip: two columns of dots at a card's top right, on a row's left, so dragging is seen before it is tried */
.tile[draggable=true],[data-ranked] .rank-row[draggable=true]{position:relative}
.tile[draggable=true]::before,[data-ranked] .rank-row[draggable=true]::before{content:"";position:absolute;right:6px;top:8px;width:10px;height:16px;pointer-events:none;background:radial-gradient(circle,var(--subtle) 1.4px,transparent 1.8px) 0 0/5px 6px}
[data-ranked] .rank-row[draggable=true]{padding-left:20px}[data-ranked] .rank-row[draggable=true]::before{right:auto;left:5px;top:50%;margin-top:-8px}
.issue-side ul.followers{margin:0;padding:0}.issue-side ul.followers li{margin:0 0 2px}
.rank-sec{margin:0 0 16px}.rank-h{font-size:14px;margin:12px 0 4px}
.rank-items:empty{min-height:34px;border:1px dashed var(--border);border-radius:var(--radius)}
.rank-items:empty::before{content:"Drop a row here";display:block;padding:6px 8px;color:var(--subtle);font-size:12px}
[data-ranked] .rank-row.dragging{opacity:.5}
[data-ranked] .rank-row.pending{opacity:.6;pointer-events:none}
[data-ranked] .place-before{box-shadow:0 -2px 0 0 var(--brand)}
[data-ranked] .place-after{box-shadow:0 2px 0 0 var(--brand)}
[data-ranked] [data-slot].drop-over{background:var(--selected-bg)}
/* a form in a dialog over the page (Create, and a move that asks for fields) */
dialog.form-modal{width:min(720px,calc(100vw - 32px));max-height:calc(100vh - 64px);padding:0;border:0;border-radius:var(--radius);
background:var(--raised);color:var(--fg);box-shadow:var(--shadow-overlay,var(--shadow-raised))}
dialog.form-modal::backdrop{background:var(--backdrop)}
dialog.form-modal .fm-head{display:flex;align-items:center;gap:8px;padding:20px 24px 8px}
dialog.form-modal .fm-head h2{margin:0;font-size:20px;flex:1}
dialog.form-modal .fm-body{padding:0 24px;overflow:auto;max-height:calc(100vh - 200px)}
dialog.form-modal .fm-body:not(:has(form)){padding-bottom:24px}   /* a form ends in a bar of buttons with room of its own; a list to choose from does not */
dialog.form-modal .fm-body form.card{box-shadow:none;padding:0;background:transparent}
dialog.form-modal .fm-close{background:transparent;border:0;color:var(--fg);font-size:20px;min-width:32px;height:32px}
dialog.form-modal .fm-close:hover{background:var(--neutral-hover)}
dialog.form-modal .fm-close:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
/* a list to choose from: what to create, what work to start */
ul.pick{list-style:none;margin:8px 0;padding:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(min(320px,100%),1fr));gap:8px}
ul.pick a{display:flex;flex-direction:column;gap:2px;padding:8px 12px;border-radius:var(--radius-md);border:1px solid var(--border);color:var(--fg);text-decoration:none}
ul.pick a:hover,ul.pick a:focus-visible{background:var(--neutral);border-color:var(--brand)}
ul.pick .muted{font-size:12px}
header.top .btn.quick{background:var(--neutral);border:0;color:var(--fg);margin-right:4px;white-space:nowrap}
header.top .btn.quick:hover{background:var(--neutral-hover);color:var(--fg)}
header.top .btn.subtle{margin-right:4px;white-space:nowrap}
@media (max-width:1100px){header.top .btn.quick{display:none}}
ul.tree{list-style:none;padding:0;margin:0}
ul.tree li{padding:4px 0 4px calc(var(--depth,0) * 20px);border-bottom:1px solid var(--border)}
ul.tree li::before{content:"";display:inline-block;width:6px;height:6px;margin-right:8px;border-radius:1px;
  background:var(--border-bold);vertical-align:middle}
/* a tree with columns: each row's name takes the room, its columns line up on the right, named once above them. A name is
   never squeezed under 12rem: where the columns leave it less, every row is as wide as the widest needs, and the box scrolls */
.tree-wrap{container-type:inline-size;margin:0}ul.tree.cols{min-width:min-content}
ul.tree.cols li{display:flex;align-items:center;gap:8px}ul.tree.cols li::before{flex:none;margin-right:0}
ul.tree.cols li>a{flex:1 1 auto;min-width:12rem}ul.tree.cols li>.key{flex:none}
ul.tree.cols .tree-c{flex:none;width:9rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--subtle)}
ul.tree.cols li.tree-head{font-size:12px;font-weight:600;color:var(--subtle)}ul.tree.cols li.tree-head::before{visibility:hidden}
ul.tree.cols li.tree-head>span:first-of-type{flex:1 1 auto}ul.tree.cols .tree-cs{display:contents}
/* a narrow box (a phone, or a widget on part of a view's grid): the name keeps the row's width to itself, its columns stack
   beneath it with their names said, never beside it, and each level is set in less, so a deep name has room too */
@container (max-width:640px){ul.tree.cols{min-width:0}ul.tree.cols li{flex-wrap:wrap;padding-left:calc(var(--depth,0) * 12px)}
  ul.tree.cols li.tree-head{display:none}
  ul.tree.cols li>a{flex:1 1 0;min-width:8rem;overflow-wrap:anywhere}
  ul.tree.cols .tree-cs{display:flex;flex:1 1 100%;flex-wrap:wrap;gap:0 12px;min-width:0;padding-left:14px;font-size:13px}
  ul.tree.cols .tree-c{flex:0 1 auto;width:auto;max-width:100%}
  ul.tree.cols .tree-c.none{display:none}
  ul.tree.cols .tree-c>.vh{position:static;width:auto;height:auto;clip:auto;overflow:visible}}
ul.toc li.l2{padding-left:12px}ul.toc li.l3,ul.toc li.l4{padding-left:24px}
.back-progress{display:inline-flex;gap:6px;align-items:center;color:var(--subtle);font-size:13px;margin-left:8px}
.back-progress progress{width:80px;height:6px}
table.kv th{width:1%;white-space:nowrap;padding:4px 12px 4px 0;border:0;vertical-align:top;font-size:14px;line-height:20px;
font-weight:400;color:var(--subtlest)}
table.kv td{padding:4px 12px 4px 0;color:var(--fg);font-weight:500;overflow-wrap:anywhere;min-width:0}
table.kv tr:hover>td{background:transparent}
/* on a narrow screen a label is a line of its own over its value (a long label no longer takes the width the value needs, and a
   value breaks between words, only a string with none breaks inside it) */
@media (max-width:640px){
  table.kv,table.kv>tbody,table.kv>tbody>tr,table.kv>tbody>tr>th,table.kv>tbody>tr>td{display:block;width:auto;min-width:0;max-width:100%}
  table.kv:has(tr.kv-wide){width:auto}
  table.kv>tbody>tr{padding:0 0 8px}
  table.kv>tbody>tr>th{white-space:normal;padding:4px 0 0}
  table.kv>tbody>tr>td{padding:0;overflow-wrap:break-word}
  table.kv>tbody>tr.kv-wide>td{padding:0 0 4px}
}
/* a table field in the details: its label, then its rows across the whole column (the box adds no width to the cell, so a
   wide table scrolls inside its box and never pushes the side panel); short columns stay as narrow as their words */
table.kv:has(tr.kv-wide){width:100%}
table.kv tr.kv-wide th{padding-bottom:0}
table.kv tr.kv-wide td{padding:4px 0 8px}
table.kv tr.kv-wide .tablewrap,table.kv tr.draft-change td>pre{width:0;min-width:100%;margin:0}
table.kv:has(tr.draft-change pre){width:100%}
table.kv:has(tr.kv-wide)>tbody>tr:not(.kv-wide)>td{width:99%}
table.kv table.rows{border:1px solid var(--border);border-radius:var(--radius)}
table.kv table.rows th{padding:6px 8px;background:var(--sunken);border-bottom:1px solid var(--border)}
table.kv table.rows td{padding:6px 8px;font-weight:400;border-top:1px solid var(--border);white-space:normal}
.page-meta table.rows td.col-short,table.kv table.rows td.col-short{white-space:nowrap}
/* a word that fits its cell stays whole (a cell breaks a word only when the word is longer than the cell); a long column
   keeps a least width and shares what is left with the others by what each holds, so an empty one takes none; a web
   address has no spaces to wrap at, so it may break anywhere. A page-layout record (its fields in .page-meta) shows its
   table fields there, so its cells take the same widths */
.page-meta table.rows td.col-mid,table.kv table.rows td.col-mid{min-width:6em;max-width:28em;overflow-wrap:break-word}
.page-meta table.rows td.col-long,table.kv table.rows td.col-long{min-width:16em;max-width:28em;overflow-wrap:break-word}
.page-meta table.rows td.url,table.kv table.rows td.url{min-width:12em;word-break:break-all}
.page-meta table.rows td.tok,table.kv table.rows td.tok{white-space:nowrap;overflow-wrap:normal}
/* a phone: a table field's rows stack as the parts table's do (a card a row, each cell under its column's name), so a long
   text column has the whole width instead of a sliver of a table that scrolls sideways */
@media (max-width:640px){table.kv table.rows,table.kv table.rows tbody{display:block}table.kv table.rows thead{display:none}
  table.kv table.rows tr{display:block;padding:6px 8px;border-top:1px solid var(--border)}table.kv table.rows tr:first-child{border-top:0}
  table.kv table.rows td{display:block;border:0;padding:2px 0;min-width:0;width:auto;white-space:normal;overflow-wrap:anywhere}
  table.kv table.rows td::before{content:attr(data-label);display:block;font-size:12px;line-height:16px;font-weight:600;color:var(--subtle)}
  table.kv table.rows td:empty{display:none}}

/* ---- cards, sections, subject file */
.card{background:var(--raised);border-radius:var(--radius);box-shadow:var(--shadow-raised);padding:16px;margin:0 0 16px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px 16px}
.section{margin:24px 0}.section>h2{margin-top:0}
.subject-banner{display:flex;flex-wrap:wrap;align-items:center;gap:8px 24px;padding:16px;margin:0 0 16px;
background:var(--raised);border-radius:var(--radius);box-shadow:var(--shadow-raised)}
.subject-banner .name{font-size:20px;line-height:24px;font-weight:600;margin:0;color:var(--fg)}
.subject-banner .facts{display:flex;flex-wrap:wrap;gap:4px 16px;margin:0;padding:0;list-style:none}
.subject-banner .facts>*{display:inline-flex;gap:4px;align-items:baseline;margin:0}
.subject-banner .facts dt,.subject-banner .facts .lbl,.subject-banner .facts .label{color:var(--subtlest);font-size:12px;
line-height:16px;font-weight:400;margin:0}
.subject-banner .facts dd{margin:0;color:var(--fg);font-weight:500}
.alert-banner{display:flex;align-items:flex-start;gap:8px;padding:12px 16px;margin:0 0 16px;border-radius:var(--radius);
background:var(--danger);color:var(--danger-on);font-weight:700}
.alert-banner::before{content:"!";content:"!" / "";flex:none;display:grid;place-items:center;width:20px;height:20px;
border-radius:var(--radius);background:var(--danger-on);color:var(--danger);font-weight:700}
.alert-banner a{color:inherit;text-decoration:underline}
details.peek{display:inline}details.peek>summary{display:inline-block;list-style:none;cursor:pointer;margin-left:6px;
padding:0 4px;border-radius:var(--radius);color:var(--subtlest);font-size:12px}
details.peek>summary::-webkit-details-marker{display:none}
details.peek>summary::before{content:"\25B8"}details.peek[open]>summary::before{content:"\25BE"}
details.peek>summary:hover{background:var(--neutral-hover);color:var(--fg)}
details.peek[open]>:not(summary){display:block;margin:8px 0 4px;padding:8px 12px;border-left:2px solid var(--border);
font-weight:400;white-space:normal}
.owner-rail a{display:flex;align-items:center;gap:8px}
.owner-rail .count{margin-left:auto;font-size:12px;line-height:16px;background:var(--neutral);color:var(--fg);border-radius:8px;
padding:0 8px;min-width:24px;text-align:center}
.part-of{margin:0 0 12px;color:var(--subtle)}.part-of a{font-weight:600}
.subject-banner h1.name{margin:0}
.subject-banner+.alert-banner{margin-top:-8px}
.empty:not(.av){padding:24px;text-align:center;color:var(--subtlest)}
.empty-state{padding:12px 16px;text-align:left;color:var(--subtlest);border:2px dashed var(--border);border-radius:var(--radius)}

/* ---- forms */
label{display:block;margin:12px 0 0;font-weight:600;font-size:12px;line-height:16px;color:var(--subtle)}
label small,.field>small.help{display:block;font-weight:400;font-size:12px;line-height:16px;color:var(--subtlest);margin-top:4px}
/* a control with help: the label holds the words and the control, the help sits below it (aria-describedby) */
.field{margin:12px 0 0;min-width:0}.field>label{margin-top:0}
form.stack>.field,form.card:not(.grid)>.field,details>form:not(.inline)>.field,form.grid>.field{margin:0}
.field[hidden]{display:none}
textarea.mono{font-family:var(--font-mono);font-size:12px}
input,select,textarea{display:block;width:100%;min-height:32px;margin-top:4px;padding:4px 8px;border:2px solid var(--input-border);
border-radius:var(--radius-md);background:var(--input-bg);color:var(--fg);font:inherit;font-size:14px;line-height:20px;font-weight:400}
input:hover,select:hover,textarea:hover{background:var(--input-hover)}
input:focus,select:focus,textarea:focus{background:var(--input-hover);border-color:var(--focus);box-shadow:inset 0 0 0 1px var(--focus)}
/* the border is the focus ring for text controls; a transparent outline keeps it visible in forced-colours mode */
input:not([type=checkbox]):not([type=radio]):focus-visible,select:focus-visible,textarea:focus-visible{outline:2px solid transparent}
input:disabled,select:disabled,textarea:disabled{background:var(--disabled-bg);color:var(--disabled-fg);cursor:not-allowed;border-style:dashed}
/* a type's preview (type_preview.py): its controls are disabled but there to be read, so nothing in it is dimmed */
.preview-form :is(input,select,textarea):disabled{background:var(--input-bg);color:var(--fg);opacity:1;cursor:default}
.preview-form input[type=file]::file-selector-button{color:var(--subtle)}
input[aria-invalid=true],select[aria-invalid=true],textarea[aria-invalid=true]{border-color:var(--danger)}
input[type=checkbox],input[type=radio]{display:inline-block;width:16px;height:16px;min-height:0;margin:0 8px 0 0;padding:0;
vertical-align:middle;accent-color:var(--brand);box-shadow:none}
input[type=hidden]{display:none}
label.radio{font-weight:400;color:var(--fg);display:inline-flex;align-items:center;margin:4px 16px 4px 0;font-size:14px;line-height:20px}
textarea.code{font:13px/20px var(--font-mono)}
fieldset.choices{border:0;margin:12px 0 0;padding:0;min-width:0}
fieldset.slot-picker{border:0;margin:12px 0 0;padding:0;min-width:0}
fieldset.bk-pick{border:0;margin:12px 0 0;padding:0;min-width:0}
fieldset.bk-pick>legend{padding:0;font-size:12px;line-height:16px;font-weight:600;color:var(--subtle)}
fieldset.bk-pick .filters{align-items:flex-end}fieldset.bk-pick select{max-width:100%}
fieldset.grid{display:block;border:0;margin:12px 0 0;padding:0;min-width:0}
fieldset.grid>legend{padding:0;margin:0 0 4px;font-size:12px;line-height:16px;font-weight:600;color:var(--subtle)}
fieldset.grid td{padding:2px 4px}fieldset.grid input,fieldset.grid select{width:100%;min-width:6em;margin:0}
fieldset.grid .picker{min-width:11em;margin:0}
fieldset.grid input[type=checkbox]{width:auto;min-width:0;margin:0 4px}
fieldset.grid td.grid-label{padding:2px 12px 2px 4px;vertical-align:middle;white-space:normal;max-width:36em}
fieldset.grid td.grid-label:first-child{white-space:nowrap}
/* no row yet: what it is for, in place of a head over nothing. Without the script the row to fill in is there instead */
.grid-none{display:none;margin:4px 0;font-size:14px;line-height:20px;color:var(--subtle)}
label:has(.picker)~small .by-ctrl{display:none}   /* several are picked one by one, not with a key held down */
@media (scripting:enabled){[data-grid-new],.no-script{display:none!important}[data-grid].none>.tablewrap{display:none}
[data-grid].none>.grid-none{display:block}}
fieldset.grid>small.help{display:block;font-size:12px;line-height:16px;color:var(--subtlest);margin-top:4px}
/* a choice or a date is as wide as what it shows; the room left goes to the cells words are typed in */
@media (min-width:641px){fieldset.grid td:has(>select,>input[type=date],>input[type=datetime-local]){width:1px}
fieldset.grid td>:is(select,input[type=date],input[type=datetime-local]){width:auto;min-width:100%}}
table.rows td.num,table.rows th.num{text-align:right;font-variant-numeric:tabular-nums}
.unit{color:var(--subtle);margin-left:4px}
.with-unit{display:flex;align-items:center;gap:4px}.with-unit input{flex:1 1 auto;min-width:0}.with-unit .unit{margin-left:0;flex:none}
fieldset.slot-picker>legend{padding:0;margin:0 0 4px;font-size:12px;line-height:16px;font-weight:600;color:var(--subtle)}
.slot-filters{display:flex;flex-wrap:wrap;gap:0 12px}.slot-filters label{flex:1 1 160px;margin-top:0}
/* a screen's tabs: every part stays in the form (a required field is never hidden); the tab links jump to a part */
fieldset.tabpanel{border:0;border-top:1px solid var(--border);margin:16px 0 0;padding:8px 0 0;min-width:0;scroll-margin-top:64px}
fieldset.tabpanel:first-of-type{border-top:0;margin-top:0}
fieldset.tabpanel>legend{font-size:14px;line-height:20px;font-weight:600;color:var(--fg);padding:0 8px 0 0}
fieldset.tabpanel:target>legend{color:var(--selected-fg)}
fieldset.preview-form{border:1px dashed var(--border-bold);box-shadow:none;min-width:0}
.preview-form>.req-note{margin:0 0 12px}
.preview-form>legend{padding:0 8px;font-size:14px;line-height:20px;font-weight:600;color:var(--fg)}
.type-preview h4{margin:12px 0 0;font-size:14px;line-height:20px}
.loz.type-mark{white-space:normal;overflow-wrap:anywhere;text-transform:none}
details.type-keeps{margin:0 0 16px}
form.tabbed fieldset.tabpanel{border-top:0;margin-top:0;padding-top:0}
form.tabbed fieldset.tabpanel>legend{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}
form.tabbed nav.form-tabs a[aria-selected=true]{color:var(--selected-fg);border-bottom-color:currentColor;font-weight:600}
.tab-next{margin-top:12px}.filters .tab-next{margin-top:0}
.tree-pick-folded{display:none}html.nav-hidden .tree-pick{display:none}html.nav-hidden .tree-pick-folded{display:block}
table.kv th.group{padding-top:16px;font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--subtle)}
fieldset.choices legend{padding:0;margin:0 0 4px;font-size:12px;line-height:16px;font-weight:600;color:var(--subtle)}
fieldset.choices label{display:flex;align-items:center;margin:4px 0;font-weight:400;font-size:14px;line-height:20px;color:var(--fg)}
fieldset.choices.inline label{display:inline-flex;margin-right:16px}
/* a single choice is a row of option cards, several are chips: the native input stays (keyboard, screen
   readers, required, posting) but is hidden; the card around it shows the choice */
fieldset.options{display:flex;flex-wrap:wrap;gap:8px}
fieldset.options .role-wait-head{flex:0 0 100%;margin:8px 0 0}
fieldset.options>legend{width:100%;float:left}
input.opt-input{position:absolute;opacity:0;width:1px;height:1px;margin:0;pointer-events:none}
fieldset.options label.radio,label.radio:has(>input.opt-input){position:relative;display:inline-flex;flex-direction:column;
align-items:flex-start;justify-content:center;margin:0;padding:8px 14px;border:1px solid var(--border);border-radius:var(--radius-md);
background:var(--surface);cursor:pointer;font-weight:500;color:var(--fg);font-size:14px;line-height:20px}
label.radio:has(>input.opt-input):hover{background:var(--hover)}
label.radio:has(>input.opt-input:checked){border-color:var(--brand);box-shadow:inset 0 0 0 1px var(--brand);
background:var(--selected-bg);color:var(--selected-fg)}
label.radio:has(>input.opt-input:focus-visible){outline:2px solid var(--brand);outline-offset:2px}
label.radio:has(>input.opt-input:disabled){opacity:.6;cursor:not-allowed}
.preview-form label.radio:has(>input.opt-input:disabled){opacity:1;cursor:default}
.preview-form label.radio:has(>input.opt-input:disabled:not(:checked)):hover{background:var(--surface)}
label.radio>small{display:block;color:var(--subtle);font-weight:400;font-size:12px;line-height:16px}
label.radio:has(>input.opt-input:checked)>small{color:var(--subtle)}
fieldset.options.decide label.radio{min-width:160px}
fieldset.options.decide label.radio>b{font-weight:600}
/* a yes/no tick is a switch: the native checkbox, drawn as a track and knob */
label.switch-row{display:inline-flex;align-items:center;gap:8px;font-weight:400;cursor:pointer;align-self:flex-start}
input.switch{appearance:none;-webkit-appearance:none;position:relative;flex:none;width:32px;height:18px;margin:0;
border-radius:9px;background:var(--border-bold);cursor:pointer;transition:background .15s}
input.switch::after{content:"";position:absolute;top:2px;left:2px;width:14px;height:14px;border-radius:50%;
background:var(--surface);transition:transform .15s}
input.switch:checked{background:var(--brand)}
input.switch:checked::after{transform:translateX(14px)}
input.switch:focus-visible{outline:2px solid var(--brand);outline-offset:2px}
@media (prefers-reduced-motion:reduce){input.switch,input.switch::after{transition:none}}
/* stacked forms: the gap spaces fields and buttons, buttons sit at the start */
form.card:not(.grid),details>form:not(.inline),form.stack{display:flex;flex-direction:column;align-items:stretch;gap:12px}
form.card:not(.grid)>label,details>form:not(.inline)>label,form.stack>label,
form.card:not(.grid)>fieldset,details>form:not(.inline)>fieldset,form.stack>fieldset,
form.card:not(.grid)>p,details>form:not(.inline)>p,form.stack>p{margin:0}
form.card:not(.grid)>label.radio,details>form:not(.inline)>label.radio,form.stack>label.radio{align-self:flex-start}
form.card:not(.grid)>:is(button,.btn,.actions),details>form:not(.inline)>:is(button,.btn,.actions),form.stack>:is(button,.btn,.actions){align-self:flex-start}
form.grid>label{margin:0}form.grid>:is(button,.btn){align-self:end;justify-self:start}
form .actions,.form-actions{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
form.inline{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:0}
form.inline input:not([type=checkbox]):not([type=radio]),form.inline select{width:auto;flex:1;min-width:140px;margin:0}
form.inline label{margin:0}
/* connections (MCP): buttons in a row; the server table stacks into labelled rows on a phone */
.mcp-btns{display:flex;flex-wrap:wrap;gap:8px}
@media (max-width:640px){table.connections thead{display:none}table.connections tr{display:block;padding:8px 0;
border-bottom:1px solid var(--border)}table.connections td{display:block;border:0;padding:4px 8px;text-align:left;white-space:normal;overflow-wrap:anywhere}
table.connections td[data-label]:not(:first-child)::before{content:attr(data-label) ": ";font-weight:600;color:var(--subtle)}
table.connections code.url{word-break:break-all}}

/* ---- buttons: default (neutral), .primary, .subtle, .danger; .secondary is the default */
button,.btn{display:inline-flex;align-items:center;justify-content:center;gap:4px;height:32px;padding:0 12px;margin:0;
border:0;border-radius:var(--radius-md);background:var(--neutral);color:var(--subtle);font:inherit;font-size:14px;line-height:20px;
font-weight:500;cursor:pointer;text-decoration:none;white-space:nowrap;vertical-align:middle;max-width:100%}
button:hover,.btn:hover{background:var(--neutral-hover);color:var(--subtle);text-decoration:none}
button:active,.btn:active{background:var(--neutral-pressed)}
button.secondary,.btn.secondary{background:var(--neutral);color:var(--subtle)}
button.secondary:hover,.btn.secondary:hover{background:var(--neutral-hover);color:var(--subtle)}
button.primary,.btn.primary,button.create,.btn.create{background:var(--brand);color:var(--brand-fg)}
button.primary:hover,.btn.primary:hover,button.create:hover,.btn.create:hover{background:var(--brand-hover);color:var(--brand-fg)}
button.primary:active,.btn.primary:active,button.create:active,.btn.create:active{background:var(--brand-pressed)}
button.subtle,.btn.subtle{background:transparent;color:var(--subtle)}
button.subtle:hover,.btn.subtle:hover{background:var(--neutral-hover);color:var(--subtle)}
button.danger,.btn.danger{background:var(--danger);color:var(--danger-on)}
button.danger:hover,.btn.danger:hover{background:var(--danger-hover);color:var(--danger-on)}
button.danger-subtle,.btn.danger-subtle{background:transparent;color:var(--danger-fg);box-shadow:inset 0 0 0 1px var(--danger)}
button.danger-subtle:hover,.btn.danger-subtle:hover{background:var(--danger-bg);color:var(--danger-fg)}
button:disabled,.btn[aria-disabled=true]{background:var(--disabled-bg);color:var(--disabled-fg);cursor:not-allowed}
/* a disabled button stays dull under the pointer (the pressed button is the one under it: .primary:hover would light it again) */
button:disabled:hover,button:disabled:active,.btn[aria-disabled=true]:hover,.btn[aria-disabled=true]:active{background:var(--disabled-bg);color:var(--disabled-fg)}
button:disabled[aria-busy=true]{cursor:progress}
/* while a record's document is saved before a move (saveBeforeMove), the other moves on the page are dull too and cannot be pressed */
html[data-saving-first] .wfs-do :is(.btn,button){background:var(--disabled-bg);color:var(--disabled-fg);box-shadow:none;pointer-events:none;cursor:progress}
/* neutral buttons carry a hairline edge so they read as controls; filled, subtle and disabled ones do not */
button:not([class]),button.secondary,.btn{box-shadow:inset 0 0 0 1px var(--control-border)}
button.primary,.btn.primary,button.create,.btn.create,button.danger,.btn.danger,button.subtle,.btn.subtle,button.link,
header.top .btn.quick,.avatar-menu>button,.ed-tabs button,button:disabled,.btn[aria-disabled=true]{box-shadow:none}
button.link{background:transparent;color:var(--link);padding:0 4px}
button.link:hover{text-decoration:underline;color:var(--link-hover)}

pre{background:var(--sunken);padding:8px 12px;border-radius:var(--radius);overflow-x:auto;font-size:12px;line-height:16px}
pre.code{max-height:480px;overflow:auto}.picture{margin:0 0 24px}.pic-tabs{margin:0 0 12px}.pic-tabs[hidden]{display:none}.pic-data{max-height:480px;overflow:auto}.code-host{margin-top:4px}
pre.wrap{white-space:pre-wrap}.lines{white-space:pre-wrap;overflow-wrap:anywhere}.nobr{white-space:nowrap}
.paras p{margin:0 0 8px;overflow-wrap:anywhere}.paras p:last-child{margin-bottom:0}
pre.diff .add{color:var(--success-fg)}pre.diff .del{color:var(--danger-fg)}
ul.plain,ul.lessons{list-style:none;padding:0;margin:0}ul.plain li{padding:4px 0}ul.lessons h2,#lesson-offer{margin-top:0}
/* "Learn this" (nova/learn.py): at the end of a line that is there already, and no taller than it, so that it pushes nothing */
.learn-this{float:right;display:inline-flex;align-items:center;gap:12px;margin:0 0 0 12px;font-size:14px;line-height:20px}
.learn-this form{margin:0}.learn-this a{display:inline-block;padding:2px 0;margin:-2px 0}
.learn-this.learn-this form button{display:inline-block;background:none;border:0;border-radius:var(--radius-sm);color:var(--subtle);font:inherit;font-weight:400;height:auto;min-height:24px;min-width:0;box-shadow:none;padding:2px 4px;margin:-2px -4px;text-decoration:underline;cursor:pointer}
.crumbs:has(.learn-this){display:flow-root}.crumbs .learn-this{height:20px}
.learn-under{margin:12px 0 0;display:flow-root}
/* the parts of Learn Nova: the steps of setting Nova up, one beside another where there is room and else one under another */
.learn-part,.flow{container-type:inline-size}.flow-lessons{list-style:none;padding:0;margin:8px 0}.flow-lessons li{padding:4px 0;overflow-wrap:anywhere}
.flow-head{margin:0;padding:8px 12px;background:var(--brand);color:var(--brand-fg);border-radius:var(--radius-sm);font-size:var(--fs-3);line-height:24px}
.flow-band{list-style:none;padding:0;margin:0 0 24px;display:grid;gap:8px 4px}
.flow-grid{display:grid;gap:12px}.flow-over{margin:0;font-weight:600;color:var(--subtle);border-bottom:2px solid var(--border);padding-bottom:4px}
.flow-col{min-width:0}.flow-col>p{margin:8px 0;color:var(--subtle)}
.flow-parts,.flow-line,.flow-result ul{list-style:none;padding:0;margin:0;display:flex;flex-direction:column;gap:8px}
.flow-parts li,.flow-space,.flow-result{border:1px solid var(--card-edge);border-radius:var(--radius-sm);background:var(--raised);padding:8px 12px}
.flow-parts li b,.flow-parts li span,.flow-line b,.flow-line span,.flow-space>p b,.flow-space>p span{display:block;overflow-wrap:anywhere}
.flow-parts span,.flow-line span,.flow-space>p span{color:var(--subtle)}
.flow-parts .under{border-left:4px solid var(--brand)}
.flow-four+.flow-parts{margin-top:8px}
.flow-parts.flow-four{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}
.flow-space{background:var(--sunken)}.flow-space>p{margin:0 0 8px}
.flow-line{gap:0}.flow-line li{border-left:2px solid var(--brand);padding:0 0 12px 12px;position:relative}.flow-line li:last-child{padding-bottom:0}
.flow-line li::before{content:"";position:absolute;left:-6px;top:6px;width:10px;height:10px;border-radius:50%;background:var(--brand)}
.flow-result>p{margin:0 0 8px}.flow-result>p b{font-size:var(--fs-7);margin-right:8px}.flow-result span{color:var(--subtle)}
.flow-result li{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:2px 8px;align-items:center}.flow-result li span{grid-column:1/-1}
.flow-result i{display:block;height:12px;border-radius:0 var(--radius-xs) var(--radius-xs) 0;background:var(--series-1)}
.flow-result .w1{width:20%}.flow-result .w2{width:40%}.flow-result .w5{width:100%}
@container (min-width:860px){
.flow-band{grid-template-columns:repeat(5,minmax(0,1fr))}
.flow-grid{grid-template-columns:minmax(0,1fr) minmax(0,1.6fr) repeat(3,minmax(0,1fr))}.flow-set{grid-column:1/4;grid-row:1}.flow-runs{grid-column:4/6;grid-row:1}
.flow-col{grid-row:2}
.flow-head{border-radius:0;clip-path:polygon(0 0,calc(100% - 10px) 0,100% 50%,calc(100% - 10px) 100%,0 100%,10px 50%);padding-left:18px}
.flow-band li:first-child .flow-head,#setup-config-h{clip-path:polygon(0 0,calc(100% - 10px) 0,100% 50%,calc(100% - 10px) 100%,0 100%);padding-left:12px}}
.ev-text{max-height:16em;overflow:auto;padding:4px 8px;border:1px solid var(--line,#ddd);border-radius:6px}.ev-text>:first-child{margin-top:0}.ev-text>:last-child{margin-bottom:0}.ev-text table{width:max-content}.ev-text :is(h1,h2,h3,h4){font-size:1em;margin:6px 0}
details summary{cursor:pointer}details.card[open]>summary{margin-bottom:12px}

/* ---- modal dialog (built by the script for data-confirm) */
dialog.modal{border:0;padding:0;border-radius:var(--radius);box-shadow:var(--shadow-overlay);background:var(--overlay);color:var(--fg);
width:min(400px,calc(100vw - 32px));max-height:calc(100vh - 64px)}
dialog.modal::backdrop{background:var(--backdrop)}
dialog.modal form{margin:0}
dialog.modal h2{font-size:20px;line-height:24px;margin:0;padding:24px 24px 16px}
dialog.modal .modal-body{padding:0 24px;margin:0;white-space:pre-line}
dialog.modal .modal-actions{display:flex;justify-content:flex-end;flex-wrap:wrap;gap:8px;padding:24px}

/* ---- filters */
.filters{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:0 0 16px}
.starts{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:0 0 16px}
.starts::before{content:"Start work";flex-basis:100%;font-size:12px;font-weight:600;color:var(--subtle)}
.file-tools{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:0 0 16px}
form p.about{margin:0;color:var(--subtle)}
.filters input{width:auto;flex:0 1 240px;margin:0}
.chip{display:inline-flex;align-items:center;gap:4px;height:32px;padding:0 12px;border-radius:var(--radius-sm);font-weight:500;
color:var(--subtle);background:var(--neutral)}
.chip:hover{background:var(--neutral-hover);color:var(--subtle);text-decoration:none}
.chip{box-shadow:inset 0 0 0 1px var(--control-border)}
.chip.on,.chip[aria-current],.chip[aria-pressed=true]{background:var(--selected-bg);color:var(--selected-fg);box-shadow:inset 0 0 0 1px var(--selected-fg)}
.chip.bad,.chip.bad:hover{background:var(--danger-bg);color:var(--danger-fg);box-shadow:inset 0 0 0 1px var(--danger)}
.filters .gap{width:8px}.filters .lbl{font-size:12px;line-height:16px;color:var(--subtle);font-weight:600}

/* ---- board */
.stat{font-size:32px;line-height:40px;font-weight:600;margin:0}
table.chart{margin:0}table.chart th{width:30%;font-weight:400;border-bottom:0}table.chart th,table.chart td{vertical-align:middle}
/* a bar's row: the bar (in a track the width of the row, so its share of it is exact), then its value on the same line */
.bar-row{display:flex;align-items:center;gap:8px}.bar-track{flex:1 1 auto;min-width:0}.bar-n{flex:none}
.bar-track>.bar{display:block}.bar{display:inline-block;height:12px;border-radius:2px;background:var(--brand);vertical-align:middle}
/* a stacked bar (stack = true): one bar split into its parts, each in its state's tone, then each part's words and number */
.stackbar{display:flex;height:12px;border-radius:var(--radius-sm);overflow:hidden;background:var(--neutral);margin:4px 0 8px}
.stack-part,.stack-key{display:block;background:var(--lozb-default-bg)}.stack-part{height:100%}
.stack-part[class*=vl-s],.stack-key[class*=vl-s]{background:currentColor}
.stack-part.inprogress,.stack-key.inprogress{background:var(--lozb-inprogress-bg)}
.stack-part.success,.stack-key.success{background:var(--lozb-success-bg)}
.stack-part.removed,.stack-key.removed{background:var(--lozb-removed-bg)}
.stack-part.moved,.stack-key.moved{background:var(--lozb-moved-bg)}
.stack-legend{display:flex;flex-wrap:wrap;gap:4px 16px;list-style:none;margin:0;padding:0;font-size:12px;color:var(--subtle)}
.stack-legend li{display:flex;align-items:center;gap:6px}.stack-legend b{color:var(--fg)}
.stack-key{width:10px;height:10px;border-radius:2px;flex:none}
/* its words are read at any width: in a narrow place it is moved sideways, as a timeline is, and a wide one doesn't blow them up */
.vl{margin:0}.vl-wrap{overflow-x:auto}.line-chart{width:100%;min-width:600px;max-width:880px;height:auto;display:block}
.vl-grid{stroke:var(--grid);stroke-width:1}.vl-zero{stroke:var(--border-bold);stroke-width:1}
.vl-tick{fill:var(--subtlest);font-size:12px}.vl-label{fill:var(--fg);font-size:12px}
.vl-line{fill:none;stroke:currentColor;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
.vl-dot,.vl-end{fill:currentColor;stroke:var(--surface);stroke-width:2}
.vl-hit{fill:transparent}.vl-hit:hover{fill:var(--neutral)}
.vl-s1{color:var(--series-1)}.vl-s2{color:var(--series-2)}.vl-s3{color:var(--series-3)}.vl-s4{color:var(--series-4)}
.vl-s5{color:var(--series-5)}.vl-s6{color:var(--series-6)}.vl-s7{color:var(--series-7)}.vl-s8{color:var(--series-8)}
.tl-wrap{overflow-x:auto;border:1px solid var(--border);border-radius:var(--radius);background:var(--sunken);padding:8px 8px 4px}
.tl-svg{display:block;width:100%;min-width:720px;height:auto}
.tl-grid{stroke:var(--grid);stroke-width:1}.tl-sep{stroke:var(--border);stroke-width:1}
.tl-tick{fill:var(--subtlest);font-size:12px}.tl-band{fill:var(--fg);font-size:12px;font-weight:600}
.tl-today{stroke:var(--danger-fg);stroke-width:2;stroke-dasharray:5 3}.tl-todaylabel{fill:var(--danger-fg);font-size:11px;font-weight:700}
.tl-mark{fill:currentColor;stroke:var(--sunken);stroke-width:1}
.tl-mark.tl-part{fill-opacity:.35;stroke:currentColor;stroke-width:1.5}.tl-done{fill:currentColor;pointer-events:none}
.tl-name{fill:var(--fg);font-size:12px;paint-order:stroke;stroke:var(--sunken);stroke-width:3px;stroke-linejoin:round}
.tl-bar:hover .tl-mark,.tl-bar:focus .tl-mark{stroke:var(--fg);stroke-width:2}.tl-bar:focus{outline:none}
.tl-bar:hover .tl-name{text-decoration:underline}
.tl-undated{font-size:12px;margin:8px 0 0}
.month{container-type:inline-size;min-width:0}.month-head{display:flex;flex-wrap:wrap;align-items:center;gap:8px 16px;margin:0 0 8px}
.month-head h3{margin:0;font-size:16px;line-height:24px}.month-head nav{display:flex;gap:4px;margin-left:auto}
table.month-grid{width:100%;table-layout:fixed;border-collapse:collapse;margin:0}
.month-grid th{padding:4px 6px;font-size:12px;line-height:16px;font-weight:600;color:var(--subtle);text-align:left;border:0}.month-grid abbr{text-decoration:none}
.month-grid td{height:88px;padding:4px 6px;vertical-align:top;border:1px solid var(--border);background:transparent}
.month-grid time{font-size:12px;line-height:20px;font-weight:600;color:var(--fg)}.month-wd{display:none}
.month-grid .out{background:var(--sunken)}.month-grid .out time{font-weight:400;color:var(--subtle)}
.month-grid .today{outline:2px solid var(--brand);outline-offset:-2px}.month-now{float:right;font-size:11px;line-height:20px;font-weight:600;color:var(--link)}
.month-grid ul{list-style:none;margin:0;padding:0}.month-grid li{margin:0 0 4px;font-size:12px;line-height:16px;overflow-wrap:anywhere}
.month-grid .about{display:block;color:var(--subtle)}.month-at{font-variant-numeric:tabular-nums;color:var(--subtle)}
.month-more summary{cursor:pointer;font-size:12px;line-height:20px;color:var(--subtle)}
@container (max-width:560px){.month-grid,.month-grid tbody,.month-grid tr,.month-grid td{display:block}.month-grid thead,.month-grid td.none:not(.today){display:none}
.month-grid{overflow:visible;white-space:normal}.month-grid td{height:auto;border-width:0 0 1px;padding:8px;white-space:normal}.month-wd{display:inline}.month-grid li{font-size:14px;line-height:20px}}
.vl-legend{display:flex;flex-wrap:wrap;gap:4px 16px;list-style:none;margin:0 0 8px;padding:0;font-size:12px;color:var(--subtle)}
.vl-key{display:inline-block;width:14px;height:3px;margin-right:6px;vertical-align:middle;border-radius:2px;background:currentColor}
.vl-area{fill:currentColor;fill-opacity:.88;stroke:var(--surface);stroke-width:1}
.vl-guide{fill:none;stroke:var(--subtle);stroke-width:2;stroke-dasharray:6 4}
.vl-key.vl-guide{height:0;border-top:2px dashed var(--subtle);background:none;stroke:none}
.vl-key.vl-box{height:10px;width:10px;border-radius:2px}
.vl-data{margin-top:4px}.vl-data summary{cursor:pointer;color:var(--subtle);font-size:12px}
td.num{text-align:right;font-variant-numeric:tabular-nums}
.dash-aside{font-size:12px;margin:4px 0 0}
.board{display:grid;grid-auto-flow:column;grid-auto-columns:minmax(184px,1fr);gap:8px;overflow-x:auto;padding-bottom:8px;position:relative;min-width:0}
.lanes{display:grid;grid-template-columns:minmax(0,1fr);gap:16px}.lane-head .col{min-height:0}.lane-head .col>header{margin:0}.lanes>.lane{display:block;margin:0;font-weight:inherit}.lane>.section{margin:0}.lane-name{margin:0 0 6px;font-size:14px;line-height:20px}.lane .col{min-height:96px}
.col{background:var(--sunken);border-radius:var(--radius);padding:8px;min-height:200px}
.col>header{display:flex;align-items:center;gap:8px;padding:4px 4px 12px;font-size:12px;line-height:16px;font-weight:600;
color:var(--subtle)}.col>header .col-name{font-size:14px;line-height:20px;color:var(--fg)}
.col>header .n{font-weight:600;min-width:20px;padding:0 6px;border-radius:10px;background:var(--neutral);text-align:center}
.col.over{background:var(--danger-bg)}.col>header .n.over{background:var(--danger);color:var(--danger-on)}
.col>header .over-note{font-weight:600;color:var(--danger-fg)}.col>header .over-note[hidden]{display:none}
.col-rest{margin:4px 4px 0;font-size:12px;line-height:20px;color:var(--subtle);overflow-wrap:anywhere}.col-rest a{display:inline-block;padding:2px 0;text-decoration:underline}
.lane{margin:16px 0 8px;font-weight:600;display:flex;align-items:center;gap:8px}
.tile{display:block;background:var(--raised);border-radius:var(--radius);box-shadow:var(--shadow-raised);padding:12px;margin-bottom:8px;color:var(--fg)}
.tile:hover{background:var(--raised-hover);color:var(--fg);text-decoration:none}
.tile .t{font-weight:400;margin-bottom:8px}.tile .about{font-size:12px;line-height:16px;color:var(--subtlest);margin:-4px 0 8px}
.tile .foot{display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px}.tile .foot .av{margin-left:auto}
.tile .why{font-size:12px;line-height:16px;color:var(--danger-fg);margin:-4px 0 8px}

/* ---- issue layout: content left, side panel (status and actions first) right */
.issue{display:grid;grid-template-columns:minmax(0,1fr) 320px;gap:24px;align-items:start}
.issue>*{min-width:0}
.issue-side{display:flex;flex-direction:column;gap:16px;position:sticky;top:72px}
.issue.wide{grid-template-columns:minmax(0,1fr)}.issue.wide>.issue-side{position:static;display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:16px;align-items:start;order:1}
/* under a wide view the side column is a row of cards: each block's heading above its value, even widths, aligned at the top */
.issue.wide>.issue-side>section{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);padding:12px 16px;min-width:0}.issue.wide>.issue-side>section>*:first-child{margin-top:0}.issue.wide>.issue-side>section>:last-child{margin-bottom:0}
.issue-side .status,.issue-side .side-actions{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.details{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);padding:4px 16px;position:sticky;top:72px}
.issue-side .details{position:static}
.details.below{position:static;margin-top:24px}
.details dl{display:grid;grid-template-columns:112px minmax(0,1fr);gap:12px 8px;margin:12px 0}
.details dt{color:var(--subtle);font-weight:600}.details dd{margin:0;min-width:0;overflow-wrap:anywhere}
.details h3{margin:12px 0 0;color:var(--fg)}
/* ---- settings in a popup (settingsPopup): one dialog, its head and foot in place, the fields between */
dialog.sp{width:min(720px,calc(100vw - 32px));max-height:calc(100vh - 48px);max-height:calc(100dvh - 48px);padding:0;border:0;border-radius:var(--radius);
background:var(--raised);color:var(--fg);box-shadow:var(--shadow-overlay,var(--shadow-raised));overflow:hidden;overflow:clip}
dialog.sp[open]{display:flex;flex-direction:column}
dialog.sp:focus{outline:0}
dialog.sp::backdrop{background:var(--backdrop)}
.sp-head{display:flex;align-items:center;gap:8px;padding:12px 16px 0 24px;color:var(--subtle)}
.sp-where{flex:1;display:flex;flex-wrap:wrap;align-items:center;gap:6px;min-width:0;font-size:13px;line-height:18px}
.sp-head .sp-x{display:grid;place-items:center;flex:none;width:36px;height:36px;padding:0;background:transparent;border:0;box-shadow:none;color:var(--fg)}
.sp-head .sp-x:hover{background:var(--neutral-hover)}
.sp-icon{display:inline-grid;place-items:center;flex:none}
.sp-icon svg{width:18px;height:18px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.sp-body{flex:1;min-height:0;overflow:auto;padding:4px 24px 24px;overflow-wrap:anywhere}
.sp-foot{display:flex;flex-wrap:wrap;gap:8px;align-items:center;padding:12px 24px;border-top:1px solid var(--border);background:var(--header)}
.sp-gap{flex:1}
.sp-foot button{min-height:36px}
.sp-foot .sp-remove{background:transparent;color:var(--danger-fg);box-shadow:none}
.sp-foot .sp-remove:hover{background:var(--danger-bg)}
.sp-body label,.sp-body div[data-param]{font-size:14px;line-height:20px;font-weight:600;color:var(--fg);margin:16px 0 0}
.sp-body label small,.sp-body fieldset small,.sp-body .sp-title small,.sp-body .sp-hint{display:block;font-size:13px;line-height:18px;font-weight:400;color:var(--subtle)}
.sp-body :is(input:not([type=checkbox],[type=radio]),select,textarea){min-height:40px;margin-top:6px;padding:8px 10px}
.sp-body input.sp-name{margin:4px 0 0;padding:4px 0;border:0;border-bottom:2px solid var(--border);border-radius:0;background:transparent;
box-shadow:none;font-size:24px;line-height:32px;font-weight:600}
.sp-body input.sp-name:focus{border-color:var(--brand)}
.sp-body h2.sp-name{margin:4px 0 0;font-size:24px;line-height:32px}
.sp-body fieldset{border:0;margin:20px 0 0;padding:0;min-width:0}
.sp-body legend{padding:0;margin:0 0 6px;font-size:14px;line-height:20px;font-weight:600;color:var(--fg)}
.sp-sec{margin-top:24px}
.sp-sec>h3{margin:0 0 8px;font-size:15px;line-height:20px;color:var(--fg)}
.sp-sec>h3 small{margin-left:8px;font-size:13px;font-weight:400;color:var(--subtle)}
.sp-sec>fieldset:first-of-type,.sp-sec>h3+*{margin-top:0}
.sp-two{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;align-items:start}
.sp-two>*,.sp-sec .sp-two>label{margin-top:0}
.sp-route{display:grid;grid-template-columns:minmax(0,1fr) 24px minmax(0,1fr);gap:8px;align-items:end;margin-top:16px}
.sp-route>label{margin:0}.sp-route>.sp-icon{height:40px}
.sp-body .checks{display:flex;flex-wrap:wrap;gap:0 12px;margin-top:4px}
.sp-body .checks label,.sp-body label.radio{margin:4px 0;font-weight:400}
.sp-body label.radio:has(>span>small){align-items:flex-start}.sp-body label.radio:has(>span>small)>input{margin-top:3px}
.sp-body .checks label{display:inline-flex;align-items:center}
.sp-body label.sp-switch{display:flex;gap:12px;align-items:flex-start;margin:0;padding:12px;border:1px solid var(--border);border-radius:var(--radius);cursor:pointer}
.sp-switch>span:not(.sp-icon){flex:1;min-width:0}.sp-switch b{display:block}
.sp-switch input.switch{margin-top:1px;border:0}
.sp-body label.sp-switch b{font-weight:600}
.sp-two.sp-cards{grid-auto-rows:1fr;align-items:stretch}
.sp-duration>div{display:flex;gap:8px}.sp-duration input{width:6em;flex:none}.sp-duration select{width:auto;min-width:10em}
.sp .ed-gates{display:flex;flex-wrap:wrap;gap:6px}
.sp .ed-gates>li{align-items:center;margin:0;padding:2px 2px 2px 10px;border:0;border-radius:var(--radius-sm);background:var(--selected-bg);color:var(--selected-fg)}
.sp .ed-gates>li:has(>details[open]){flex-basis:100%;align-items:flex-start;padding:8px 8px 8px 12px;border:1px solid var(--border);border-radius:var(--radius);background:transparent;color:var(--fg)}
.sp .obj-row,.sp .with-ref{display:flex;flex-wrap:nowrap;gap:8px;align-items:center;margin:0 0 8px}
.sp .obj-row>*,.sp .with-ref>*{margin:0;min-width:0}
.sp .obj-row>:nth-child(1){flex:0 1 11em}.sp .obj-row>:nth-child(2),.sp .with-ref>:first-child{flex:1 1 0}
.sp .obj-row>.run-ref,.sp .with-ref>.run-ref{flex:0 0 6.5em;width:6.5em}
.sp .obj-row>button{flex:none}
.sp .obj-row>.with-ref{margin:0}
@media (max-width:640px){.sp .obj-row{flex-wrap:wrap}.sp .obj-row>:nth-child(1){flex:1 1 100%}.sp .obj-row>:nth-child(2){flex:1 1 9em}}
.sp .run-chip{display:inline-flex;align-items:center;gap:6px;box-sizing:border-box;min-width:0;min-height:40px;padding:2px 4px 2px 12px;border:1px solid var(--line);border-radius:var(--radius-pill)}
.sp .with-ref>.run-chip{flex:0 1 auto;font-weight:400}.sp .run-chip>button{margin:0;flex:none}
.sp .rec-box .picker{margin:0}
.sp .rows-box{display:grid;gap:8px;justify-items:stretch}.sp .rows-row{display:grid;gap:8px;margin:0;min-width:0}
.sp .rows-row .with-ref{margin:0}.sp .rows-label{display:block;font-weight:600;font-size:12px;margin-bottom:2px}
.sp .rows-tools{display:flex;flex-wrap:wrap;gap:8px}.sp .rows-box>[data-add]{justify-self:start}.sp .rows-box>[role=status]:empty{display:none}
.live-menu li.pick-group{padding:8px 12px 2px;font-size:12px;font-weight:600;color:var(--subtle);cursor:default;background:none}
.sp-gate-add{display:flex;flex-wrap:wrap;gap:8px;align-items:flex-end}.sp-gate-add .pick{flex:1 1 240px}
/* in a workflow's graph and its key, a kind of work is the picture its popup has, over the letter that says it */
.ng .ng-mark:is(.k-task,.k-gate,.k-automation),.legend-fold .ki:is(.task,.gate,.automation){position:relative;font-size:0}
.ng .ng-mark:is(.k-task,.k-gate,.k-automation)::after,.legend-fold .ki:is(.task,.gate,.automation)::after{content:"";position:absolute;inset:2px;background:var(--ki-fg);
-webkit-mask:var(--glyph) center/contain no-repeat;mask:var(--glyph) center/contain no-repeat}
:is(.ng .ng-mark.k-task,.legend-fold .ki.task){--glyph:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2.4' stroke-linecap='round' stroke-linejoin='round'%3E%3Crect x='4' y='4' width='16' height='16' rx='3'/%3E%3Cpath d='m8.5 12 2.5 2.5 4.5-5'/%3E%3C/svg%3E")}
:is(.ng .ng-mark.k-gate,.legend-fold .ki.gate){--glyph:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2.4' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M4 20h16M6 15.5 15.5 6l3 3L9 18.5H6z'/%3E%3C/svg%3E")}
:is(.ng .ng-mark.k-automation,.legend-fold .ki.automation){--glyph:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='black' stroke-width='2.4' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M13 3 5 13.5h6L10 21l9-11h-6.5z'/%3E%3C/svg%3E")}
.sp-switch:hover{border-color:var(--border-bold)}
.sp-switch:has(:checked){background:var(--selected-bg);border-color:var(--brand)}
.sp-switch:has(:disabled){opacity:.6;cursor:default}
.sp-pick legend{float:left;width:100%}
.sp-pick{display:flex;flex-wrap:wrap;gap:8px}
.sp-body .sp-pick label{position:relative;margin:0;font-weight:500;cursor:pointer}
.sp-pick input{position:absolute;inset:0;width:100%;height:100%;margin:0;opacity:0;cursor:inherit}
.sp-pick label>span{display:flex;align-items:center;gap:8px;min-height:36px;padding:6px 14px;border-radius:var(--radius-md);box-shadow:inset 0 0 0 1px var(--border)}
.sp-pick label>span.loz{display:flex;text-transform:none;letter-spacing:0;font-size:13px;line-height:18px;box-shadow:none}
.sp-pick input:checked+span{background:var(--selected-bg);color:var(--selected-fg);box-shadow:inset 0 0 0 2px var(--brand)}
.sp-pick.tags input:checked+span.loz{background:var(--loz-default-bg);color:var(--loz-default-fg)}
.sp-pick.tags input:checked+span.loz.inprogress{background:var(--loz-inprogress-bg);color:var(--loz-inprogress-fg)}
.sp-pick.tags input:checked+span.loz.moved{background:var(--loz-moved-bg);color:var(--loz-moved-fg)}
.sp-pick.tags input:checked+span.loz.success{background:var(--loz-success-bg);color:var(--loz-success-fg)}
.sp-pick.tags input:checked+span.loz.removed{background:var(--loz-removed-bg);color:var(--loz-removed-fg)}
.sp-pick input:focus-visible+span{outline:2px solid var(--focus);outline-offset:2px}
.sp-pick label:has(:disabled){opacity:.5;cursor:default}
.sp-body .sp-row{display:flex;align-items:center;gap:12px;width:100%;height:auto;min-height:56px;margin:0 0 8px;padding:8px 12px;background:transparent;
border:1px solid var(--border);border-radius:var(--radius);box-shadow:none;color:var(--fg);text-align:left;white-space:normal}
.sp-body .sp-row:hover{border-color:var(--brand);background:var(--selected-bg)}
.sp-row-words{flex:1;min-width:0}.sp-row b{display:block}.sp-row small{display:block;font-size:13px;line-height:18px;font-weight:400;color:var(--subtle)}
.sp-adds{display:flex;flex-wrap:wrap;gap:8px}
.sp-body .sp-adds button{display:inline-flex;align-items:center;gap:6px;min-height:36px;border:1px dashed var(--border-bold);background:transparent;box-shadow:none}
.sp-body .sp-adds button:hover:not(:disabled){background:var(--neutral-hover)}
.sp-chips>div{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.sp-chips .chip{display:inline-flex;align-items:center;height:auto;min-height:32px;max-width:100%;padding:0 0 0 4px;font-size:14px;line-height:20px}
.sp-chips .chip>span{padding:0 6px}
.sp-body .sp-chips .chip button{height:auto;min-height:28px;margin:0;padding:4px 6px;background:transparent;box-shadow:none;color:inherit;text-align:left;white-space:normal}
.sp-body .sp-chips .chip button:hover{text-decoration:underline}
.sp-body p{margin:12px 0 0}.sp-body p.sp-hint{margin-top:6px}
.sp-body p.sp-error{margin-top:6px;font-weight:600;color:var(--danger-fg)}
.sp-ki{display:grid;place-items:center;flex:none;width:24px;height:24px;border-radius:var(--radius-sm);background:var(--ki-task);color:var(--ki-fg)}
.sp-ki .sp-icon svg{width:15px;height:15px}
.sp-ki.gate{background:var(--ki-gate)}.sp-ki.automation{background:var(--ki-automation)}.sp-ki.wait{background:var(--ki-notice)}
.sp-row .loz{flex:none;max-width:40%}
.sp :is(.sp-where,.sp-row) .loz{padding:2px 8px;font-size:13px;line-height:18px;font-weight:600;text-transform:none;letter-spacing:0}
.sp-body details.sp-more{margin-top:24px;border-top:1px solid var(--border);padding-top:12px}
.sp-more>summary{cursor:pointer;font-weight:600;color:var(--subtle)}
.sp-toast{position:fixed;left:50%;bottom:24px;transform:translateX(-50%);z-index:60;display:flex;gap:12px;align-items:center;max-width:calc(100vw - 24px);
padding:8px 8px 8px 16px;border-radius:var(--radius);background:var(--overlay);color:var(--fg);box-shadow:var(--shadow-overlay)}
.sp-toast[hidden]{display:none}
@media (max-width:640px){dialog.sp{width:100%;max-width:100%;height:100vh;height:100dvh;max-height:none;margin:0;border-radius:0}
.sp-head{padding-left:16px}.sp-body{padding:4px 16px 24px}.sp-foot{padding:12px 16px}.sp-two{grid-template-columns:minmax(0,1fr)}
.sp-body :is(input:not([type=checkbox],[type=radio]),select,textarea){min-height:44px;font-size:16px}.sp-body input.sp-name{font-size:22px}
.sp-foot button,.sp-pick label>span,.sp-body .sp-adds button{min-height:44px}.sp-head .sp-x{width:44px;height:44px}}
@media (prefers-reduced-motion:no-preference){dialog.sp[open]{animation:sp-up .16s ease-out}@keyframes sp-up{from{opacity:0;transform:translateY(10px)}}}
/* ---- the workflow editor's graph: states, the automations on the way, ways out */
.wf-canvas{min-height:160px;overflow:hidden}
.wf-view .wf-canvas{max-height:min(80vh,760px)}  /* a tall diagram scrolls down and across inside its own box: its scrollbars are in reach */
.ed-said{font-weight:600}
/* a workflow's page: the graph read only, and the details of what is selected beside it (under it on a narrow page) */
.wf-split{display:grid;grid-template-columns:minmax(0,1fr);gap:12px;align-items:start}
.wf-hint{margin:6px 4px 0;font-size:13px}
.wf-detail h3{margin:4px 0;font-size:20px;line-height:24px}.wf-detail h3:focus-visible{outline:2px solid var(--brand);outline-offset:2px}
.wf-sub{margin:0 0 8px;display:flex;flex-wrap:wrap;gap:4px 8px;align-items:center;font-size:12px;color:var(--subtle)}
.wf-chip{background:var(--neutral);color:var(--fg);border-radius:8px;padding:0 8px;line-height:16px}
.wf-sec h4{margin:14px 0 4px;font-size:12px;line-height:16px;letter-spacing:.04em;text-transform:uppercase;color:var(--subtle)}
.wf-sec ul{list-style:none;margin:0;padding:0}
.wf-item{padding:4px 0;border-top:1px solid var(--border)}.wf-item:first-child{border-top:0}
.wf-item.hl,.wf-sec.hl{background:var(--selected-bg);margin:0 -8px;padding:4px 8px;border-radius:var(--radius-md)}
.wf-k{color:var(--subtle);font-weight:600}
.wf-s,.wf-extra{display:block;color:var(--subtlest);font-size:12px;line-height:16px;margin-top:2px;white-space:pre-line}
.wf-extra{color:var(--subtle)}
.wf-rows{width:100%;margin-top:6px;border-collapse:collapse;table-layout:fixed;font-size:12px;line-height:16px}
.wf-rows caption{text-align:left;font-weight:600;padding:0 0 2px}
.wf-rows th,.wf-rows td{border-top:1px solid var(--line);padding:4px 6px 4px 0;text-align:left;vertical-align:top;font-weight:400;overflow-wrap:anywhere;white-space:pre-wrap}
.wf-rows thead th{font-weight:600;color:var(--subtle)}
.wf-item details{margin-top:2px;font-size:12px}.wf-more{white-space:pre-wrap;margin:4px 0 0;color:var(--subtle)}
.wf-link{height:auto;padding:0;border:0;background:none;color:var(--link);text-align:left;font:inherit;display:inline;cursor:pointer}
.wf-link:hover{text-decoration:underline}
.wf-tag{display:inline-block;margin-left:6px;border-radius:var(--radius-sm);padding:0 6px;font-size:10px;line-height:15px;font-weight:700;background:var(--neutral);color:var(--fg);vertical-align:1px}
.wf-tag.ai{background:var(--discovery-bg);color:var(--discovery-fg)}
.key-auto path{stroke:var(--border-bold);stroke-width:2.2;stroke-dasharray:1.5 4.5;stroke-linecap:round;fill:none}
.legend .auto-tag,.legend .n-mark,.lc-legend .n-mark{font-size:9px;line-height:14px;font-weight:800;letter-spacing:.04em;text-transform:uppercase;padding:0 4px;border-radius:var(--radius-sm);background:var(--neutral);color:var(--fg)}
.legend .n-mark,.lc-legend .n-mark{background:var(--ki-automation);color:var(--ki-fg);text-transform:none}
/* ---- the node graph (scripts/nodegraph): a workflow's page and editor, runs and records. Its own stylesheet is layered, so these rules win */
.ng{scroll-margin-top:64px;background:var(--sunken);color:var(--fg);--xy-background-color:transparent;--xy-background-pattern-color:var(--border);
--xy-minimap-background-color:var(--surface);--xy-minimap-mask-background-color:color-mix(in srgb,var(--sunken) 65%,transparent);
--xy-minimap-node-background-color:var(--border-bold);--xy-controls-button-background-color:var(--surface);
--xy-controls-button-background-color-hover:var(--neutral-hover);--xy-controls-button-color:var(--fg);
--xy-controls-button-color-hover:var(--fg);--xy-controls-button-border-color:var(--border);
--xy-attribution-background-color:var(--surface)}
.ng svg{margin:0}
/* React Flow places its panels by the classes top, left and right: "top" is also the top bar's */
.ng .react-flow__panel{position:absolute;z-index:5;height:auto;padding:0;gap:0;border-bottom:0}
.ng .react-flow__attribution{padding:2px 4px;background:var(--surface)}.ng .react-flow__attribution a{color:var(--subtle)}
.ng .react-flow__controls{display:flex;background:var(--surface);border:1px solid var(--border);border-radius:var(--radius-sm);box-shadow:var(--shadow-bar);overflow:hidden}
.ng .react-flow__controls-button{width:auto;min-width:32px;height:30px;margin:0;padding:0 8px;border-radius:0;font:600 12px/16px var(--font-sans)}
.ng .react-flow__controls-button:hover{color:var(--fg)}
.ng .react-flow__controls-button:focus-visible{outline:2px solid var(--focus);outline-offset:-2px}
.ng .react-flow__minimap{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius-sm);overflow:hidden}
.ng .react-flow__minimap-node.ng-tone-inprogress{fill:var(--loz-inprogress-fg)}.ng .react-flow__minimap-node.ng-tone-moved{fill:var(--loz-moved-fg)}
.ng .react-flow__minimap-node.ng-tone-success{fill:var(--loz-success-fg)}.ng .react-flow__minimap-node.ng-tone-removed{fill:var(--loz-removed-fg)}
/* a box: a title bar in its tone, its rows under it, a port on each side */
.ng .ng-node{box-sizing:border-box;width:100%;height:100%;margin:0;padding:0;display:flex;flex-direction:column;align-items:stretch;
justify-content:flex-start;gap:0;background:var(--raised);color:var(--fg);border:1px solid var(--border-bold);border-radius:var(--radius-md);
box-shadow:var(--shadow-bar);font:500 12px/16px var(--font-sans);text-align:left;pointer-events:all;cursor:pointer}
.ng .ng-head{box-sizing:border-box;width:100%;margin:0;border:0;border-radius:var(--radius-sm) var(--radius-sm) 0 0;
background:var(--loz-default-bg);color:var(--loz-default-fg);display:flex;align-items:center;justify-content:flex-start;gap:8px;text-align:left}
.ng .ng-tone-inprogress .ng-head{background:var(--loz-inprogress-bg);color:var(--loz-inprogress-fg)}
.ng .ng-tone-moved .ng-head{background:var(--loz-moved-bg);color:var(--loz-moved-fg)}
.ng .ng-tone-success .ng-head{background:var(--loz-success-bg);color:var(--loz-success-fg)}
.ng .ng-tone-removed .ng-head{background:var(--loz-removed-bg);color:var(--loz-removed-fg)}
.ng .ng-panel>.ng-head{height:32px;flex:none;padding:0 10px 0 11px;font:600 14px/20px var(--font-sans);cursor:pointer}
.ng .ng-note{margin-left:auto;font:500 12px/16px var(--font-sans);white-space:nowrap}
.ng .ng-l{display:block;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.ng .ng-panel>.ng-body{padding-top:5px}
.ng .ng-row{box-sizing:border-box;display:flex;align-items:flex-start;gap:5px;margin:0 3px;padding:1px 6px 0;border-radius:var(--radius-sm);
overflow:hidden;cursor:pointer}
.ng .ng-row:hover{background:var(--neutral-hover)}.ng .ng-row.sel{background:var(--selected-bg);box-shadow:inset 0 0 0 1px var(--brand)}
.ng .ng-text{flex:1;min-width:0}.ng .ng-l.s{color:var(--subtle)}
.ng .ng-row.plain .ng-text{line-height:15px}.ng .ng-row.plain .ng-l+.ng-l{padding-left:10px}
.ng .ng-mark{flex:none;width:14px;height:14px;border-radius:var(--radius-xs);background:var(--ki-automation);color:var(--ki-fg);
font:700 12px/14px var(--font-sans);text-align:center}
.ng .ng-mark.k-problem{background:var(--danger-fg);color:var(--surface)}
.ng .ng-mark.k-task{background:var(--ki-task)}.ng .ng-mark.k-gate{background:var(--ki-gate)}
.ng .ng-ai{flex:none;padding:0 4px;border-radius:var(--radius-xs);background:var(--discovery-bg);color:var(--discovery-fg);font:800 12px/14px var(--font-sans)}
.ng .ng-empty{padding:0 10px;color:var(--subtle);line-height:19px}
/* an automation: a smaller card of the same kind, all of it one button */
.ng .ng-step:hover{background:var(--raised-hover);color:var(--fg)}
.ng .ng-step>.ng-head{flex:none;align-items:flex-start;padding:4px 6px 2px 8px;font:600 12px/15px var(--font-sans)}
.ng .ng-step .ng-mark{width:18px;height:18px;line-height:18px;margin-top:0}
.ng .ng-titles{flex:1;min-width:0}
.ng .ng-step>.ng-body{display:block;padding:3px 8px 0 34px;color:var(--subtle);font-weight:500;line-height:15px}
.ng .ng-pill{justify-content:center;align-items:center;border-radius:var(--radius-pill);background:var(--neutral);font:700 14px/20px var(--font-sans)}
.ng .ng-node.sel{border-color:var(--brand);box-shadow:0 0 0 2px var(--brand)}
.ng .ng-port{width:11px;height:11px;min-width:0;min-height:0;border-radius:50%;border:2px solid var(--border-bold);background:var(--surface);cursor:default}
.ng .ng-port.unused{visibility:hidden}
.ng .ng-port.connectable{border-color:var(--brand);cursor:crosshair}.ng .ng-port.connectable:hover{background:var(--brand)}
.ng .react-flow__connection-path{stroke:var(--brand);stroke-width:2.5}
.ng .ng-row[data-pick]{cursor:pointer}
.ng .react-flow__node:has(>.ng-node.sel)>.ng-port{border-color:var(--brand)}
/* the wires, coloured by what takes them; dashed: only when its condition holds; dotted: with no one's click */
.ng .ng-edge{fill:none;stroke:var(--ki-gate);stroke-width:2}
.ng .ng-edge.cond{stroke-dasharray:6 4}
.ng .ng-edge.auto{stroke:var(--ki-automation);stroke-width:2.4;stroke-dasharray:1.5 5;stroke-linecap:round}
.ng .ng-edge.alt,.ng .ng-edge.muted{stroke:var(--ki-notice)}
.ng .ng-edge.fail{stroke:var(--danger)}
.ng .ng-edge.sel{stroke:var(--brand);stroke-width:3.5}
.ng-head.way path{fill:var(--ki-gate)}.ng-head.auto path{fill:var(--ki-automation)}.ng-head.alt path{fill:var(--ki-notice)}
.ng-head.fail path{fill:var(--danger)}.ng-head.sel path{fill:var(--brand)}
/* a way out's name, on its wire */
.ng .ng-label{box-sizing:border-box;width:100%;height:22px;margin:0;padding:0 8px;display:flex;
align-items:center;justify-content:center;gap:5px;background:var(--surface);color:var(--fg);border:1px solid var(--border-bold);
border-radius:var(--radius-pill);font:600 12px/16px var(--font-sans);white-space:nowrap;pointer-events:all}
.ng button.ng-label:hover{background:var(--neutral-hover);color:var(--fg)}
.ng .ng-label.auto{border-style:dotted;border-width:2px}.ng .ng-label.alt{border-color:var(--ki-notice);border-style:dashed}
.ng .ng-label.muted{color:var(--subtle);font-weight:500}.ng .ng-label.fail{border-color:var(--danger);color:var(--danger)}
.ng .ng-label.sel{border:2px solid var(--brand);background:var(--selected-bg);color:var(--fg)}
.ng .ng-label .auto-t{color:var(--subtle);font-weight:800;text-transform:uppercase}
.ng .ng-label .n-t{margin-left:-1px;color:var(--subtle);font-weight:700}
.ng [data-pick]:focus-visible,.ng .ng-node:focus-visible{outline:3px solid var(--focus);outline-offset:2px}
.ng a.ng-node,.ng a.ng-node:hover{color:var(--fg);text-decoration:none}
.ng .ng-step.ng-still{cursor:default}.ng .ng-step.ng-still:hover{background:var(--raised)}.ng .ng-pill.ng-still{cursor:default}
.ng .ng-unmarked>.ng-head{padding-left:10px}.ng .ng-unmarked>.ng-body{padding-left:10px}
.ng .ng-unmarked>.ng-head:only-child{flex:1;align-items:center;border-radius:var(--radius-sm)}
.ng .ng-mark.k-wait{background:transparent;color:var(--fg);box-shadow:inset 0 0 0 2px var(--fg)}
/* what a proposal adds or changes: its word in a tag and a ring round it, solid for new, dashed for changed. The ring
   is as wide on the screen however far out the view is, and the overview fills the new and outlines the changed */
.ng-tag{flex:none;padding:0 5px;border:1px solid transparent;border-radius:var(--radius-xs);font:800 11px/13px var(--font-sans);white-space:nowrap}
.ng-tag-new{background:var(--discovery-fg);color:var(--surface)}
.ng-tag-changed{background:var(--loz-moved-bg);color:var(--loz-moved-fg);border:1px dashed var(--loz-moved-fg)}
.ng .ng-flag:where(.ng-node,.ng-row,.ng-label){position:relative;outline:clamp(2px,calc(2px / var(--ng-zoom,1)),20px) solid var(--discovery-fg);outline-offset:1px}
.ng .ng-flag-changed:where(.ng-node,.ng-row,.ng-label){outline-color:var(--loz-moved-fg);outline-style:dashed}
.ng .ng-row.ng-flag{outline-offset:-1px}
.ng .ng-node>.ng-tag,.ng .ng-label>.ng-tag{position:absolute;right:8px;bottom:calc(100% - 5px)}
.ng .react-flow__minimap-node.ng-name.ng-flag{display:inline}
.ng .react-flow__minimap-node.ng-flag{vector-effect:non-scaling-stroke;stroke-width:2px}
.ng .react-flow__minimap-node.ng-flag-new{fill:var(--discovery-fg);stroke:var(--discovery-fg)}
.ng .react-flow__minimap-node.ng-flag-changed{fill:var(--surface);stroke:var(--loz-moved-fg);stroke-dasharray:3 2}
/* a box not reached: the quiet surface and text and a dashed edge, never a faded copy (a faded pill is under 4.5:1) */
.ng .ng-node.dim{background:var(--sunken);border-style:dashed;color:var(--subtle)}
.ng .ng-node.dim>.ng-head{background:transparent;color:var(--subtle)}.ng .ng-node.ng-step.dim:hover{background:var(--sunken);color:var(--subtle)}
/* the current box: ringed, thick enough to tell without its colour */
.ng .ng-node.current{border:3px solid var(--link)}
.ng .react-flow__minimap-node.current{fill:var(--link)}
/* a wire: quiet, numbered or a trail (heavy, in the text's colour), and the wider unseen line that says what it is */
.ng .ng-edge.dim{stroke:var(--subtle);stroke-width:1;stroke-dasharray:2 3}
.ng .ng-edge.trail{stroke:var(--fg);stroke-width:3}
.ng path.ng-hit{fill:none;stroke:transparent;stroke-width:12;pointer-events:stroke}
.ng-head.trail path{fill:var(--fg)}.ng-head.dim path{fill:var(--subtle)}
.ng .ng-num{min-width:16px;height:16px;padding:0 4px;box-sizing:border-box;border-radius:var(--radius-pill);background:var(--fg);color:var(--surface);
font:800 12px/16px var(--font-sans);text-align:center}
/* a graph the server described, where the script draws it; until then (and without scripts) it takes no room */
.ng-host[data-drawn]{margin:8px 0;border:1px solid var(--border);border-radius:var(--radius);overflow:hidden}
.ng-host:not([data-drawn])+.ng-key{display:none}
/* ---- a lifecycle drawn: states as boxes, moves as arrows */
.wf-states{display:flex;flex-direction:column;gap:12px;margin:8px 0 16px}
.wf-state{border:1px solid var(--border);border-radius:var(--radius);padding:10px 12px;background:var(--surface)}
.wf-state.wf-entry{border-style:dashed;background:transparent}
.wf-state-head{display:flex;flex-wrap:wrap;gap:8px;align-items:center;font-size:13px}
.wf-work,.wf-do{list-style:none;margin:8px 0 0;padding:0}.wf-work li,.wf-do li{margin:4px 0;font-size:13px}
.wf-edges{list-style:none;margin:10px 0 0;padding:0 0 0 12px;border-left:2px solid var(--border)}
.wf-edge{margin:8px 0}.wf-edge-head{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.wf-edge-name{font-weight:600;border:1px solid var(--border-bold);border-radius:var(--radius-md);padding:1px 8px;background:var(--raised)}
.wf-arrow{color:var(--subtle)}.wf-cond{font-size:12px;margin-top:4px}.wf-cond code,.wf-state code{font-size:11px;word-break:break-word}
.wf-work{list-style:none;margin:8px 0 0;padding:0;font-size:13px}.wf-work li,.wf-do li{margin:2px 0}
.wf-says{display:block;color:var(--subtle)}
.wf-do{padding-left:12px}
dialog.form-modal.wide{width:min(1120px,calc(100vw - 32px))}
.lc-key.came{height:0;border-top:3px solid var(--fg)}.lc-key.faint{background:var(--sunken);border:1px dashed var(--border-bold)}
.wf-mark{font-size:12px;line-height:16px;color:var(--subtle);border:1px solid var(--border);border-radius:var(--radius-sm);padding:0 4px}
.wf-mark.now{color:var(--brand);border-color:var(--brand)}
.lc-moves .wf-state:not(.visited)>.wf-state-head .loz{background:transparent;color:var(--subtle);border:1px dashed var(--border-bold)}.wf-edge.taken>.wf-edge-head .wf-edge-name{font-weight:700}
.lc-key{display:inline-block;width:18px;height:10px;vertical-align:middle;margin:0 4px 0 12px;border-radius:2px}
.lc-key:first-child{margin-left:0}
.lc-key.cur{border:3px solid var(--link)}.lc-key.here{height:0;border-top:3px solid var(--brand)}
.lc-key.auto{height:0;border-top:2px dotted var(--ki-automation)}
.lc-moves tr.here td{background:var(--selected-bg)}
.activity{list-style:none;padding:0;margin:0}.activity li{display:flex;gap:8px;padding:8px 0;border-bottom:1px solid var(--border)}
.activity li:last-child{border-bottom:0}.activity .body{flex:1;min-width:0}
.activity .meta{font-size:12px;line-height:16px;color:var(--subtlest)}
.subtasks{border:1px solid var(--border);border-radius:var(--radius);background:var(--surface)}
.subtasks .row{display:flex;align-items:center;gap:8px;padding:8px 12px;border-bottom:1px solid var(--border)}
.subtasks .row:last-child{border-bottom:0}.subtasks .row:hover{background:var(--neutral)}
.subtasks .row .t{flex:1;min-width:0}.subtasks .row.skipped{color:var(--subtle)}

/* ---- workflow diagram */
.flowwrap{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);overflow:auto}
.flowwrap svg{display:block;margin:0 auto}
.legend-fold summary{min-height:32px;margin:0 4px;font-size:12px;line-height:32px;color:var(--subtle);cursor:pointer}
@media (min-width:641px){.legend-fold summary{display:none}}
.legend{display:flex;flex-wrap:wrap;gap:16px;font-size:12px;line-height:16px;color:var(--subtle);margin:8px 4px}
.legend span{display:inline-flex;align-items:center;gap:4px}
.legend .ki{display:inline-grid;gap:0}  /* a key's letter stands in the middle of its badge */
.board-legend{margin:8px 4px;font-size:12px;color:var(--subtle)}.board-legend ul{display:flex;flex-wrap:wrap;gap:6px 16px;margin:6px 0;padding:0}
.board-legend li{display:inline-flex;align-items:center;gap:4px}

/* ---- workflow editor */
.ed-tabs{display:flex;gap:4px;border-bottom:2px solid var(--border);margin-bottom:12px}
.ed-tabs button,.ed-tabs [role=tab]{background:transparent;color:var(--subtle);border-radius:var(--radius-md) var(--radius-md) 0 0;height:32px;padding:4px 8px;
margin-bottom:-2px;box-shadow:inset 0 -2px 0 transparent}
.ed-tabs button:hover,.ed-tabs [role=tab]:hover{background:transparent;color:var(--fg);box-shadow:inset 0 -2px 0 var(--border-bold)}
.ed-tabs button.on,.ed-tabs [aria-selected=true]{color:var(--selected-fg);box-shadow:inset 0 -2px 0 var(--selected-fg)}
.ed{min-width:0}
.ed-tools{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:8px}
.ed-gates{list-style:none;margin:8px 0 0;padding:0}.ed-gates>li{display:flex;gap:4px;align-items:flex-start;margin:0 0 8px;padding:8px 8px 8px 12px;border:1px solid var(--border);border-radius:var(--radius)}
.ed-gates details{flex:1;min-width:0}.ed-gates summary{cursor:pointer;line-height:24px;overflow-wrap:anywhere}.ed-gates details>small{display:block}
.ed-gates details[open]{padding-bottom:8px}.ed-gates .ed-gates{padding-left:12px}
.ed-fields{width:100%;margin:8px 0}.ed-fields td,.ed-fields th{padding:4px}
.ed-fields tr:hover>td{background:transparent}
.ed-fields input,.ed-fields select{margin:0;font-size:14px}
.ed-bar{position:sticky;bottom:0;margin-top:16px;background:var(--overlay);border-radius:var(--radius);padding:12px 16px;display:flex;
flex-wrap:wrap;gap:8px 12px;align-items:center;box-shadow:var(--shadow-overlay)}
.ed-bar:has(.ed-problems){position:static}
.ed-bar .status{flex:1;min-width:min(220px,100%)}.ed-bar input{width:auto;flex:1;min-width:min(200px,100%);margin:0}
.wf-naming{display:flex;gap:8px;flex-wrap:wrap;align-items:center}.wf-naming[hidden]{display:none}.wf-naming select{width:auto;margin:0}
.wf-naming button{white-space:normal;height:auto;min-height:32px;padding-top:6px;padding-bottom:6px;line-height:1.35}
.ed-problems{margin:4px 0 0;padding-left:16px;color:var(--danger-fg)}.ed-type{margin:4px 0 0}
.ed-bar:has(.ed-type) .status{flex:2}
@media (max-width:640px){.ed-bar:has(.ed-type){position:static}}
.ed-go{all:unset;cursor:pointer;vertical-align:top;text-decoration:underline;overflow-wrap:anywhere}
.ed-go:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
.bad-json{border-color:var(--danger)!important}

/* ---- the record type builder: the form, and what modules added beside it (read only) */
.fb-layout{display:grid;grid-template-columns:minmax(0,1fr) minmax(220px,300px);gap:16px;align-items:start}
.fb-layout>.card,.fb-main>.card{margin:0}.fb-main{display:flex;flex-direction:column;gap:12px;min-width:0}
.fb-aside{position:sticky;top:72px}.fb-aside h2{margin:0 0 4px;font-size:16px}
.fb-module{border-top:1px solid var(--border);padding-top:8px;margin-top:8px}.fb-module h3{font-size:14px;margin:0 0 4px}
.fb-mod-fields{margin:0 0 8px;padding-left:16px}.fb-mod-fields li{margin:2px 0}
.fb-module pre.code{max-height:240px;overflow:auto;font-size:12px}
form.fb h2.fb-h{margin:8px 0 0;font-size:16px;line-height:20px}
form.fb h3.fb-h3{margin:4px 0 0;font-size:14px}
#type-draft~.card .actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}
.fb-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(180px,100%),1fr));gap:8px 12px;align-items:start}
.fb-grid>.field{margin:0}.fb-req{align-self:end;padding-bottom:6px}
.fb-fd{border:1px solid var(--border);border-radius:var(--radius);padding:4px 12px;display:flex;flex-wrap:wrap;gap:4px 8px;align-items:center;scroll-margin-top:72px}
.fb-fd>details{flex:1 1 280px;min-width:0}.fb-fd>details>summary{cursor:pointer;padding:6px 0;overflow-wrap:anywhere}
.fb-fd>details[open]{flex-basis:100%}.fb-fd[aria-invalid=true]{border-color:var(--danger)}
.fb-body{display:flex;flex-direction:column;gap:8px;padding:4px 0 8px}
.fb-fd>.fb-row-actions{margin-left:auto}
fieldset.fb-field,fieldset.fb-part{border:1px solid var(--border);border-radius:var(--radius);margin:0;padding:8px 12px 12px;
min-width:0;display:flex;flex-direction:column;gap:8px;scroll-margin-top:72px}
fieldset.fb-field>legend,fieldset.fb-part>legend{padding:0 4px;font-weight:600;font-size:14px;color:var(--fg)}
fieldset.fb-field[aria-invalid=true]{border-color:var(--danger)}
fieldset.fb-chips{margin:0}fieldset.fb-chips[aria-invalid=true]{outline:2px solid var(--danger);outline-offset:4px;border-radius:var(--radius)}
.fb-kept:not(:has(input[value="record"]:checked)) .fb-kept-types{display:none}.fb-when[hidden]{display:none}.fb-when{display:flex;flex-direction:column;gap:8px}
.fb-row-actions{justify-content:flex-end}
.fb-errors{margin:0;padding:4px 8px 4px 24px;border-radius:var(--radius);background:var(--danger-bg);color:var(--danger-fg);font-size:13px}
.fb-more,.fb-note{margin:0;font-size:12px;overflow-wrap:anywhere}
.fb-keep pre.code{font-size:12px;overflow:auto}
@media (max-width:900px){.fb-layout{grid-template-columns:minmax(0,1fr)}.fb-aside{position:static}}

/* ---- narrow screens: side panel first, single column, 16px gutter */
@media (max-width:900px){
  .shell.has-subnav{grid-template-columns:minmax(0,1fr)}
  .subnav{position:static;height:auto;max-height:40vh;border-right:0;border-bottom:1px solid var(--border)}
  .owner-rail{display:flex;gap:4px;overflow-x:auto;padding:8px 16px;max-height:none}
  .owner-rail .sec{display:none}.owner-rail ul{display:contents}
  .owner-rail a{white-space:nowrap;border:1px solid var(--border);border-radius:16px;padding:2px 10px}
  .shell{grid-template-columns:minmax(0,1fr)}
  .side{display:none;position:fixed;top:56px;left:0;width:min(280px,100vw);z-index:30;box-shadow:var(--shadow-overlay)}
  .side.open{display:block}
  .menu-toggle{display:grid;border:0;background:none;padding:0;place-items:center;width:32px;height:32px;border-radius:var(--radius-md);cursor:pointer;color:var(--subtle)}
  .menu-toggle:hover{background:var(--neutral-hover)}
  .top form.search{display:none}
  .me .name{display:none}
  main{padding:16px 16px 32px}
  .issue{grid-template-columns:minmax(0,1fr)}
  .issue-side,.issue>.details{order:-1;position:static}
  .issue.wide>.issue-side{order:1}
  .details{position:static}
}
/* the organization calendar: a column per member per day, rows of slots; a list on a phone */
.cal-bar{display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;justify-content:space-between;margin:0 0 12px}
.cal-nav,.cal-views,.cal-who{display:flex;gap:4px;align-items:center;margin:0}
.cal-who select{width:auto;margin:0}.cal-who label{margin:0}
.cal-title{font-size:16px;line-height:20px;margin:0 0 0 8px}
.cal-views .btn.selected{background:var(--selected-bg);color:var(--selected-fg)}
.cal-wrap{overflow-x:auto;position:relative;border:1px solid var(--border);border-radius:var(--radius);background:var(--surface)}
.cal{display:grid;grid-template-columns:52px repeat(var(--cols),minmax(132px,1fr));min-width:min-content}
.cal-corner{border-bottom:1px solid var(--border);background:var(--surface)}
.cal-day{text-align:center;font-weight:600;font-size:13px;padding:6px 4px;border-left:1px solid var(--border);
  border-bottom:1px solid var(--border);background:var(--sunken)}
.cal-day a{color:var(--fg);text-decoration:none}.cal-day.today a{color:var(--brand)}
.cal-day.today{box-shadow:inset 0 -2px 0 var(--brand)}
.cal-who-h{font-size:12px;color:var(--subtle);padding:4px 6px;text-align:center;white-space:nowrap;overflow:hidden;
  text-overflow:ellipsis;border-left:1px solid var(--border);border-bottom:1px solid var(--border)}
.cal-times,.cal-col{display:grid;grid-template-rows:repeat(var(--rows),26px);grid-template-columns:minmax(0,1fr)}
.cal-time{grid-column:1;font-size:11px;color:var(--subtlest);text-align:right;padding:0 6px;transform:translateY(-6px)}
.cal-col{border-left:1px solid var(--border);position:relative}
.cal-col.today{background:color-mix(in srgb,var(--selected-bg) 35%,transparent)}
.cal-col>*{grid-column:1}
.cal-cell,.cal-slot,.cal-off{border-top:1px dotted var(--border)}
.cal-off{background:var(--sunken)}
.cal-slot{display:block;font-size:11px;padding:0 6px;color:transparent;text-decoration:none;line-height:25px}
.cal-slot:hover,.cal-slot:focus-visible{background:var(--selected-bg);color:var(--selected-fg)}
.cal-ev{z-index:1;margin:1px 3px;padding:2px 6px;border-radius:var(--radius-md);font-size:12px;line-height:16px;overflow:hidden;
  background:var(--info-bg);color:var(--fg);border-left:3px solid var(--brand);text-decoration:none;min-height:0;
  white-space:nowrap;text-overflow:ellipsis}
a.cal-ev:hover{background:var(--selected-bg);text-decoration:none}
.cal-ev .t{color:var(--subtle);font-size:11px}.cal-ev .why{color:var(--subtle)}
.cal-ev .st{color:var(--subtlest);font-size:11px}
.cal-ev.busy{background:var(--neutral);border-left-color:var(--border-bold);color:var(--subtle)}
.cal-ev.cancelled{background:transparent;border:1px dashed var(--border-bold);border-left-width:3px;color:var(--subtlest)}
.cal-ev.cancelled b,.cal-ev.cancelled .why{text-decoration:line-through}
.cal-now{z-index:2;height:2px;align-self:start;margin-top:calc(var(--f) * 26px);background:var(--danger);
  pointer-events:none;position:relative}
.cal-now::before{content:"";position:absolute;left:-4px;top:-3px;width:8px;height:8px;border-radius:50%;
  background:var(--danger)}
.cal-list{display:none}
.cal-listday{margin:0 0 16px}.cal-listday h3{font-size:14px;margin:0 0 6px}
.cal-listday li{display:flex;flex-direction:column;gap:2px;padding:4px 0}
.cal-listday .cal-ev{margin:0;display:block;white-space:normal}.cal-listday .who{font-size:12px}
.cal-free{display:flex;flex-wrap:wrap;gap:4px;align-items:center}
.cal-legend{font-size:12px;margin-top:8px}
.cal-col>.cal-ev[style*="--lanes"]{width:calc(100% / var(--lanes) - 4px);margin-left:calc(var(--lane) * 100% / var(--lanes) + 2px);
  margin-right:0;box-sizing:border-box}
.cal-ev.over{box-shadow:inset 0 0 0 1px var(--danger)}
.cal-key{display:inline-block;width:12px;height:10px;border-radius:2px;vertical-align:-1px}
.cal-key.over{box-shadow:inset 0 0 0 1px var(--danger);background:var(--danger-bg)}
.booking-when{font-size:14px;margin:0}
@media (max-width:600px){.cal-wrap{display:none}.cal-list{display:block}.cal-title{margin:0;flex-basis:100%}}
@media (max-width:480px){
  main table:not(.kv){display:block;overflow-x:auto;white-space:nowrap;position:relative}
  .top{gap:4px;padding:0 8px}
  .logo span:not(.mark){display:none}
  .board{grid-auto-columns:minmax(240px,85vw)}
}
""")

# Nova's mark, the browser tab's icon: a nova drawn as a cartoon (a pink shock ring round blue layers and a white core,
# tilted, on a starry sky), in the rounded square the tab and the sign-in page show. It is one file, nova/web/mark/nova.svg,
# served at /static/nova.svg. deploy/tapas/nova-card.svg is the same nova drawn wider for the app's card in Tapas, and
# nova-card.jpg its picture.
MARK_DIR = Path(__file__).parent / "mark"
ICON_SVG = (MARK_DIR / "nova.svg").read_text()

ICONS = {
    "search": '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>',
    "deleted": '<path d="M5 7h14M10 7V5h4v2M7 7l1 12h8l1-12"/>',
    "inbox": '<path d="M3 13h5l1.5 3h5L16 13h5"/><path d="M5 5h14l2 8v6H3v-6z"/>',
    "board": '<rect x="3" y="4" width="5" height="16" rx="1"/><rect x="10" y="4" width="5" height="11" rx="1"/>'
             '<rect x="17" y="4" width="4" height="7" rx="1"/>',
    "list": '<path d="M8 6h13M8 12h13M8 18h13"/><circle cx="4" cy="6" r="1"/><circle cx="4" cy="12" r="1"/>'
            '<circle cx="4" cy="18" r="1"/>',
    "people": '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.8-3.6 3.4-5.5 6.5-5.5s5.7 1.9 6.5 5.5"/>'
              '<path d="M16 4.6a3.5 3.5 0 0 1 0 6.8M18 14.8c1.8.8 3 2.6 3.5 5.2"/>',
    "calendar": '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
    "flow": '<rect x="2" y="9" width="6" height="6" rx="1"/><rect x="16" y="3" width="6" height="6" rx="1"/>'
            '<rect x="16" y="15" width="6" height="6" rx="1"/><path d="M8 12h4M12 6v12M12 6h4M12 18h4"/>',
    "team": '<circle cx="12" cy="8" r="4"/><path d="M4 21c1-4 4.4-6 8-6s7 2 8 6"/>',
    "track": '<path d="M4 6h10M4 12h16M4 18h12"/><path d="M18 3l3 3-3 3"/>',
    "outbox": '<path d="M4 4h16v12H4z"/><path d="M4 4l8 7 8-7"/><path d="M8 20h8"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "back": '<path d="M20 12H5M11 6l-6 6 6 6"/>',
    "records": '<path d="M6 3h9l4 4v14H6z"/><path d="M14 3v5h5M9 13h7M9 17h7"/>',
    "module": '<rect x="3" y="3" width="8" height="8" rx="1"/><rect x="13" y="3" width="8" height="8" rx="1"/>'
              '<rect x="3" y="13" width="8" height="8" rx="1"/><path d="M17 13v8M13 17h8"/>',
    "block": '<path d="M12 2l9 5v10l-9 5-9-5V7z"/><path d="M3 7l9 5 9-5M12 12v10"/>',
    "code": '<path d="M9 8l-5 4 5 4M15 8l5 4-5 4"/>',
    "skill": '<path d="M12 3l2.3 5.4 5.7.5-4.3 3.8 1.3 5.6L12 15.4 7 18.3l1.3-5.6L4 8.9l5.7-.5z"/>',
    "access": '<path d="M12 3l8 3v6c0 4.5-3.4 8-8 9-4.6-1-8-4.5-8-9V6z"/><path d="M9 12l2 2 4-4"/>',
    "settings": '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1'
                'M4.9 19.1L7 17M17 7l2.1-2.1"/>',
    "gate": '<path d="M4 21V6M20 21V6M4 10h16M4 16h16M9 10v6M15 10v6"/>',
    # one icon for one meaning: these keep the settings, the views, the filters and the charts from sharing a picture
    "organization": '<path d="M4 21V5l8-2v18"/><path d="M12 9h8v12"/><path d="M8 8h1M8 12h1M8 16h1M16 13h1M16 17h1"/>',
    "type": '<path d="M4 4h8l8 8-8 8-8-8z"/><circle cx="9" cy="9" r="1.2"/>',
    "setup": '<path d="M4 8l8-4 8 4-8 4-8-4z"/><path d="M4 12l8 4 8-4M4 16l8 4 8-4"/>',
    "stages": '<circle cx="4" cy="12" r="2"/><circle cx="12" cy="12" r="2"/><circle cx="20" cy="12" r="2"/><path d="M6 12h4M14 12h4"/>',
    "structure": '<rect x="9" y="3" width="6" height="5" rx="1"/><rect x="3" y="16" width="6" height="5" rx="1"/>'
                 '<rect x="15" y="16" width="6" height="5" rx="1"/><path d="M12 8v4M6 16v-4h12v4"/>',
    "view": '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    "screen": '<rect x="3" y="4" width="18" height="16" rx="1.5"/><path d="M3 9h18M9 4v5M7 13h10M7 16.5h6"/>',
    "plug": '<path d="M9 3v5M15 3v5M6 8h12v4a6 6 0 0 1-12 0z"/><path d="M12 18v3"/>',
    "chart": '<path d="M4 20V4M4 20h16"/><path d="M8 16v-4M12 16V8M16 16v-6"/>',
    "filter": '<path d="M3 5h18l-7 8v6l-4 2v-8z"/>',
    "tag": '<path d="M3 12V4h8l10 10-8 8z"/><circle cx="7.5" cy="8.5" r="1.5"/>',
    "rights": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18M9 4v16"/><path d="M12 15l1.6 1.6L17 13"/>',
    "key": '<circle cx="8" cy="15" r="4"/><path d="M11 12l9-9M16 7l3 3M14 9l2 2"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.5 2.7 3.8 5.7 3.8 9s-1.3 6.3-3.8 9c-2.5-2.7-3.8-5.7-3.8-9S9.5 5.7 12 3z"/>',
    # what a space is set up by: the records it offers, the workflows and the screens they have there
    "linked": '<path d="M10 13a4 4 0 0 0 6 .4l3-3a4 4 0 0 0-5.7-5.7L12 6M14 11a4 4 0 0 0-6-.4l-3 3a4 4 0 0 0 5.7 5.7L12 18"/>',
    "offered": '<path d="M4 3h10l5 5v13H4z"/><path d="M14 3v5h5M8 14.5l2.5 2.5 4.5-5"/>',
    "followed": '<rect x="3" y="3" width="7" height="6" rx="1"/><rect x="14" y="15" width="7" height="6" rx="1"/>'
                '<path d="M10 6h5.5a2 2 0 0 1 2 2v4M15 9.5l2.5 2.5L20 9.5"/>',
    "shown": '<rect x="3" y="4" width="18" height="13" rx="1.5"/><path d="M12 17v4M8 21h8M8.5 10.5l2.5 2.5 4.5-5"/>',
    "permitted": '<rect x="5" y="10" width="14" height="10" rx="1.5"/><path d="M8 10V7a4 4 0 0 1 8 0v3M9.5 15l2 2 3.5-4"/>',
    "locked": '<rect x="5" y="10" width="14" height="10" rx="1.5"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/>',   # (a limit on who may see it)
    "sliders": '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>',
}

JS = r"""
(function () {
"use strict";
function el(tag, attrs, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") n.className = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (k === "value") n.value = v;
    else if (k === "checked") n.checked = !!v;
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids.flat(3)) if (c !== null && c !== undefined && c !== false)
    n.append(c.nodeType ? c : document.createTextNode(String(c)));
  return n;
}
// What is pressed stays where it is until it is let go. Leaving a box by a press says ``change`` between the button going down and up: a
// part drawn again then takes away what is under the pointer, and no click follows. ``whenLetGo(f)`` runs ``f`` now, or, while the
// mouse is down (a finger's tap says the same events), just after it is let go and its click has been answered.
let mouseDown = false;
const later = new Set();
function whenLetGo(f) { if (mouseDown) later.add(f); else f(); }
function letGo() {
  if (!mouseDown) return;
  mouseDown = false;
  setTimeout(() => { if (mouseDown) return; const due = [...later]; later.clear(); due.forEach((f) => f()); });  // after the click
}
for (const [type, hear] of Object.entries({
  mousedown: (ev) => { if (ev.button === 0) mouseDown = true; }, mouseup: letGo, dragend: letGo, contextmenu: letGo,
  mousemove: (ev) => { if (!(ev.buttons & 1)) letGo(); },  // let go where the page did not hear of it (over a list the browser drew)
  change: (ev) => { if (ev.target.tagName === "SELECT") letGo(); } }))  // a choice made: that press is over
  window.addEventListener(type, (ev) => { if (ev.isTrusted) hear(ev); }, true);  // the person's own, never a script's
window.addEventListener("blur", letGo);
let measureCtx;
function textWidth(t, font) {  // as the browser draws it (a canvas measures it), else a fair guess
  if (measureCtx === undefined) { try { measureCtx = document.createElement("canvas").getContext("2d"); } catch (e) { measureCtx = null; } }
  if (!measureCtx) return String(t).length * 6.6;
  measureCtx.font = font;
  return measureCtx.measureText(String(t)).width;
}
// a text too long for its place is cut after the last whole word that fits, never in the middle of one (unless a
// single word is longer than the place); the whole of it is in the box's title
function fit(t, w, font) {  // the whole words of t that fit in w pixels, with … when some are left out
  t = String(t == null ? "" : t);
  if (textWidth(t, font) <= w) return t;
  const words = t.split(/\s+/);
  let out = "";
  for (const word of words) {
    const next = out ? out + " " + word : word;
    if (textWidth(next + "…", font) > w) break;
    out = next;
  }
  if (!out) {  // one word longer than the place: only then is a word cut
    out = words[0];
    while (out.length > 1 && textWidth(out + "…", font) > w) out = out.slice(0, -1);
  }
  return out.replace(/[\s·,;:—–-]+$/, "") + "…";
}
function wrapText(t, w, font, max) {  // t in lines of whole words, at most max of them (the last shortened if need be)
  const words = String(t == null ? "" : t).split(/\s+/).filter(Boolean), lines = [];
  let cur = "";
  for (let i = 0; i < words.length; i++) {
    const next = cur ? cur + " " + words[i] : words[i];
    if (!cur || textWidth(next, font) <= w) { cur = next; continue; }
    lines.push(cur);
    if (lines.length === max - 1) { cur = words.slice(i).join(" "); break; }
    cur = words[i];
  }
  if (cur || !lines.length) lines.push(fit(cur, w, font));
  return lines;
}
const FONT = (size, weight) => `${weight} ${size}px 'Geist Variable', system-ui, sans-serif`;

// ------------------------------------------------------------------ confirmation dialog (instead of confirm())
let dlg = null;
function confirmDialog() {
  if (dlg) return dlg;
  const title = el("h2", { id: "nova-confirm-title" }), body = el("p", { id: "nova-confirm-msg", class: "modal-body" });
  const cancel = el("button", { type: "submit", value: "cancel", class: "subtle", autofocus: true }, "Cancel");
  const ok = el("button", { type: "submit", value: "ok", class: "primary" }, "Confirm");
  const d = el("dialog", { class: "modal", "aria-labelledby": "nova-confirm-title", "aria-describedby": "nova-confirm-msg" },
    el("form", { method: "dialog" }, title, body, el("div", { class: "modal-actions" }, cancel, ok)));
  d.addEventListener("click", (ev) => { if (ev.target === d) d.close("cancel"); });  // a click on the backdrop cancels
  document.body.append(d);
  dlg = { d, title, body, cancel, ok };
  return dlg;
}
// Resolves true when the person confirms; Escape, Cancel or the backdrop resolve false. Focus goes back to the trigger.
function askConfirm(trigger, message, o) {
  o = o || {};
  const { d, title, body, cancel, ok } = confirmDialog();
  title.textContent = o.title || "Are you sure?";
  body.textContent = message;
  ok.textContent = o.label || "Confirm";
  ok.className = o.danger ? "danger" : "primary";
  d.returnValue = "";
  return new Promise((resolve) => {
    d.addEventListener("close", () => {
      if (trigger && trigger.isConnected) trigger.focus();
      resolve(d.returnValue === "ok");
    }, { once: true });
    d.showModal();
    cancel.focus();
  });
}
window.askConfirm = askConfirm;
function confirmOptions(...nodes) {
  const has = (a) => nodes.some((n) => n && n.hasAttribute(a));
  const get = (a) => { for (const n of nodes) if (n && n.getAttribute(a)) return n.getAttribute(a); return null; };
  return { danger: has("data-confirm-danger"), title: get("data-confirm-title"), label: get("data-confirm-label") };
}
const confirmed = new WeakSet();  // triggers that were just confirmed and are being replayed
// <textarea data-check="/api/..." data-status="id">: checked against the hub as you type.
document.querySelectorAll("textarea[data-check]").forEach((t) => {
  const s = document.getElementById(t.dataset.status);
  let timer;
  async function check() {
    try {
      const r = await fetch(t.dataset.check, { method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({ source: t.value }) });
      if (r.status === 401) { s.textContent = "Sign in again to check this."; return; }
      const j = await r.json();
      s.textContent = "";
      if (!r.ok && !(j.problems && j.problems.length)) { s.textContent = "Nova could not check this: " + (j.error || r.status); return; }
      if (!j.problems || !j.problems.length) {
        const ok = document.createElement("span"); ok.className = "loz done"; ok.textContent = "ready";
        s.append(ok, " Nova accepts this."); return;
      }
      const b = document.createElement("span"); b.className = "loz bad";
      b.textContent = j.problems.length + " problem" + (j.problems.length === 1 ? "" : "s");
      const ul = document.createElement("ul"); ul.className = "ed-problems";
      for (const p of j.problems) { const li = document.createElement("li"); li.textContent = p; ul.append(li); }
      s.append(b, ul);
    } catch (e) { s.textContent = "Could not reach Nova to check."; }
  }
  t.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(check, 500); });
  if (t.value.trim() && !s.dataset.checked) check();
});
// A new document's file: "Attach a completed file" shows the file box; a blank kind hides it (delegated, for a form in a dialog).
document.addEventListener("change", (ev) => {
  const sel = ev.target.closest && ev.target.closest("select[data-attach-choice]");
  const box = sel && sel.closest("[data-attach]").querySelector("[data-attach-box]");
  if (!box) return;
  box.hidden = sel.value !== "attach";
  if (box.hidden) box.querySelectorAll("input[type=file]").forEach((i) => { i.value = ""; });
});
// An agent profile's model: choosing one the organization has not yet listed for the agent says where its work would go.
document.querySelectorAll("select[data-asks-note]").forEach((sel) => {
  const note = document.getElementById(sel.dataset.asksNote);
  const sync = () => {
    const asks = sel.selectedOptions[0] ? sel.selectedOptions[0].dataset.asks || "" : "";
    note.textContent = asks;
    note.hidden = !asks;
  };
  sel.addEventListener("change", sync);
  sync();
});
// The record type builder: a field's choices and its target show for the types that use them.
document.querySelectorAll("select[data-fb-type]").forEach((sel) => {
  const row = sel.closest(".fb-field");
  sel.addEventListener("change", () => row.querySelectorAll("[data-fb-for]").forEach((box) => {
    if (box.dataset.fbFor.split(" ").includes(sel.value)) box.hidden = false;
    else if (!box.querySelector("input:checked, option:checked:not([value=''])")) box.hidden = true;
  }));
});
// "Named by" offers the fields as they are written on the form, and says in a sentence what its choice means.
document.querySelectorAll("select[data-fb-title]").forEach((sel) => {
  const form = sel.form, said = form.querySelector("[data-fb-called]"), one = sel.dataset.one;
  const mine = new Map();   // the option of each field's row, so a renamed field stays chosen
  form.querySelectorAll('[name^="f."][name$=".name"]').forEach((n) => {
    const o = [...sel.options].find((x) => x.value === n.value);
    if (n.value && o) mine.set(n.name, o);
  });
  form.addEventListener("input", (ev) => {
    const m = /^f\.(\d+)\.(name|label|type)$/.exec(ev.target.name || "");
    if (!m) return;
    const at = (k) => form.querySelector(`[name="f.${m[1]}.${k}"]`);
    const key = `f.${m[1]}.name`, name = at("name").value.trim(), label = at("label"), type = at("type");
    let o = mine.get(key);
    if (!name || (type && type.value === "table")) { if (o) { o.remove(); mine.delete(key); } return; }
    if (!o) { o = new Option(); sel.append(o); mine.set(key, o); }
    o.value = name;
    o.text = (label && label.value.trim()) || (name[0].toUpperCase() + name.slice(1).replace(/_/g, " "));
  });
  sel.addEventListener("change", () => {
    const by = [...sel.selectedOptions].map((o) => "its " + o.text[0].toLowerCase() + o.text.slice(1));
    said.textContent = by.length ? `${one[0].toUpperCase() + one.slice(1)} is called by ${by.join(" and ")}.` : "No field is picked.";
  });
});
// A list's filter form: the field chosen shows its own list to pick the value from (the records, or the options), in
// place of the box to type in; a field with none keeps the box.
function filterFields(root) {
  root.querySelectorAll("select[data-filter-field]").forEach((sel) => {
  if (sel.dataset.ready) return;
  sel.dataset.ready = "1";
  const form = sel.form, text = form.querySelector("[data-filter-text]");
  const sync = () => {
    let shown = false;
    form.querySelectorAll("[data-filter-pick]").forEach((box) => {
      const on = box.dataset.filterPick === sel.value;
      box.hidden = !on; box.querySelector("select").disabled = !on;
      shown = shown || on;
    });
    if (text) { text.hidden = shown; text.querySelector("input").disabled = shown; }
  };
  sel.addEventListener("change", sync);
  sync();
  });
}
// A column longer than the window: its lit link is in sight (the page itself stays put). ``over``: how much of the column's top
// something in it covers.
function inSight(col, on, over = 0) {
  if (!on || col.scrollHeight <= col.clientHeight) return;
  const s = col.getBoundingClientRect(), a = on.getBoundingClientRect();
  if (a.top < s.top + over || a.bottom > s.bottom) col.scrollTop += a.top - s.top - (s.height - a.height) / 2;
}
window.NovaInSight = inSight;
function litInSight() {   // (the panel of the spaces stays as far down as it was: outline_assets.py, keeping)
  const side = document.getElementById("side");
  if (side && !side.querySelector(".ot-panel")) inSight(side, side.querySelector("a.nav.on"));
}
litInSight();
// The narrow-screen menu: a real button, so it is reachable and announced.
document.addEventListener("click", (ev) => {
  const b = ev.target.closest(".menu-toggle");
  if (!b) return;
  const side = document.getElementById(b.getAttribute("aria-controls"));
  const open = b.getAttribute("aria-expanded") !== "true";
  b.setAttribute("aria-expanded", String(open));
  if (side) side.classList.toggle("open", open);
  if (open) litInSight();
});
// A button with data-confirm, inside a form or not.
document.addEventListener("click", (ev) => {
  const b = ev.target.closest && ev.target.closest("button[data-confirm]");
  if (!b || b.disabled) return;
  if (confirmed.has(b)) { confirmed.delete(b); return; }
  const f = b.form, submits = f && (b.type || "submit") === "submit";
  if (submits && !b.formNoValidate && !f.noValidate && !f.checkValidity()) return;  // let the browser show what is missing
  ev.preventDefault(); ev.stopImmediatePropagation();
  const o = confirmOptions(b, f);
  if (!o.label) o.label = b.textContent.trim() || null;
  askConfirm(b, b.getAttribute("data-confirm"), o).then((yes) => {
    if (!yes) return;
    if (submits) { confirmed.add(f); f.requestSubmit(b); confirmed.delete(f); } else { confirmed.add(b); b.click(); confirmed.delete(b); }
  });
}, true);
// "Not now" beside "Learn this" (nova/web/learn_pages.py): sent without leaving the page, so that what is typed in it stays, and taken
// before anything else reads the submit (a dialog's own send). Without this script the form posts and leads back.
document.addEventListener("submit", async (ev) => {
  const form = ev.target.closest && ev.target.closest("[data-learn-this] form");
  if (!form) return;
  ev.preventDefault();
  ev.stopPropagation();
  const box = form.closest("[data-learn-this]"), said = box.querySelector("[role=status]");
  try {
    const res = await fetch(form.action, { method: "POST", body: new URLSearchParams(new FormData(form)), credentials: "same-origin", headers: { "X-Modal": "1" } });
    if (!res.ok) throw new Error(res.status);
  } catch (e) { said.textContent = "Not put away. Try again."; return; }
  box.querySelector("a").remove();
  form.remove();
  said.textContent = "Put away.";
  box.tabIndex = -1;
  box.focus();
}, true);

// A form with data-confirm, whichever way it is submitted.
document.addEventListener("submit", (ev) => {
  const f = ev.target;
  if (!(f instanceof HTMLFormElement)) return;
  if (confirmed.has(f)) { confirmed.delete(f); return; }
  if (!f.hasAttribute("data-confirm")) return;
  const sub = ev.submitter || null;
  ev.preventDefault(); ev.stopPropagation();  // the form's own submit handlers run on the confirmed replay
  const o = confirmOptions(sub, f);
  if (!o.label && sub) o.label = sub.textContent.trim() || null;
  askConfirm(sub || f.querySelector("button, [type=submit]"), f.getAttribute("data-confirm"), o).then((yes) => {
    if (!yes) return;
    confirmed.add(f);
    if (sub && sub.form === f) f.requestSubmit(sub); else f.requestSubmit();
    confirmed.delete(f);  // requestSubmit dispatches synchronously; never leave a stale pass behind
  });
}, true);
// A form posts once: a second press (or Enter) while it is being sent does nothing, and its buttons say so, so
// pressing Start twice never starts two of anything. The button that was pressed says "Working…" (with the spinner the
// journey's live lines use) until the answer comes, for an answer can take seconds: a button that only greys looks
// like nothing happened. A submit another check stopped (nothing was sent) frees it again; a page brought back
// with the browser's Back, or a post that only downloaded a file, frees it too.
function freeForm(f) {
  delete f.dataset.sending; delete f.dataset.posted; f.removeAttribute("aria-busy");
  f.querySelectorAll("button[data-was-enabled]").forEach((b) => { b.disabled = false; b.removeAttribute("data-was-enabled"); });
  f.querySelectorAll("button[data-idle-label]").forEach((b) => { b.innerHTML = b.dataset.idleLabel; delete b.dataset.idleLabel; });
}
function sayWorking(f, sub) {
  const b = sub && sub.form === f && sub.tagName === "BUTTON" ? sub : f.querySelector("button:not([type=button])");
  if (!b || b.dataset.idleLabel !== undefined) return;
  b.dataset.idleLabel = b.innerHTML;
  b.innerHTML = '<span class="jr-spin" aria-hidden="true"></span> Working…';
}
document.addEventListener("submit", (ev) => {
  const f = ev.target;
  if (!(f instanceof HTMLFormElement) || ev.defaultPrevented || (f.getAttribute("method") || "").toLowerCase() !== "post") return;
  if (f.dataset.sending) { ev.preventDefault(); ev.stopImmediatePropagation(); return; }
  f.dataset.sending = "1";
  const sub = ev.submitter || null;
  setTimeout(() => {  // after the post has taken the form's values (a disabled button sends none)
    if (ev.defaultPrevented && !f.dataset.posted) { freeForm(f); return; }
    f.setAttribute("aria-busy", "true");
    sayWorking(f, sub);
    f.querySelectorAll("button:not([type=button]):not([disabled])").forEach((b) => { b.disabled = true; b.setAttribute("data-was-enabled", ""); });
    // a form sent from a dialog stays busy until its answer replaces it, however long that takes; any other may have
    // only downloaded a file, so it is freed after a while
    if (!f.dataset.posted) setTimeout(() => { if (f.isConnected) freeForm(f); }, 15000);
  }, 0);
}, true);
window.addEventListener("pageshow", (ev) => { if (ev.persisted) document.querySelectorAll("form[data-sending]").forEach(freeForm); });
// A form with data-download posts by script and saves the answer as a file: the page stays, says the file is being made
// for as long as it is, and then that the browser has it. With no script the form posts as any other.
document.addEventListener("submit", async (ev) => {
  const f = ev.target;
  if (!(f instanceof HTMLFormElement) || !f.hasAttribute("data-download")) return;
  ev.preventDefault();
  if (f.dataset.posted) return;
  f.dataset.posted = "1";  // busy until the answer is here, however long that takes
  const said = f.querySelector("[data-download-status]");
  said.textContent = "Generating the file. This can take a few minutes: keep this page open.";
  try {
    const got = await fetch(f.getAttribute("action"), { method: "POST", credentials: "same-origin", body: new URLSearchParams() });
    const name = /filename="([^"]+)"/.exec(got.headers.get("Content-Disposition") || "");
    if (!got.ok || !name) throw new Error("not a file");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(await got.blob());
    a.download = name[1];
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 60000);
    said.textContent = "Downloaded " + name[1] + ".";
  } catch (e) {
    said.textContent = "No file was made. Reload the page and try again.";
  }
  freeForm(f);
});

// ------------------------------------------------------------------ avatar menu
function avatarMenu(m) {
  const btn = m.querySelector("button[aria-haspopup]"), menu = m.querySelector("[role=menu]");
  if (!btn || !menu) return;
  const items = () => [...menu.querySelectorAll("[role=menuitem]")];
  items().forEach((x) => (x.tabIndex = -1));
  const isOpen = () => !menu.hidden;
  function open(focus) {
    menu.hidden = false; btn.setAttribute("aria-expanded", "true");
    const it = items();
    if (focus === "first" && it.length) it[0].focus();
    if (focus === "last" && it.length) it[it.length - 1].focus();
  }
  function close(refocus) {
    if (!isOpen()) return;
    menu.hidden = true; btn.setAttribute("aria-expanded", "false");
    if (refocus) btn.focus();
  }
  btn.addEventListener("click", () => (isOpen() ? close(false) : open(btn.matches(":focus-visible") ? "first" : null)));
  btn.addEventListener("keydown", (ev) => {
    if (ev.key === "ArrowDown") { ev.preventDefault(); open("first"); }
    else if (ev.key === "ArrowUp") { ev.preventDefault(); open("last"); }
    else if (ev.key === "Escape") close(true);
  });
  menu.addEventListener("keydown", (ev) => {
    const it = items(), i = it.indexOf(document.activeElement);
    const n = { ArrowDown: (i + 1) % it.length, ArrowUp: (i - 1 + it.length) % it.length, Home: 0, End: it.length - 1 }[ev.key];
    if (n !== undefined && it.length) { ev.preventDefault(); it[n].focus(); }
    else if (ev.key === "Escape") { ev.preventDefault(); close(true); }
    else if (ev.key === "Tab") close(false);
  });
  document.addEventListener("click", (ev) => { if (!m.contains(ev.target)) close(false); });
  document.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && isOpen()) close(true); });
}

// ------------------------------------------------------------------ formatted-text editor
// A Markdown field edited as formatted text. The text box stays the form's value: the editor writes Markdown back
// into it. Everything shown in the editor is built here from Markdown, escaped as the server escapes it, so no HTML
// from a paste or a drop reaches the page as it was.
const MD = (() => {
  const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#x27;");
  const SAFE_URL = /^(https?:\/\/|mailto:|\/(?![\/\\]))[^\s"'<>\\]*$/i;
  const MENTION = /^\[\[([^\[\]\n|]{1,200})(?:\|([^\[\]\n]{1,200}))?\]\]$/;
  const INLINE = /(`[^`\n]+`)|(\[\[[^\[\]\n]{1,400}\]\])|(\[([^\[\]\n]{1,300})\]\(([^()\s]{1,2000})\))|(\*\*([^*\n]+?)\*\*)|(~~([^~\n]+?)~~)|((?<![\w*])\*([^*\s][^*\n]*?)\*(?![\w*]))/g;
  const SEP = /^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?$/;
  const BLOCK = new Set(["P", "DIV", "H1", "H2", "H3", "H4", "H5", "H6", "UL", "OL", "BLOCKQUOTE", "PRE", "HR", "TABLE", "ASIDE"]);

  function mention(source, titles) {
    const bar = source.indexOf("|");
    const target = bar < 0 ? source : source.slice(0, bar), words = bar < 0 ? "" : source.slice(bar + 1);
    return `<span class="mention" contenteditable="false" data-mention="${esc(source)}">${esc(words || titles[target] || target)}</span>`;
  }
  function inline(s, titles, inLink) {
    let out = "", pos = 0, m;
    const re = new RegExp(INLINE.source, "g");
    while ((m = re.exec(s))) {
      out += esc(s.slice(pos, m.index)); pos = re.lastIndex;
      if (m[1]) out += "<code>" + esc(m[1].slice(1, -1)) + "</code>";
      else if (m[2]) {
        const mm = MENTION.exec(m[2]);
        if (!mm) { out += esc(m[2]); continue; }
        const src = mm[1].trim() + (mm[2] && mm[2].trim() ? "|" + mm[2].trim() : "");
        out += inLink ? esc(mm[2] || mm[1]) : mention(src, titles);
      } else if (m[3]) out += SAFE_URL.test(m[5]) && !inLink
        ? `<a href="${esc(m[5])}">${inline(m[4], titles, true)}</a>` : inline(m[4], titles, inLink);
      else if (m[6]) out += "<strong>" + inline(m[7], titles, inLink) + "</strong>";
      else if (m[8]) out += "<del>" + inline(m[9], titles, inLink) + "</del>";
      else out += "<em>" + inline(m[11], titles, inLink) + "</em>";
    }
    return out + esc(s.slice(pos));
  }
  const CALLOUTS = { note: "Note", tip: "Tip", warning: "Warning", important: "Important" };
  function item(x, titles, more) {  // a checklist item when it starts [ ] or [x], as markup.py has it
    more = more || "";
    const t = /^\[( |x|X)\]\s+([\s\S]*)$/.exec(x);
    if (!t) return `<li>${inline(x, titles)}${more}</li>`;
    const done = t[1] !== " ";
    return `<li class="task${done ? " done" : ""}"><span class="box${done ? " done" : ""}" aria-hidden="true">${done ? "✓" : ""}</span>`
      + `<span class="visually-hidden">${done ? "done: " : "to do: "}</span>${inline(t[2], titles)}${more}</li>`;
  }
  // A list, read as markup.py reads it: an item is told by its marker, and a line indented more than its marker is
  // the item's own (words that wrap, a nested list of either kind, more paragraphs, a block of code).
  const ITEM = /^[ \t]*([-*+]|\d{1,3}\.)[ \t]+(.*)$/;
  const MAX_LIST_DEPTH = 12;
  const indent = (l) => { let n = 0; for (const ch of l) { if (ch === " ") n++; else if (ch === "\t") n += 4; else break; } return n; };
  const expand = (l) => " ".repeat(indent(l)) + l.replace(/^[ \t]+/, "");
  const cut = (l, n) => (l.trim() ? l.slice(Math.min(n, l.length - l.replace(/^ +/, "").length)) : "");
  function list(lines, i, titles, depth, nest) {  // [html, the index of the first line after the list]
    const base = indent(lines[i]), ordered = /\d/.test(ITEM.exec(lines[i])[1][0]), items = [], n = lines.length;
    while (i < n) {
      const line = lines[i];
      if (!line.trim()) {
        let j = i;
        while (j < n && !lines[j].trim()) j++;
        const nx = j < n ? ITEM.exec(lines[j]) : null;
        if (j < n && items.length && (indent(lines[j]) > base || (nx && indent(lines[j]) <= base && /\d/.test(nx[1][0]) === ordered))) {
          for (let k = i; k < j; k++) items[items.length - 1][1].push("");
          i = j; continue;
        }
        break;
      }
      const m = ITEM.exec(line);
      if (indent(line) <= base) {
        if (m && /\d/.test(m[1][0]) === ordered) { items.push([m[2], []]); i++; continue; }
        break;
      }
      items[items.length - 1][1].push(expand(line)); i++;
    }
    const tag = ordered ? "ol" : "ul";
    return [`<${tag}>` + items.map(([w, r]) => listItem(w, r, titles, depth, nest)).join("") + `</${tag}>`, i];
  }
  function listItem(words, rest, titles, depth, nest) {
    const first = [words]; let k = 0;
    while (k < rest.length && rest[k].trim() && !ITEM.test(rest[k]) && !rest[k].trimStart().startsWith("```")) first.push(rest[k++].trim());
    const head = first.join(" ");
    rest = rest.slice(k);
    while (rest.length && !rest[rest.length - 1].trim()) rest.pop();
    if (!rest.length) return item(head, titles);
    if (nest >= MAX_LIST_DEPTH) return item([head, ...rest.map((r) => r.trim()).filter(Boolean)].join(" "), titles);
    const d = Math.min(...rest.filter((r) => r.trim()).map(indent));
    return item(head, titles, toHtml(rest.map((r) => cut(r, d)).join("\n"), titles, depth + 1, nest + 1));
  }
  const cells = (line) => line.trim().replace(/^\|+|\|+$/g, "").split(/\|(?![^\[\]\n]*\]\])/).map((c) => c.trim());  // a "|" inside [[ ]] is a link's alias bar, not a cell break

  // Markdown to HTML: the same subset, read the same way, as nova/markup.py. ``blocks``: the same, one
  // top-level element at a time, each with the place in the text it was read from (from, to: UTF-16 offsets), so
  // that an editor can tell which part of the markdown each element on the screen stands for.
  function blocks(text, titles, depth, nest) {
    titles = titles || {}; depth = depth || 0; nest = nest || 0;
    const src = String(text || ""), lines = src.split("\n"), starts = [], out = [];
    for (let k = 0, at = 0; k < lines.length; k++) { starts.push(at); at += lines[k].length + 1; }
    const span = (a, b) => [starts[a], starts[b - 1] + lines[b - 1].length];
    const push = (html, a, b) => { const [from, to] = span(a, Math.min(b, lines.length)); out.push({ html, from, to }); };
    let para = [], pa = 0, pb = 0, i = 0, m;
    const flush = () => { if (para.length) { push("<p>" + para.map((p) => inline(p, titles)).join("<br>") + "</p>", pa, pb); para = []; } };
    while (i < lines.length) {
      const s = lines[i].trim(), a = i;
      if (s.startsWith("```")) {
        flush(); const code = []; i++;
        while (i < lines.length && !lines[i].trim().startsWith("```")) code.push(lines[i++].replace(/\r$/, ""));
        i++; push("<pre><code>" + esc(code.join("\n")) + "</code></pre>", a, i); continue;
      }
      if (!s) { flush(); i++; continue; }
      if ((m = /^(#{1,4})\s+(.*)$/.exec(s)) && m[2].replace(/[\s#]+$/, "")) {
        flush(); const n = Math.max(2, m[1].length); i++;
        push(`<h${n}${m[1].length === 1 ? " data-h1" : ""}>${inline(m[2].replace(/\s+$/, "").replace(/#+$/, "").replace(/\s+$/, ""), titles)}</h${n}>`, a, i); continue;
      }
      if (/^(-{3,}|\*{3,}|_{3,})$/.test(s)) { flush(); i++; push("<hr>", a, i); continue; }
      if (s.startsWith(">")) {
        flush(); const q = [];
        while (i < lines.length && lines[i].trim().startsWith(">")) q.push(lines[i++].trim().slice(1).replace(/^\s+/, ""));
        const call = q.length ? /^\[!(note|tip|warning|important)\]$/i.exec(q[0].trim()) : null;
        if (call) q.shift();
        const inner = depth < 4 ? toHtml(q.join("\n"), titles, depth + 1, nest)
          : "<p>" + q.filter(Boolean).map((x) => inline(x, titles)).join("<br>") + "</p>";
        if (call) { const k = call[1].toLowerCase();
          push(`<aside class="callout ${k}" role="note"><p class="callout-title">${CALLOUTS[k]}</p>${inner}</aside>`, a, i); }
        else push("<blockquote>" + inner + "</blockquote>", a, i);
        continue;
      }
      if (s.startsWith("|") && i + 1 < lines.length && SEP.test(lines[i + 1].trim())) {
        flush(); const head = cells(s); i += 2; const rows = [];
        while (i < lines.length && lines[i].trim().startsWith("|")) rows.push(cells(lines[i++]));
        push("<table><thead><tr>" + head.map((c) => `<th>${inline(c, titles)}</th>`).join("") + "</tr></thead><tbody>"
          + rows.map((r) => "<tr>" + r.map((c) => `<td>${inline(c, titles)}</td>`).join("") + "</tr>").join("") + "</tbody></table>", a, i);
        continue;
      }
      if (ITEM.test(s)) {
        flush(); const [html, end] = list(lines.slice(i).map((l) => l.replace(/\r$/, "")), 0, titles, depth, nest); i += end;
        push(html, a, i);
        continue;
      }
      if (!para.length) pa = i;
      para.push(s); i++; pb = i;
    }
    flush();
    return out;
  }
  function toHtml(text, titles, depth, nest) {
    return blocks(text, titles, depth, nest).map((b) => b.html).join("");
  }

  // HTML (the editor's, or a paste's) to Markdown. Whatever it doesn't know keeps only its words.
  function inlineMd(node) {
    let s = "";
    for (const c of node.childNodes) {
      if (c.nodeType === 3) { s += c.nodeValue.replace(/ /g, " ").replace(/\n/g, " "); continue; }
      if (c.nodeType !== 1) continue;
      const t = c.tagName;
      if (c.dataset && c.dataset.mention) { s += "[[" + c.dataset.mention.replace(/[\[\]\n]/g, "") + "]]"; continue; }
      if (c.dataset && c.dataset.member) { s += "@" + c.dataset.member.replace(/[^a-z0-9_.-]/gi, ""); continue; }  // a member drawn from "@id", copied or pasted
      if (t === "BR") { s += "\n"; continue; }
      if (t === "SCRIPT" || t === "STYLE" || t === "TEMPLATE") continue;
      if (t === "CODE") { const x = c.textContent.replace(/[`\n]/g, ""); if (x) s += "`" + x + "`"; continue; }
      const inner = inlineMd(c);
      if (!inner.trim()) { s += inner; continue; }
      const lead = inner.match(/^\s*/)[0], trail = inner.match(/\s*$/)[0], core = inner.trim();
      const wrap = (mark) => lead + mark + core + mark + trail;
      const w = c.style ? c.style.fontWeight : "";
      if (t === "STRONG" || t === "B" || w === "bold" || +w >= 600) s += wrap("**");
      else if (t === "EM" || t === "I" || (c.style && c.style.fontStyle === "italic")) s += wrap("*");
      else if (t === "DEL" || t === "S" || t === "STRIKE") s += wrap("~~");
      else if (t === "A" && SAFE_URL.test(NovaPfx.strip(c.getAttribute("href") || ""))) s += lead + "[" + core.replace(/[\[\]\n]/g, "") + "](" + NovaPfx.strip(c.getAttribute("href")) + ")" + trail;
      else s += inner;
    }
    return s;
  }
  const hasBlock = (n) => [...n.children].some((x) => BLOCK.has(x.tagName));
  // A list as Markdown: each item's own words, then what it holds (a nested list, more paragraphs, code), written as
  // Markdown and indented under the item's marker, so that markup.py and ``blocks`` read it back as it was.
  function listMd(list, ordered) {
    const lines = []; let n = 1;
    for (const li of list.children) {
      if (li.tagName !== "LI") continue;
      const own = li.cloneNode(true);
      own.querySelectorAll(":scope > .box, :scope > .visually-hidden").forEach((x) => x.remove());
      own.querySelectorAll(":scope > br").forEach((b) => b.replaceWith(" "));
      const text = [...own.childNodes].some((c) => !(c.nodeType === 1 && BLOCK.has(c.tagName)) && c.textContent.trim());
      const body = toMd(own, true);
      const box = li.classList.contains("task") ? (li.classList.contains("done") ? "[x] " : "[ ] ") : "";
      if (!body) continue;
      if (!text) { lines.push(body); continue; }  // an item with no words of its own: what it holds stands alone
      const marker = ordered ? (n++) + ". " : "- ", pad = " ".repeat(marker.length);
      body.split("\n").forEach((l, k) => lines.push(k === 0 ? marker + box + l : (l ? pad + l : l)));
    }
    return lines.join("\n");
  }
  function tableMd(tb) {
    const rows = [...tb.querySelectorAll("tr")].map((tr) => [...tr.children].map((td) =>
      inlineMd(td).replace(/\s*\n\s*/g, " ").replace(/\|(?![^\[\]\n]*\]\])/g, "/").trim()));  // a "|" in a cell breaks it, so is a "/": but not a link's alias bar
    if (!rows.length) return "";
    const w = Math.max(...rows.map((r) => r.length));
    const line = (r) => "| " + [...r, ...Array(w - r.length).fill("")].join(" | ") + " |";
    return [line(rows[0]), "|" + " --- |".repeat(w), ...rows.slice(1).map(line)].join("\n");
  }
  function toMd(root, tight) {  // tight: an item's own, whose words and its list follow each other without a blank line
    const out = [], kinds = []; let loose = [];
    const add = (x, k) => { out.push(x); kinds.push(k); };
    const flushLoose = () => {
      if (!loose.length) return;
      const p = document.createElement("p");
      loose.forEach((n) => p.append(n.cloneNode(true)));
      const x = inlineMd(p).replace(/^\n+|\n+$/g, "").trim();
      if (x) add(x, "text");
      loose = [];
    };
    for (const c of root.childNodes) {
      const t = c.nodeType === 1 ? c.tagName : "";
      if (!BLOCK.has(t)) { if (!["SCRIPT", "STYLE", "TEMPLATE"].includes(t)) loose.push(c); continue; }
      flushLoose();
      if (/^H\d$/.test(t)) {
        const x = inlineMd(c).replace(/\s+/g, " ").trim();
        if (x) add((c.hasAttribute("data-h1") ? "#" : "#".repeat(Math.min(4, Math.max(2, +t[1])))) + " " + x, "block");
      } else if (t === "P" || t === "DIV") {
        const x = hasBlock(c) ? toMd(c) : inlineMd(c).replace(/^\n+|\n+$/g, "").trim();
        if (x) add(x, "text");
      } else if (t === "UL" || t === "OL") { const x = listMd(c, t === "OL"); if (x) add(x, "list"); }
      else if (t === "ASIDE" && c.classList.contains("callout")) {
        const own = c.cloneNode(true), k = [...c.classList].find((x) => CALLOUTS[x]) || "note";
        own.querySelectorAll(".callout-title").forEach((x) => x.remove());
        const x = hasBlock(own) ? toMd(own) : inlineMd(own).trim();
        add(["[!" + k + "]", ...x.split("\n")].map((l) => (l ? "> " + l : ">")).join("\n"), "block");
      } else if (t === "BLOCKQUOTE") {
        const x = hasBlock(c) ? toMd(c) : inlineMd(c).trim();
        if (x) add(x.split("\n").map((l) => (l ? "> " + l : ">")).join("\n"), "block");
      } else if (t === "PRE") {  // an editor's line breaks in it may be <br> or a <div> a line
        const own = c.cloneNode(true);
        own.querySelectorAll("br").forEach((b) => b.replaceWith("\n"));
        own.querySelectorAll("div,p").forEach((d) => { if (d.previousSibling) d.before("\n"); });
        const x = own.textContent.replace(/\u200b/g, "").replace(/\n$/, "");
        add("```\n" + x.replace(/```/g, "ˋˋˋ") + "\n```", "block");
      }
      else if (t === "HR") add("---", "block");
      else if (t === "TABLE") { const x = tableMd(c); if (x) add(x, "block"); }
    }
    flushLoose();
    return out.map((x, k) => (k === 0 ? "" : tight && k === 1 && kinds[0] === "text" && kinds[1] === "list" ? "\n" : "\n\n") + x).join("");
  }
  return { toHtml, toMd, esc, blocks, inline };
})();

// ---- the link box ([[...]]): as words are typed, its own kind's pages by title (the datalist the page gives) and
// any record the member may read, by its key, number or words (/api/links/suggest). Picking one puts what goes
// between the brackets in the box, notes the words the link shows (words[target]) and adds it (done).
// ``opts`` (for a box that is a textarea, where the words asked about are those after an @): ``query()`` the words to look for (null: none, close), ``params()`` more for the
// address, ``take(row)`` what to do with the row picked (instead of the box and done), ``first`` the first
// row is chosen as it opens (so Enter picks it), ``settle`` Enter pressed before the list has caught up with the
// words waits for it and picks its first row (only when nothing at all is offered does ``done`` get the words as
// typed), ``up`` the list opens above the box and ``plain`` the box is not made a combobox. For a box that chooses from a list of
// its own (``pickBox``): ``own(q)`` its rows for the words (none typed: all of them), shown at once as they are typed, the first
// chosen; ``from(q)`` the address that finds more for them (null: nothing more is asked), ``found(records)`` their rows, put after its
// own, and ``label`` what the list is called. Its list may be opened with nothing typed (``look``) and be given other rows (``show``).
// ``now()``: the target it opens on (a row may say ``now``: it is what is chosen; and ``off``: it cannot be taken, and is only read).
// ``over``: the element its list is put after, drawn over the page where there is room, so no table's cell or dialog cuts it off.
// The rows are in this order: the one the words name exactly (its key), the titles that start with the words, the
// titles that have them elsewhere, then the rest (found by key or number, or by words in the body), each in the
// order they were found.
let linkN = 0;
const LINK_ASK = "Page title, or a record's key or number";
function linkPicker(input, type, listId, words, done, opts) {
  opts = opts || {};
  const id = "link-menu-" + (++linkN);
  const menu = el("ul", { class: "live-menu at-menu link-menu", role: "listbox", id, "aria-label": opts.label || "Pages and records", hidden: true });
  const say = el("p", { class: "visually-hidden", "aria-live": "polite" });
  if (opts.over) {
    opts.over.after(menu, say); menu.classList.add("over"); if (menu.showPopover) menu.popover = "manual";
    menu.addEventListener("mousedown", (ev) => ev.preventDefault());   // its scroll bar does not take the focus from the box
  }
  else { input.after(menu, say); if (getComputedStyle(input.parentNode).position === "static") input.parentNode.style.position = "relative"; }
  let on = false, idx = -1, rows = [], asked = 0, timer = 0, running = null;
  function place() {   // under the box, or over it where there is more room; never wider than the window
    const at = input.getBoundingClientRect(), view = window.visualViewport, top = view ? view.offsetTop : 0;
    const below = (view ? top + view.height : innerHeight) - at.bottom - 10, above = at.top - top - 10, up = below < 220 && above > below;
    const wide = Math.min(Math.max(at.width, 260), innerWidth - 16);
    menu.style.cssText = `width:${wide}px;left:${Math.max(8, Math.min(at.left, innerWidth - wide - 8))}px;max-height:${Math.max(96, Math.min(320, up ? above : below))}px;`
      + (up ? `top:auto;bottom:${innerHeight - at.top + 2}px` : `top:${at.bottom + 2}px;bottom:auto`);
  }
  const follow = (ev) => { if (!input.isConnected) over(false); else if (ev.target !== menu) place(); };   // the page moved under it
  function over(yes) {
    if (!opts.over) return;
    const how = yes ? "addEventListener" : "removeEventListener";
    document[how]("scroll", follow, true); window[how]("resize", follow);
    if (window.visualViewport) window.visualViewport[how]("resize", follow);
    if (menu.popover) { if (yes) menu.showPopover(); else if (menu.matches(":popover-open")) menu.hidePopover(); }
  }
  function close() {
    if (!menu.hidden) over(false);
    if (opts.own) { asked++; clearTimeout(timer); timer = 0; }  // an answer still on its way does not open it again
    menu.hidden = true; idx = -1; rows = []; input.removeAttribute("aria-activedescendant"); if (!opts.plain) input.setAttribute("aria-expanded", "false");
  }
  function show(list, note) {  // the rows of a box with a list of its own: the row the keys are on stays so as more are found
    const was = rows[idx] ? rows[idx].target : opts.now && menu.hidden ? opts.now() : undefined;
    rows = list; idx = rows.findIndex((r) => r.target === was);
    if (idx < 0) idx = rows.length ? Math.max(0, rows.findIndex((r) => !r.off)) : -1;
    draw(note || (rows.length ? "" : "Nothing found."));
  }
  const pages = (q) => {
    const list = listId ? document.getElementById(listId) : null, low = q.toLowerCase();
    return list ? [...list.options].map((o) => o.value).filter((t) => t.toLowerCase().includes(low)).slice(0, 6)
      .map((t) => ({ target: t, words: t, about: "" })) : [];
  };
  async function look() {
    const q = opts.query ? opts.query() : input.value.trim(), n = ++asked;
    if (!on || q == null || (q.length < 2 && !opts.own)) { close(); return; }
    const ask = opts.own ? opts.from(q)
      : "/api/links/suggest?type=" + encodeURIComponent(type || "") + "&q=" + encodeURIComponent(q) + (opts.params ? opts.params() : "");
    if (opts.own) show(opts.own(q), ask ? "Searching…" : "");
    if (!ask) return;
    let got = { records: [] };
    try {
      const r = await fetch(ask, { credentials: "same-origin" });
      if (r.ok) got = await r.json();
    } catch (_) { /* the pages are still offered */ }
    if (n !== asked || !on) return;
    if (opts.own) { show(opts.own(q).concat(opts.found(got.records || []))); return; }
    const own = pages(q), seen = new Set(own.map((r) => r.target));
    const low = q.toLowerCase();
    const rank = (r) => { const w = String(r.words || "").toLowerCase();
      return String(r.target || "").toLowerCase() === low ? 0 : w.startsWith(low) ? 1 : w.includes(low) ? 2 : 3; };
    rows = own.concat((got.records || []).filter((r) => !seen.has(r.target))).map((r, i) => [rank(r), i, r])
      .sort((a, b) => a[0] - b[0] || a[1] - b[1]).map((x) => x[2]);
    if (!rows.length) { close(); return; }
    idx = opts.first ? 0 : -1; draw();
  }
  function draw(note) {
    const under = (r, i) => (r.group && r.group !== (rows[i - 1] || {}).group   // a heading over each group's first row
      ? [el("li", { class: "pick-group", role: "presentation", "aria-hidden": "true", onmousedown: (ev) => ev.preventDefault() }, r.group)] : []);
    menu.replaceChildren(...rows.flatMap((r, i) => [...under(r, i), el("li", { role: "option", id: id + "-" + i,
      class: [r.off ? "off" : "", r.now ? "now" : "", r.from ? "has-from" : ""].join(" ").replace(/ +/g, " ").trim() || null,
      "aria-label": r.group || r.from ? [r.words, r.from && "from " + r.from, r.about, r.group].filter(Boolean).join(", ") : null,
      "aria-disabled": r.off ? "true" : null, "aria-selected": i === idx ? "true" : "false", onmousedown: (ev) => { ev.preventDefault(); idx = i; pick(); } },
      el("b", {}, r.words), r.from ? el("span", { class: "from" }, r.from) : "", r.about ? el("small", { class: "muted at-why" }, r.about) : "")]),
      ...(note ? [el("li", { role: "option", "aria-disabled": "true", "aria-selected": "false", class: "off", onmousedown: (ev) => ev.preventDefault() }, note)] : []));
    if (opts.over) { if (menu.hidden) { menu.hidden = false; over(true); } place(); }
    else if (opts.own && menu.hidden) {  // it opens where there is room for it, and stays there while it is open
      const at = input.getBoundingClientRect(), below = innerHeight - at.bottom;
      opts.up = below < 280 && at.top > below;
    }
    menu.hidden = false;
    const at = idx < 0 ? null : menu.querySelector("#" + id + "-" + idx);  // a list longer than its box is scrolled to the row the keys are on
    if (at && at.offsetTop < menu.scrollTop) menu.scrollTop = at.offsetTop;
    else if (at && at.offsetTop + at.offsetHeight > menu.scrollTop + menu.clientHeight) menu.scrollTop = at.offsetTop + at.offsetHeight - menu.clientHeight;
    if (!opts.over) {
      if (opts.up) { menu.style.top = "auto"; menu.style.bottom = (input.parentNode.clientHeight - input.offsetTop + 2) + "px"; }
      else { menu.style.top = (input.offsetTop + input.offsetHeight + 2) + "px"; menu.style.bottom = ""; }
      menu.style.left = input.offsetLeft + "px";
    }
    if (!opts.plain) input.setAttribute("aria-expanded", "true");
    if (idx >= 0) input.setAttribute("aria-activedescendant", id + "-" + idx); else input.removeAttribute("aria-activedescendant");
    if (opts.over) {   // how many there are, once: the row the keys are on is read by itself (aria-activedescendant)
      const n = note || rows.length + (rows.length === 1 ? " choice" : " choices");
      if (say.textContent !== n) say.textContent = n;
      return;
    }
    say.textContent = idx >= 0 ? rows[idx].words + (rows[idx].from ? ", from " + rows[idx].from : "") + (rows[idx].about ? ", " + rows[idx].about : "") : note ? note
      : rows.length + (rows.length === 1 ? " page or record" : " pages and records") + ": the arrow keys go through them.";
  }
  function pick() {
    const r = rows[idx];
    if (!r || r.off) return;
    close();
    if (opts.take) { opts.take(r); return; }
    input.value = r.target;
    words[r.target] = r.words;
    done();
  }
  if (opts.plain) { input.setAttribute("aria-haspopup", "listbox"); }
  else { input.setAttribute("role", "combobox"); input.setAttribute("aria-autocomplete", "list"); input.setAttribute("aria-expanded", "false"); }
  input.setAttribute("aria-controls", id);
  const run = () => { timer = 0; const p = look(); running = p; p.then(() => { if (running === p) running = null; }); return p; };
  input.addEventListener("input", () => {
    if (opts.over) { rows = []; idx = -1; }   // other words: the best of them, not the row the keys were on
    if (opts.own && on) { asked++; const q = input.value.trim(); show(opts.own(q), opts.from(q) ? "Searching…" : ""); }
    clearTimeout(timer); timer = setTimeout(run, 150);
  });
  input.addEventListener("blur", () => setTimeout(() => { if (document.activeElement !== input) close(); }, 150));
  input.addEventListener("keydown", (ev) => {
    if (opts.settle && ev.key === "Enter" && on && (timer || running)) {  // the list is still catching up with what was typed
      ev.preventDefault(); ev.stopImmediatePropagation();
      const p = timer ? (clearTimeout(timer), run()) : running;
      p.then(() => { if (rows.length && !menu.hidden) { if (idx < 0) idx = 0; pick(); } else done(); });
      return;
    }
    if (menu.hidden) return;
    if ((ev.key === "ArrowDown" || ev.key === "ArrowUp") && rows.length) {
      idx = ev.key === "ArrowDown" ? (idx + 1) % rows.length : (idx <= 0 ? rows.length - 1 : idx - 1); draw();
    } else if (ev.key === "Enter" && idx >= 0) { pick(); }
    else if (ev.key === "Escape") { close(); }
    else return;
    ev.preventDefault(); ev.stopImmediatePropagation();
  }, true);
  return { open(yes) { on = yes; asked++; clearTimeout(timer); timer = 0; running = null; close(); },  // the box asks for a page or record only while yes
    look: run, show, shut: close, get shown() { return !menu.hidden; } };
}

// ---- choosing from a long list (skills, what a step or an agent reads): a box that searches as words are typed, a dropdown of
// what matches, and what is chosen above it as chips, each with a button that takes it off. Down (or a click) opens the list, the
// arrow keys go through it, Enter takes the row, Escape closes it, and Backspace in the empty box takes the last chip off.
// ``o``: ``label``, ``hint()`` (what the empty box says), ``help``, ``k`` (its data-k), ``options()`` the things there are, each
// ``{title, about, find, reach}``: ``find`` more words it is found by, ``reach`` how it may be taken, each ``{value, words}`` (with
// more than one the list asks which); ``url`` the address that finds more (``?q=``: ``{records}``), or none; ``chosen()`` what is
// chosen, ``[{value, words, note}]``; ``add(way)`` and ``drop(value)`` change it (for a box that holds one, ``add`` puts it in the
// place of the other).
let pickN = 0;
const plain = (s) => String(s).normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();   // Helene finds Hélène
function among(things, q) {   // the things the words find: those whose title starts with them, then those that have them elsewhere
  const low = plain(q), all = low.split(/\s+/).filter(Boolean), starts = (x) => low && plain(x.title).startsWith(low);
  const got = things.filter((x) => { const t = plain(x.title + " " + (x.find || "") + " " + (x.from || "")); return all.every((w) => t.includes(w)); });
  return got.filter(starts).concat(got.filter((x) => !starts(x)));
}
// Which module a choice came with (``Hub.origin``), muted beside its name; a screen reader hears it after the name.
const fromMark = (from) => (from ? el("span", { class: "from" }, el("span", { class: "visually-hidden" }, ", from "), from) : null);

function pickBox(o) {
  const id = "pick-" + (++pickN), helpId = o.help ? id + "-help" : null;
  const input = el("input", { type: "text", id, autocomplete: "off", spellcheck: "false", "aria-describedby": helpId });
  const chips = el("ul", { class: "pick-chips", "aria-label": "Chosen: " + o.label });
  const said = el("p", { class: "visually-hidden", role: "status" });
  const box = el("div", { class: "pick", "data-k": o.k }, el("label", { for: id }, o.label), chips, el("div", { class: "pick-in" }, input),
    o.help ? el("small", { class: "help", id: helpId }, o.help) : null, said);
  const row = (x) => ({ target: x.reach[0].value, words: x.title, about: x.about || "", from: x.from || "", ways: x.reach, group: x.group });
  const free = (list) => { const on = new Set(o.chosen().map((c) => c.value)); return list.filter((x) => !x.reach.some((w) => on.has(w.value))); };
  const own = (q) => {   // what the words find, each group's together, in the groups' order
    const all = o.options(), order = [...new Set(all.map((x) => x.group))];
    return among(free(all), q).sort((a, b) => order.indexOf(a.group) - order.indexOf(b.group)).map(row);
  };
  const picker = linkPicker(input, "", "", {}, null, { label: o.label, own, found: (list) => free(list).map(row),
    from: (q) => (o.url && q.length >= 2 ? o.url + "?q=" + encodeURIComponent(q) : null),
    take: (r) => {
      if (r.ways && r.ways.length > 1) { picker.show(r.ways.map((w) => ({ target: w.value, words: w.words, from: r.from, way: w }))); return; }
      const way = r.way || r.ways[0];
      input.value = "";
      o.add(way); draw();
      said.textContent = way.words + ": chosen.";
    } });
  picker.open(true);
  function drop(c) { o.drop(c.value); draw(); input.focus(); said.textContent = c.words + ": taken off."; }
  function draw() {
    const now = o.chosen();
    chips.replaceChildren(...now.map((c) => el("li", { class: "chip on" }, el("span", {}, c.words, c.note ? el("small", {}, c.note) : null, fromMark(c.from || (o.options().find((x) => x.reach.some((w) => w.value === c.value)) || {}).from)),
      el("button", { type: "button", class: "subtle", "aria-label": "Take off " + c.words, title: "Take off", onclick: () => drop(c) }, "×"))));
    chips.hidden = !now.length;
    input.placeholder = o.hint ? o.hint() : "Search";
  }
  input.addEventListener("click", () => { if (!picker.shown) picker.look(); });
  input.addEventListener("blur", () => { input.value = ""; });  // words nothing was chosen for do not stay as if they were a choice
  input.addEventListener("keydown", (ev) => {  // (the list's own keys, while it is open, do not come here)
    if (ev.key === "Enter") { ev.preventDefault(); if (!picker.shown) picker.look(); }   // it never sends the form
    else if (ev.key === "ArrowDown" && !picker.shown) { ev.preventDefault(); picker.look(); }
    else if (ev.key === "Backspace" && !input.value) { const now = o.chosen(); if (now.length) { ev.preventDefault(); drop(now[now.length - 1]); } }
  });
  draw();
  return box;
}

// The same control over a form's own controls ([data-pick-list]: what it is called): each [data-pick-row] is one thing to choose, a box to
// tick (with, for some, a second one that narrows it: data-words) or a list of its versions. They stay in the form, out of sight,
// and are what it posts, so without this script the form is what it was. data-pick-url finds more things, each chosen one posted as
// data-pick-add.
function pickLists(root) {
  root.querySelectorAll("[data-pick-list]").forEach((from) => {
    if (from.dataset.ready) return;
    from.dataset.ready = "1";
    const things = [...from.querySelectorAll("[data-pick-row]")].map((row) => {
      const list = row.querySelector("select"), [main, only] = row.querySelectorAll("input[type=checkbox]"), title = row.dataset.pickRow;
      const ways = list ? [...list.options].filter((x) => x.value).map((x) => ({ words: title + ", " + x.text.charAt(0).toLowerCase() + x.text.slice(1),
          is: () => list.value === x.value, put: (on) => { list.value = on ? x.value : ""; } }))
        : [{ words: title, is: () => main.checked && !(only && only.checked), put: (on) => { main.checked = on; if (only) only.checked = false; } },
          ...(only ? [{ words: only.dataset.words, is: () => main.checked && only.checked, put: (on) => { main.checked = only.checked = on; } }] : [])];
      return { title, about: row.dataset.pickAbout || "", find: row.dataset.pickAbout || "", from: row.dataset.from || "", reach: ways };
    });
    const ways = things.flatMap((x) => x.reach);
    ways.forEach((w, i) => { w.value = "own:" + i; });
    const changed = () => from.dispatchEvent(new Event("change", { bubbles: true }));
    const added = [];   // what the search found and was chosen: {value, words, input}
    from.hidden = true;
    from.after(pickBox({ label: from.dataset.pickList, hint: () => from.dataset.pickHint, url: from.dataset.pickUrl, options: () => things,
      chosen: () => ways.filter((w) => w.is()).concat(added),
      add: (w) => {
        if (w.put) w.put(true);
        else {
          const input = el("input", { type: "hidden", name: from.dataset.pickAdd, value: w.value });
          from.append(input); added.push({ value: w.value, words: w.words, input });
        }
        changed();
      },
      drop: (v) => {
        const w = ways.find((x) => x.value === v), at = added.findIndex((x) => x.value === v);
        if (w) w.put(false); else if (at >= 0) added.splice(at, 1)[0].input.remove();
        changed();
      } }));
  });
}

// The same over any drop-down of a form with more choices than MANY, and over a control that says so (data-picker: ``picker`` in picker.py):
// a box in its place that says what is chosen. A click, Down or Up opens the list, and typing searches it: each choice by its name, the
// line on what it is (data-line) under it; one that cannot be taken says why (data-off). Enter takes the row, Escape closes the list and
// leaves what was chosen. The control stays under the box, unseen: it is what the form posts and what the page's other scripts set,
// disable, fill and hear, and without this script the form is what it was. A text box ([data-find]: the address that finds more) keeps
// what is typed and not picked, for the server to find. Of several (multiple, data-several) each chosen is a chip under the box.
const MANY = PICKER_MANY;
function pickers(root) {
  root.querySelectorAll("select, [data-picker]").forEach((from) => {
    if (from.dataset.picked || "plain" in from.dataset || from.closest("fieldset[disabled]")) return;
    // one with a choice a module brought is drawn this way however short it is, so that the module is said at the end of its row
    if ("picker" in from.dataset || from.querySelector("option[data-from]") || from.matches("form select[name]") && [...from.options].filter((x) => x.value).length > MANY)
      pickerFor(from);
  });
}
function pickerFor(from) {
  from.dataset.picked = "1";
  const list = from.tagName === "SELECT", several = list ? from.multiple : "several" in from.dataset;
  const given = list ? from : from.nextElementSibling, label = from.labels && from.labels[0];
  const words = label ? label.cloneNode(true) : null, found = {};   // found: what the address gave, by value
  if (words) words.querySelectorAll("select, input, textarea, button, datalist, small, [aria-hidden=true]").forEach((x) => x.remove());
  const called = from.getAttribute("aria-label") || (words ? words.textContent.replace(/\s+/g, " ").trim() : "");
  const id = "picker-" + (++pickN), was = (k) => from.getAttribute(k);
  const input = el("input", { type: "text", id, autocomplete: "off", spellcheck: "false", "aria-label": called, "aria-describedby": was("aria-describedby"),
    "aria-invalid": was("aria-invalid") });
  const box = el("span", { class: "picker" });
  from.before(box);
  box.append(input, from);
  from.removeAttribute("aria-invalid"); from.removeAttribute("list");
  from.tabIndex = -1; from.setAttribute("aria-hidden", "true");
  from.addEventListener("focus", () => input.focus());
  if (label && label.htmlFor) label.htmlFor = id;
  const chips = several ? el("ul", { class: "pick-chips", "aria-label": "Chosen: " + called }) : null;
  const said = el("p", { class: "visually-hidden", role: "status" });
  (label && label.contains(from) ? label : box).after(...(chips ? [chips] : []), said);
  let asked = false, need = false;   // asked: words are being typed; need: something has to be chosen
  const things = () => [...(given ? given.options : [])].filter((x) => x.value && !x.hidden && !x.parentNode.hidden).map((x) => {
    const off = x.dataset.off || "", origin = x.dataset.from || "", under = x.parentNode.label || "";
    let title = x.text.trim() || x.value;
    for (const after of [origin && " (from " + origin + ")", off && " (" + off + ")"])
      if (after && title.endsWith(after)) title = title.slice(0, -after.length);
    const about = off || x.dataset.line || under;
    return { value: x.value, title, about, from: origin, find: about + " " + under, off: x.disabled };
  });
  const held = () => (!several ? [from.value] : list ? [...from.selectedOptions].map((x) => x.value) : from.value.split(/[,\s]+/)).filter(Boolean);
  const nameOf = (v) => (things().find((x) => x.value === v) || {}).title || found[v] || v;
  const blank = () => (list && !several ? [...from.options].find((x) => !x.value) : null);
  const originOf = (v) => (things().find((x) => x.value === v) || {}).from || "";
  const beside = several ? null : el("span", { class: "from picker-from", id: id + "-from", hidden: true });   // of what is chosen
  if (beside) box.append(beside);
  const wide = (words) => { const pen = document.createElement("canvas").getContext("2d"); pen.font = getComputedStyle(input).font; return pen.measureText(words).width; };
  // where the name and what it came from don't fit on one line, the latter stands under the box: the name is what one reads
  const room = () => box.classList.toggle("from-under", !beside.hidden && box.clientWidth > 0
    && wide(input.value) + wide(beside.lastChild.textContent) + 48 > box.clientWidth);
  if (beside) new ResizeObserver(room).observe(box);
  const row = (x) => ({ target: x.value, words: x.title, about: x.about, from: x.from, off: x.off, now: !several && held().includes(x.value) });
  const free = (all) => { const on = several ? held() : []; return all.filter((x) => !on.includes(x.value)); };
  function draw() {
    if (from.required) { need = true; from.required = false; }   // the browser asks for it at the box, which is seen
    const now = held(), none = blank();
    if (from.disabled) need = false;
    input.disabled = from.disabled;
    input.required = need && !(several && now.length);
    input.value = input.defaultValue = !several && now.length ? nameOf(now[0]) : "";
    input.placeholder = (none && none.text.trim()) || was("placeholder") || (several ? "Search to add one" : "Search");
    asked = false;
    input.setCustomValidity("");
    if (beside) {
      const said = now.length ? originOf(now[0]) : "", by = (was("aria-describedby") || "").split(" ").filter((x) => x && x !== beside.id);
      beside.replaceChildren(...(said ? [el("span", { class: "visually-hidden" }, "from "), said] : []));
      beside.hidden = !said;
      box.classList.toggle("has-from", !!said);
      input.style.setProperty("--from", said.length + "ch");
      room();
      if (said) by.push(beside.id);
      if (by.length) input.setAttribute("aria-describedby", by.join(" ")); else input.removeAttribute("aria-describedby");
    }
    if (!chips) return;
    chips.replaceChildren(...now.map((v) => el("li", { class: "chip on" }, el("span", {}, nameOf(v), fromMark(originOf(v))),
      el("button", { type: "button", class: "subtle", "aria-label": "Take off " + nameOf(v), title: "Take off", disabled: from.disabled, onclick: () => drop(v) }, "×"))));
    chips.hidden = !now.length;
  }
  function changed(to) {   // as if the person had changed the control itself
    if (list && several) [...from.options].forEach((x) => { x.selected = to.includes(x.value); });
    else from.value = to.join(", ");
    from.dispatchEvent(new Event("input", { bubbles: true }));
    from.dispatchEvent(new Event("change", { bubbles: true }));
    draw();
  }
  const add = (v) => {
    if (list && several && "inOrder" in from.dataset) { const o = [...from.options].find((x) => x.value === v); if (o) from.append(o); }   // kept in the order picked
    changed(several ? held().concat(v) : [v]);
  };
  function drop(v) { changed(held().filter((x) => x !== v)); input.focus(); said.textContent = nameOf(v) + ": taken off."; }
  const picker = linkPicker(input, "", "", {}, null, { label: called, over: label && label.contains(from) ? label : box,
    query: () => (asked ? input.value.trim() : ""), now: () => (asked ? undefined : from.value),
    own: (q) => {
      const none = !q && !need && blank(), all = among(free(things()), q).map(row);
      return none ? [{ target: "", words: none.text.trim() || "None", now: !from.value }, ...all] : all;
    },
    from: (q) => { const url = from.dataset.find; return url && q.length >= 2 ? url + (url.includes("?") ? "&" : "?") + "q=" + encodeURIComponent(q) : null; },
    found: (all) => {
      const mine = new Set(things().map((x) => x.value));
      return free(all.filter((r) => !mine.has(r.target)).map((r) => ({ value: r.target, title: r.words, about: r.about }))).map(row);
    },
    take: (r) => { found[r.target] = r.words; if (several) add(r.target); else changed(r.target ? [r.target] : []); said.textContent = r.words + ": chosen."; } });
  picker.open(true);
  const look = () => { if (!picker.shown && !input.disabled) { if (!asked) input.select(); picker.look(); } };
  input.addEventListener("input", () => { asked = true; }, true);
  ["input", "change"].forEach((k) => input.addEventListener(k, (ev) => ev.stopPropagation()));   // a search is no change to the form
  input.addEventListener("click", look);
  input.addEventListener("keydown", (ev) => {   // (the list's own keys, while it is open, do not come here)
    if (ev.key === "ArrowDown" || ev.key === "ArrowUp") { ev.preventDefault(); look(); }
    else if (ev.key === "Enter" && !picker.shown && input.closest(".ip-open")) settle(true);   // a value changed in a list is saved with it, once the list is shut
    else if (ev.key === "Enter") { ev.preventDefault(); ev.stopPropagation(); look(); }   // it never sends a form
    else if (ev.key === "Escape" && asked) { ev.preventDefault(); ev.stopPropagation(); draw(); }
    else if (ev.key === "Backspace" && several && !input.value && held().length) { ev.preventDefault(); drop(held().pop()); }
  });
  // Words left in the box: a name in full is that thing, none takes away what may be, others stay only where the server looks for them.
  // Where it doesn't, a form being sent (sending) is not sent without what they were for: the browser says so at the box.
  function settle(sending) {
    if (!asked) return;
    const t = input.value.trim(), same = things().filter((x) => !x.off && plain(x.title) === plain(t));
    if (t && same.length === 1) { if (!held().includes(same[0].value)) add(same[0].value); else draw(); }
    else if (t && !list && !("only" in from.dataset)) add(t);
    else if (!t && !several && held().length && (list ? blank() && !need : true)) changed([]);
    else if (t && sending) input.setCustomValidity("Choose one from the list, or empty this box.");
    else draw();
  }
  input.addEventListener("blur", (ev) => {
    const to = ev.relatedTarget;
    picker.shut(); settle(to && to.type === "submit" && to.form && to.form === from.form);
  });
  // what the page's scripts and the browser do to the control shows in the box
  const own = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(from), "value");
  Object.defineProperty(from, "value", { configurable: true, get() { return own.get.call(from); }, set(v) { own.set.call(from, v); if (!asked) draw(); } });
  ["input", "change"].forEach((k) => from.addEventListener(k, () => draw()));
  if (document.readyState !== "complete") window.addEventListener("pageshow", () => { if (!asked) draw(); }, { once: true });   // come back to, a page has its choices put back after this ran
  if (from.form) from.form.addEventListener("reset", () => setTimeout(draw, 0));
  new MutationObserver(() => { if (!asked) draw(); }).observe(from, { attributes: true, attributeFilter: ["disabled", "required"], childList: true });
  draw();
}

// A link to a page or record put in at the caret. It is given to the browser without ``contenteditable="false"``:
// Chrome puts a block of its own around an inline element that says so, and the link came out as a paragraph under
// the sentence; ``freezeMentions`` makes it whole afterwards (the editor does that to each link it draws).
function mentionHtml(src, shown) {
  return `<span class="mention" data-mention="${MD.esc(src)}">${MD.esc(shown || src)}</span>&nbsp;`;
}
function freezeMentions(surface) {
  surface.querySelectorAll("[data-mention]:not([contenteditable])").forEach((m) => m.setAttribute("contenteditable", "false"));
}

// A triple click selects a paragraph, and the browser ends the selection at the start of the next block; typing over
// it then joins the next block to what was typed. The selection is cut back to the end of the block it began in.
const BLOCKS = /^(P|H[1-6]|LI|TD|TH|PRE|BLOCKQUOTE|UL|OL|TABLE|ASIDE|HR)$/;
function clampTripleClick(surface) {
  surface.addEventListener("mouseup", (ev) => {
    if (ev.detail !== 3) return;
    const s = getSelection();
    if (!s.rangeCount || s.isCollapsed) return;
    const r = s.getRangeAt(0);
    if (!surface.contains(r.startContainer)) return;
    let blk = r.startContainer.nodeType === 1 && r.startOffset < r.startContainer.childNodes.length
      ? r.startContainer.childNodes[r.startOffset] : r.startContainer;
    while (blk && blk !== surface && !(blk.nodeType === 1 && /^(P|H[1-6]|LI|TD|TH|PRE)$/.test(blk.tagName))) blk = blk.parentNode;
    if (!blk || blk === surface) return;
    const cut = [...blk.childNodes].findIndex((c) => c.nodeType === 1 && BLOCKS.test(c.tagName));  // a list inside an item is not part of it
    const end = document.createRange();
    end.setStart(blk, cut < 0 ? blk.childNodes.length : cut); end.collapse(true);
    if (r.compareBoundaryPoints(Range.START_TO_END, end) > 0) {  // the range's end is after it (START_TO_END: its end against ``end``)
      r.setEnd(end.startContainer, end.startOffset);
      s.removeAllRanges(); s.addRange(r);
    }
  });
}

function mdEditor(area) {
  if (area.dataset.ready) return;
  area.dataset.ready = "1";
  const label = area.closest("label");
  const start = area.parentElement.querySelector(`template.md-start[data-for="${area.id}"]`);
  const help = document.getElementById(area.id + "-help");
  const titlesList = document.getElementById(area.id + "-titles");
  const titles = {};
  const surface = el("div", { class: "md-surface prose", contenteditable: "true", role: "textbox", "aria-multiline": "true",
    spellcheck: "true" });
  // the start is the server's own rendering of the text: from it, the words each [[title]] shows
  if (start) start.content.querySelectorAll("[data-mention]").forEach((m) => {
    const src = m.dataset.mention, target = src.split("|")[0];
    if (!src.includes("|")) titles[target] = m.textContent.replace(/\s*\(no page or record found\)\s*$/, "");
  });
  surface.innerHTML = MD.toHtml(area.value, titles);
  // what was drawn from the text and the text it was drawn from: an editor nobody has touched gives the text back as it
  // was, not as the editor would write it (a list numbered 1. 1. 1., a * for a -, a blank line kept)
  let drawn = { html: surface.innerHTML, md: area.value };
  const labelText = label ? label.firstChild : null;
  const lid = area.id + "-label";
  let host = area.parentElement;
  if (label) {
    const span = el("span", { id: lid, class: "md-label" }, (labelText && labelText.nodeType === 3 ? labelText.nodeValue : area.name));
    surface.setAttribute("aria-labelledby", lid);
    if (help) surface.setAttribute("aria-describedby", help.id);
    // the editor sits beside its label, not inside it: a click in it must not go to the hidden text box
    const wrap = el("div", { class: "md-field" }, span);
    label.replaceWith(wrap);
    label.querySelectorAll("textarea, template, datalist, small").forEach((x) => wrap.append(x));
    host = wrap;
  }
  const required = area.required;
  area.required = false;
  area.hidden = true;
  let mode = "visual";
  const sync = () => { if (mode === "visual") area.value = surface.innerHTML === drawn.html ? drawn.md : MD.toMd(surface); };
  let timer = 0;
  const later = () => { clearTimeout(timer); timer = setTimeout(sync, 250); };

  const cmd = (name, arg) => { surface.focus(); document.execCommand(name, false, arg); sync(); refresh(); };
  const inBlock = (tag) => {
    const sel = getSelection();
    let n = sel.rangeCount ? sel.anchorNode : null;
    while (n && n !== surface) { if (n.nodeType === 1 && n.tagName === tag) return true; n = n.parentNode; }
    return false;
  };
  const wrapCode = () => {
    const sel = getSelection();
    if (!sel.rangeCount || !surface.contains(sel.anchorNode)) return;
    const text = sel.toString().replace(/[`\n]/g, "");
    cmd("insertHTML", "<code>" + MD.esc(text || "code") + "</code>&#8203;");
  };
  const table = () => cmd("insertHTML", "<table><thead><tr><th>Heading</th><th>Heading</th></tr></thead><tbody>"
    + "<tr><td>&#8203;</td><td>&#8203;</td></tr><tr><td>&#8203;</td><td>&#8203;</td></tr></tbody></table><p><br></p>");

  // asking for an address or a title: a small form under the toolbar, never a browser dialog
  let saved = null;
  const askInput = el("input", { type: "text", class: "md-ask-in", "aria-label": "Address" });
  const askLabel = el("span", { class: "md-ask-label" });
  const askGo = el("button", { type: "button", class: "btn primary" }, "Add");
  const askCancel = el("button", { type: "button", class: "btn subtle" }, "Cancel");
  const ask = el("div", { class: "md-ask", hidden: true }, askLabel, askInput, askGo, askCancel);
  let askKind = "";
  const openAsk = (kind) => {
    const sel = getSelection();
    saved = sel.rangeCount && surface.contains(sel.anchorNode) ? sel.getRangeAt(0).cloneRange() : null;
    askKind = kind;
    askLabel.textContent = kind === "link" ? "Link to (https://…, mailto: or a page in Nova)" : LINK_ASK;
    askInput.setAttribute("aria-label", askLabel.textContent);
    linking.open(kind === "mention");
    askInput.value = kind === "link" ? "https://" : "";
    ask.hidden = false; askInput.focus(); askInput.select();
  };
  const closeAsk = () => { ask.hidden = true; askHint.textContent = ""; surface.focus(); if (saved) { const s = getSelection(); s.removeAllRanges(); s.addRange(saved); } };
  const askHint = el("span", { class: "md-ask-hint", role: "status" });
  ask.append(askHint);
  const finishAsk = () => {
    const v = askInput.value.trim();
    if (!v) return closeAsk();
    if (askKind === "link") {
      if (!/^(https?:\/\/[^\s"'<>\\]+|mailto:[^\s"'<>\\]+|\/(?![\/\\])[^\s"'<>\\]*)$/i.test(v)) {
        askHint.textContent = "Use an address starting https://, mailto: or / (a page in Nova)."; return;
      }
      closeAsk();
      const words = saved && !saved.collapsed ? "" : MD.esc(v);
      if (words) cmd("insertHTML", `<a href="${MD.esc(v)}">${words}</a>&#8203;`); else cmd("createLink", v);
    } else {
      const src = v.replace(/[\[\]\n|]/g, "").slice(0, 200);
      closeAsk();
      cmd("insertHTML", mentionHtml(src, titles[src]));
      freezeMentions(surface);
    }
  };
  const linking = linkPicker(askInput, area.dataset.type || "", titlesList ? titlesList.id : "", titles, finishAsk,
    { first: true, settle: true });
  askGo.addEventListener("click", finishAsk);
  askCancel.addEventListener("click", closeAsk);
  askInput.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") { ev.preventDefault(); finishAsk(); }
    if (ev.key === "Escape") { ev.preventDefault(); closeAsk(); }
  });

  const style = el("select", { class: "md-style", "aria-label": "Text style", onchange: () => {
    const v = style.value;
    cmd("formatBlock", v === "p" ? "<p>" : `<${v}>`);
  } }, el("option", { value: "p" }, "Normal text"), el("option", { value: "h2" }, "Heading"),
     el("option", { value: "h3" }, "Subheading"), el("option", { value: "h4" }, "Small heading"),
     el("option", { value: "blockquote" }, "Quote"), el("option", { value: "pre" }, "Code block"));
  const B = (label, key, text, fn) => el("button", { type: "button", class: "md-btn", title: key ? `${label} (${key})` : label,
    "aria-label": label, "data-act": text, onmousedown: (ev) => ev.preventDefault(), onclick: fn }, text);
  const mark = { b: "bold", i: "italic", s: "strikeThrough" };
  const btns = [
    B("Bold", "Ctrl+B", "B", () => cmd("bold")), B("Italic", "Ctrl+I", "I", () => cmd("italic")),
    B("Strikethrough", "", "S", () => cmd("strikeThrough")), B("Code", "", "</>", wrapCode),
    B("Bulleted list", "", "•", () => cmd("insertUnorderedList")), B("Numbered list", "", "1.", () => cmd("insertOrderedList")),
    B("Link", "Ctrl+K", "Link", () => openAsk("link")), B("Link a page or record", "[[", "[[ ]]", () => openAsk("mention")),
    B("Table", "", "Table", table), B("Divider", "", "—", () => cmd("insertHorizontalRule")),
  ];
  const toggles = btns.slice(0, 3);
  const modeVis = el("button", { type: "button", class: "md-mode", "aria-pressed": "true" }, "Visual");
  const modeSrc = el("button", { type: "button", class: "md-mode", "aria-pressed": "false" }, "Markdown");
  const bar = el("div", { class: "md-bar", role: "toolbar", "aria-label": "Formatting", "aria-controls": area.id },
    style, el("span", { class: "md-sep" }), btns.slice(0, 4), el("span", { class: "md-sep" }), btns.slice(4, 6),
    el("span", { class: "md-sep" }), btns.slice(6), el("span", { class: "md-grow" }), modeVis, modeSrc);
  const box = el("div", { class: "md-editor" }, bar, ask, surface);
  host.insertBefore(box, area);
  area.classList.add("md-source");

  const refresh = () => {
    if (mode !== "visual") return;
    for (const [k, b] of [["b", toggles[0]], ["i", toggles[1]], ["s", toggles[2]]]) {
      let on = false;
      try { on = document.queryCommandState(mark[k]); } catch (err) { on = false; }
      b.setAttribute("aria-pressed", String(on));
    }
    const sel = getSelection();
    let n = sel.rangeCount ? sel.anchorNode : null, v = "p";
    while (n && n !== surface) {
      if (n.nodeType === 1 && /^(H2|H3|H4|BLOCKQUOTE|PRE)$/.test(n.tagName)) { v = n.tagName.toLowerCase(); break; }
      n = n.parentNode;
    }
    style.value = v;
  };
  document.addEventListener("selectionchange", () => { if (surface.contains(getSelection().anchorNode)) refresh(); });

  const setMode = (m, quiet) => {
    if (m === mode) return;
    if (m === "source") { sync(); surface.hidden = true; bar.querySelectorAll("button.md-btn, select").forEach((x) => (x.disabled = true));
      area.hidden = false; if (!quiet) area.focus(); }
    else { surface.innerHTML = MD.toHtml(area.value, titles); drawn = { html: surface.innerHTML, md: area.value }; area.hidden = true; surface.hidden = false;
      bar.querySelectorAll("button.md-btn, select").forEach((x) => (x.disabled = false)); if (!quiet) surface.focus(); }
    mode = m;
    modeVis.setAttribute("aria-pressed", String(m === "visual"));
    modeSrc.setAttribute("aria-pressed", String(m === "source"));
  };
  modeVis.addEventListener("click", () => setMode("visual"));
  modeSrc.addEventListener("click", () => setMode("source"));

  // typing Markdown at the start of a line formats it: "## " a heading, "- " a list, "> " a quote, "``` " code
  const SHORT = { "#": ["formatBlock", "<h2>"], "##": ["formatBlock", "<h2>"], "###": ["formatBlock", "<h3>"],
    "####": ["formatBlock", "<h4>"], "-": ["insertUnorderedList"], "*": ["insertUnorderedList"],
    "1.": ["insertOrderedList"], ">": ["formatBlock", "<blockquote>"], "```": ["formatBlock", "<pre>"] };
  surface.addEventListener("input", (ev) => {
    if (ev.inputType === "insertText" && ev.data === " ") {
      const sel = getSelection(), n = sel.anchorNode;
      if (n && n.nodeType === 3 && !inBlock("LI") && !inBlock("PRE")) {
        const before = n.nodeValue.slice(0, sel.anchorOffset).replace(/ /g, " ");
        const key = before.trim();
        const first = !n.previousSibling;
        if (first && before === key + " " && SHORT[key]) {
          n.nodeValue = n.nodeValue.slice(sel.anchorOffset);
          const r = document.createRange(); r.setStart(n, 0); r.collapse(true); sel.removeAllRanges(); sel.addRange(r);
          if (!n.nodeValue) n.nodeValue = "​";
          document.execCommand(SHORT[key][0], false, SHORT[key][1]);
        }
      }
    }
    later();
  });
  clampTripleClick(surface);
  surface.addEventListener("keydown", (ev) => {
    if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "k") { ev.preventDefault(); openAsk("link"); }
    if (ev.key === "[" && /\[$/.test(textBefore())) { ev.preventDefault(); document.execCommand("delete"); openAsk("mention"); }
  });
  const textBefore = () => {
    const sel = getSelection(), n = sel.anchorNode;
    return n && n.nodeType === 3 ? n.nodeValue.slice(0, sel.anchorOffset) : "";
  };
  // a paste or a drop goes through Markdown: what can't be said in it keeps only its words
  const insertFrom = (dt) => {
    const html = dt.getData("text/html"), text = dt.getData("text/plain");
    let md = text;
    if (html) md = MD.toMd(new DOMParser().parseFromString(html, "text/html").body);
    if (!md) return;
    document.execCommand("insertHTML", false, MD.toHtml(md, titles));
    sync();
  };
  surface.addEventListener("paste", (ev) => { if (!ev.clipboardData) return; ev.preventDefault(); insertFrom(ev.clipboardData); });
  surface.addEventListener("drop", (ev) => {
    ev.preventDefault();
    if (!ev.dataTransfer) return;
    const at = document.caretRangeFromPoint ? document.caretRangeFromPoint(ev.clientX, ev.clientY) : null;
    if (at) { const s = getSelection(); s.removeAllRanges(); s.addRange(at); }
    insertFrom(ev.dataTransfer);
  });
  const form = area.form;
  if (form) form.addEventListener("submit", (ev) => {
    sync();
    if (required && !area.value.trim()) {
      ev.preventDefault();
      askHint.textContent = "";
      surface.classList.add("md-invalid");
      surface.setAttribute("aria-invalid", "true");
      if (mode === "visual") surface.focus(); else area.focus();
    }
  });
  // "@" and a few letters offers the people the record may name (the live editor's own list, its script follows this one)
  const mentionRef = area.dataset.mentionRef;
  if (mentionRef && window.PH && window.PH.atPickerCE) { window.PH.atPickerCE(surface, mentionRef); window.PH.atPicker(area, mentionRef); }
  if (document.documentElement.dataset.editor === "markdown") setMode("source", true);
  try { document.execCommand("defaultParagraphSeparator", false, "p"); document.execCommand("styleWithCSS", false, false); } catch (err) { /* older browsers */ }
}

// ------------------------------------------------------------------ settings in a popup
// What is set of one part opens over the page in one dialog. A part of that part opens inside it, one level in, with a way back (never a
// dialog on a dialog), and Done keeps what was set or Cancel leaves it. The fields are made here too, so that every page that sets
// something of a part draws them the same. Nothing here knows what is being set.
const SET_ICONS = {
  x: '<path d="m6 6 12 12M18 6 6 18"/>', back: '<path d="m14 6-6 6 6 6"/>', next: '<path d="m10 6 6 6-6 6"/>', to: '<path d="M4 12h16m-6-6 6 6-6 6"/>',
  task: '<rect x="4" y="4" width="16" height="16" rx="3"/><path d="m8.5 12 2.5 2.5 4.5-5"/>', sign: '<path d="M4 20h16M6 15.5 15.5 6l3 3L9 18.5H6z"/>',
  bolt: '<path d="M13 3 5 13.5h6L10 21l9-11h-6.5z"/>', clock: '<circle cx="12" cy="12" r="8"/><path d="M12 7.5V12l3 2"/>',
  flag: '<path d="M6 21V4h11l-2.5 4L17 12H6"/>', check: '<path d="m5 12.5 4.5 4.5L19 7"/>', hand: '<rect x="4" y="4" width="16" height="16" rx="3"/>',
  lock: '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>', box: '<path d="M4 8h16v12H4zM3 4h18v4H3zM10 12h4"/>',
};
function setIcon(name) {
  const s = el("span", { class: "sp-icon", "aria-hidden": "true" });
  s.innerHTML = '<svg viewBox="0 0 24 24" focusable="false">' + (SET_ICONS[name] || "") + "</svg>";
  return s;
}
let setSeq = 0;  // for the ids the fields need, one count for the page

// The dialog. A level is { draw(body), which fills the body and answers { title, where, remove: { label, run } }; backWords: the words
// of a way back to it; fresh: just made, so its name is selected to be typed over }. ``how``: { levels, ok (the primary button's words),
// readonly, close (the name of the cross), check() (false: it stays open), done(levels), cancel(levels), focus (the name takes the focus) }.
function settingsPopup(host, o) {
  o = o || {};
  const head = el("div", { class: "sp-head" }), body = el("div", { class: "sp-body" + (o.body ? " " + o.body : ""), id: o.id || null });
  const foot = el("div", { class: "sp-foot" }), d = el("dialog", { class: "sp", tabindex: "-1" }, head, body, foot);
  host.append(d);
  let how = null, levels = [], made = {}, drawn = null;
  const controls = () => [...d.querySelectorAll("input, select, textarea, button, summary, a[href]")];
  const nameOf = (n) => n && d.contains(n) ? n.tagName + (n.getAttribute("data-key") || n.getAttribute("aria-label")
    || ((n.closest("label") || n).firstChild || n).textContent) : null;
  const find = (name, nth) => { const same = controls().filter((n) => nameOf(n) === name); return same[nth] || same[0]; };
  const placeOf = () => { const on = document.activeElement, name = nameOf(on);
    return name && { name, nth: controls().filter((n) => nameOf(n) === name).indexOf(on) }; };
  const top = () => levels[levels.length - 1];
  function draw() {
    later.delete(draw);
    const level = top(), same = drawn === level;
    if (!level) return;  // shut while a drawing waited
    if (same && mouseDown) return whenLetGo(draw);  // another level is asked for by a press that is over
    const was = same ? placeOf() : null, y = same ? body.scrollTop : 0;
    const more = same ? [...body.querySelectorAll("details.sp-more")].map((x) => x.open) : [];
    body.textContent = "";
    drawn = level;
    made = level.draw(body) || {};
    pickers(body);   // a list with a choice a module brought
    body.querySelectorAll("details.sp-more").forEach((x, i) => { if (more[i]) x.open = true; });
    d.setAttribute("aria-label", made.title || "");
    const nested = levels.length > 1, backTo = nested ? levels[levels.length - 2].backWords || "Back" : null;
    head.replaceChildren(...[
      nested ? el("button", { type: "button", class: "sp-x", "data-back": true, "aria-label": backTo, onclick: pop }, setIcon("back")) : null,
      el("div", { class: "sp-where" }, made.where || null),
      el("button", { type: "button", class: "sp-x", "data-close": true, "aria-label": how.close || (how.readonly ? "Close" : "Close without keeping the changes"),
        onclick: cancel }, setIcon("x"))].filter(Boolean));
    foot.replaceChildren(...[
      made.remove ? el("button", { type: "button", class: "sp-remove", onclick: made.remove.run }, made.remove.label) : null,
      el("span", { class: "sp-gap" }),
      how.readonly ? el("button", { type: "button", "data-close": true, onclick: cancel }, "Close")
        : nested ? el("button", { type: "button", class: "primary", "data-primary": true, onclick: pop }, backTo) : null,
      how.readonly || nested ? null : el("button", { type: "button", class: "secondary", "data-close": true, onclick: cancel }, "Cancel"),
      how.readonly || nested ? null : el("button", { type: "button", class: "primary", "data-primary": true, onclick: done }, how.ok || "Done")].filter(Boolean));
    body.scrollTop = y;
    const again = was && find(was.name, was.nth);
    if (again) again.focus({ preventScroll: true });
    else if (same && !d.contains(document.activeElement)) d.focus({ preventScroll: true });
  }
  function into() {  // a level just opened: its name takes the focus
    const first = body.querySelector("input.sp-name");
    if (!first || how.readonly) return d.focus({ preventScroll: true });
    first.focus();
    if (top().fresh) first.select();
  }
  function push(level) { level.from = placeOf(); levels.push(level); draw(); into(); }
  // leaving by a key, what the box holds is said first, while the popup is still open: as when a button is pressed with the mouse
  const sayBox = () => { const on = document.activeElement; if (d.contains(on) && on.matches("input, textarea")) on.blur(); };
  function pop() {
    sayBox();
    if (levels.length < 2) return cancel();
    const left = levels.pop();
    draw();
    const back = left.from && find(left.from.name, left.from.nth);
    (back || d).focus({ preventScroll: true });
  }
  function shut() { if (d.open) d.close(); levels = []; drawn = null; body.textContent = ""; }
  function cancel() { sayBox(); const f = how.cancel, were = levels.slice(); shut(); if (f) f(were); }
  function done() { sayBox(); if (how.check && how.check() === false) return; const f = how.done, were = levels.slice(); shut(); if (f) f(were); }
  d.addEventListener("keydown", (ev) => {
    if (ev.defaultPrevented) return;  // a list that is open closes first
    if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); pop(); }
    else if (ev.key === "Enter" && ev.target.matches("input:not([type=checkbox]):not([type=radio]):not([role=combobox])")) {
      ev.preventDefault();
      const b = foot.querySelector("[data-primary]");
      if (b) b.click();
    }
  });
  d.addEventListener("cancel", (ev) => { ev.preventDefault(); pop(); });  // the other ways a browser asks a dialog to close
  // a click beside it: pressed there too, so that text selected from a box and let go outside leaves nothing
  const beside = (ev) => { const r = d.getBoundingClientRect();
    return ev.target === d && (ev.clientX < r.left || ev.clientX > r.right || ev.clientY < r.top || ev.clientY > r.bottom); };
  let pressed = false;
  d.addEventListener("pointerdown", (ev) => { pressed = beside(ev); });
  d.addEventListener("click", (ev) => { const was = pressed; pressed = false; if (was && beside(ev)) cancel(); });
  return {
    el: d, body, draw, push, pop, shut,
    isOpen: () => d.open,
    levels: () => levels.slice(),
    open(next) {
      how = next; levels = how.levels.slice(); drawn = null;
      draw();
      if (!d.open) d.showModal();
      body.scrollTop = 0;
      if (how.focus) into(); else d.focus({ preventScroll: true });
    },
  };
}

// a word at the foot of the page, with one thing to press about it
function settingsToast(host) {
  const words = el("span"), act = el("button", { type: "button", class: "subtle" });
  const box = el("div", { class: "sp-toast", hidden: true }, el("div", { role: "status" }, words), act);
  host.append(box);
  let run = null;
  const hide = () => { box.hidden = true; words.textContent = ""; };
  act.addEventListener("click", () => { hide(); run(); });
  return { hide, say(text, action, f) { words.textContent = text; act.textContent = action; run = f; box.hidden = false; } };
}

// The fields: each is bound to a key of an object, writes it as it is changed and says so (``changed(rebuild)``; ``rebuild``: what is
// shown depends on it). ``data-k`` names the key, for whatever leads to a field.
function settingsFields(changed) {
  const said = (o) => (o.help ? el("small", {}, o.help) : null);
  const f = {};
  f.text = (label, obj, k, o) => {
    o = o || {};
    const attrs = { value: obj[k] === undefined || obj[k] === null ? "" : String(obj[k]), placeholder: o.placeholder || "",
      oninput: (ev) => { obj[k] = o.number ? (ev.target.value === "" ? undefined : Number(ev.target.value)) : ev.target.value; changed(false); } };
    if (o.onchange) { delete attrs.oninput; attrs.onchange = (ev) => o.onchange(ev.target.value); }
    const known = o.offers ? el("datalist", { id: "sp-offers-" + (++setSeq) }) : null;  // what it may be: offered, not the only words taken
    if (known) Object.assign(attrs, { list: known.id, onfocus: () => known.replaceChildren(...o.offers().map(([v, t]) => el("option", { value: v }, t))) });
    const ctl = o.area ? el("textarea", Object.assign({ rows: o.rows || 3 }, attrs))
      : el("input", Object.assign({ type: o.number ? "number" : o.type || "text" }, attrs));
    return el("label", { "data-k": k }, label, ctl, known, said(o), o.under ? o.under() : null);
  };
  f.name = (label, obj, k, o) => {  // the name of the part, as a heading that is typed in
    o = o || {};
    return el("div", { class: "sp-title", "data-k": k }, el("input", { type: "text", class: "sp-name", "aria-label": label,
      value: obj[k] === undefined || obj[k] === null ? "" : String(obj[k]), placeholder: o.placeholder || label, autocomplete: "off",
      oninput: (ev) => { obj[k] = ev.target.value; if (o.after) o.after(ev.target.value); changed(false); } }), o.help ? el("small", {}, o.help) : null);
  };
  f.select = (label, obj, k, options, o) => {
    o = o || {};
    const s = el("select", { onchange: (ev) => { obj[k] = ev.target.value || undefined; if (o.after) o.after(); changed(!!o.rebuild); } },
      o.blank !== undefined ? el("option", { value: "" }, o.blank) : null,
      options.map(([v, t, from]) => el("option", { value: v, "data-from": from || null, selected: String(obj[k] ?? "") === String(v) ? "selected" : null },
        from ? `${t} (from ${from})` : t)));
    return el("label", { "data-k": k }, label, s, said(o));
  };
  f.bool = (label, obj, k, o) => el("label", { class: "radio", "data-k": k }, el("input", { type: "checkbox", checked: !!obj[k],
    onchange: (ev) => { obj[k] = ev.target.checked; changed(!!(o && o.rebuild)); } }), o && o.help ? el("span", {}, label, el("small", {}, o.help)) : label);
  f.checks = (label, obj, k, options, o) => {
    o = o || {};
    const cur = new Set(obj[k] || []);
    const box = el("div", { class: "checks" }, options.length ? options.map(([v, t, from]) => el("label", {},
      el("input", { type: "checkbox", value: v, checked: cur.has(v), onchange: (ev) => {
        const now = new Set(obj[k] || []); ev.target.checked ? now.add(v) : now.delete(v);
        obj[k] = options.map(([x]) => x).filter((x) => now.has(x)).concat([...now].filter((x) => !options.some(([y]) => y === x)));
        changed(false); } }), t, fromMark(from))) : el("span", { class: "muted" }, o.none || "none"));
    return el("label", { "data-k": k }, label, box, said(o));
  };
  f.csv = (label, obj, k, o) => {
    o = o || {};
    return el("label", { "data-k": k }, label, el("input", { type: "text", value: (obj[k] || []).join(", "), placeholder: o.placeholder || "",
      oninput: (ev) => { obj[k] = ev.target.value.split(",").map((x) => x.trim()).filter(Boolean); changed(false); } }), said(o));
  };
  f.switchRow = (label, obj, k, o) => {  // on or off, with a sentence on what it does
    const id = "sp-switch-" + (++setSeq);
    return el("label", { class: "sp-switch", "data-k": k }, setIcon(o.icon),
      el("span", {}, el("b", { id: id + "-l" }, label), el("small", { id }, o.help)),
      el("input", { type: "checkbox", role: "switch", class: "switch", "data-key": k, checked: !!obj[k], disabled: !!o.disabled,
        "aria-labelledby": id + "-l", "aria-describedby": id, onchange: (ev) => { obj[k] = ev.target.checked; changed(true); } }));
  };
  // one of a few, each a button that is picked: [value, what it shows, a class, whether it cannot be taken, why]
  f.choice = (label, k, value, options, pick, o) => {
    const name = "sp-choice-" + (++setSeq);
    return el("fieldset", { class: "sp-pick" + (o && o.tags ? " tags" : ""), "data-k": k }, el("legend", {}, label),
      options.map(([v, shows, cls, off, why]) => el("label", { title: off ? why : null },
        el("input", { type: "radio", name, value: v, "data-key": k + ":" + v, checked: value === v, disabled: !!off, onchange: () => pick(v) }),
        el("span", { class: cls || null }, shows))));
  };
  // several of a few, each a button that stays pressed: [value, what it shows]
  f.press = (label, k, on, options, toggle) => el("fieldset", { class: "sp-pick", "data-k": k }, el("legend", {}, label),
    options.map(([v, shows]) => el("label", {}, el("input", { type: "checkbox", value: v, "data-key": k + ":" + v, checked: on.includes(v),
      onchange: (ev) => toggle(v, ev.target.checked) }), el("span", {}, shows))));
  f.section = (title, hint, ...kids) => el("section", { class: "sp-sec" },
    title ? el("h3", {}, title, hint ? el("small", {}, hint) : null) : null, kids);
  f.two = (...kids) => el("div", { class: "sp-two" }, kids);
  f.cards = (...kids) => el("div", { class: "sp-two sp-cards" }, kids);  // switches, the two of a row as tall as each other
  f.more = (open, ...kids) => el("details", { class: "sp-more", open: !!open }, el("summary", {}, "More"), el("div", {}, kids));
  f.row = (lead, title, sub, onclick, o) => el("button", Object.assign({ type: "button", class: "sp-row", onclick }, o || {}), lead,
    el("span", { class: "sp-row-words" }, el("b", {}, title), sub ? el("small", {}, sub) : null), setIcon("next"));
  // [words, icon, what it does, why it cannot]
  f.adds = (items) => el("div", { class: "sp-adds" }, items.map(([words, icon, run, off]) => el("button",
    { type: "button", class: "secondary", disabled: !!off, title: off || null, onclick: run }, icon ? setIcon(icon) : null, words)));
  // things chosen, each a chip that opens (``open``) and can be taken off (``drop``); ``add``: what stands after them
  f.chips = (label, k, items, add, help) => el("fieldset", { class: "sp-chips", "data-k": k }, el("legend", {}, label),
    el("div", {}, items.map((x) => el("span", { class: "chip on" },
      x.open ? el("button", { type: "button", class: "sp-chip-open", onclick: x.open }, x.words) : el("span", {}, x.words),
      el("button", { type: "button", class: "subtle", "aria-label": "Take off " + x.words, title: "Take off", onclick: x.drop }, "×"))), add),
    help ? el("small", {}, help) : null);
  return f;
}

// ------------------------------------------------------------------ the editor
// A workflow as its states and the ways out of them (nova/states.py). The diagram has the whole width: where a record
// enters, each state with its work and its ways out, and the automations on each way; what is selected is set in a
// popup over it (``settingsPopup``). The hub writes the text (nova/web/workflow_editor.py): the model is sent to be checked, shown in
// the text tab, and proposed. A workflow in the old form (a list of steps) is never opened here, and never converted.
const TONES = { waiting: "default", active: "inprogress", attention: "moved", done: "success", ended: "removed" };
let flowSeq = 0;  // for the ids of the details panels, one count for the page
function editor(root, boot) {
  boot = boot || JSON.parse(document.getElementById("wf-boot").textContent);
  const cat = boot.catalog, ro = !!boot.readonly;  // read only: the workflow's own page draws the graph, nothing more
  const list = (v) => (v ? (Array.isArray(v) ? v : [v]) : []);
  function norm(d) {  // the lists the text may have left out, or written as one table
    d.start = d.start && typeof d.start === "object" && !Array.isArray(d.start) ? d.start : {};
    d.start.do = list(d.start.do);
    d.state = list(d.state);
    d.edge = list(d.edge);
    for (const s of d.state) s.work = list(s.work);
    for (const e of d.edge) e.do = list(e.do);
    return d;
  }
  const keys = root.querySelectorAll(".legend-fold"), phone = matchMedia("(max-width:640px)");
  const fold = () => keys.forEach((d) => { d.open = !phone.matches; });  // on a phone the key waits to be asked for
  phone.addEventListener("change", fold); fold();
  let wf = boot.data ? norm(boot.data) : null;
  let words = boot.words || {};  // each condition, in words (the hub says them)
  let gateWords = boot.gate_words || {};  // each gate with its settings, in words, by how it is written (nova/web/gate_pages.py)
  const sourceWords = Object.assign({}, boot.source_words);  // each source a step names, in words
  let sel = null;  // what the panel edits: { type: "start" | "state" | "work" | "edge" | "do", obj, owner }
  let tab = wf ? "visual" : "toml", lastSent = null, lastRes = null, timer = null, checking = 0;
  let sayers = [];  // the panel's "reads as" lines, refreshed when the hub says the conditions
  let firstWords = null;  // "Add the first state", over an empty diagram
  let bad = new Set(), lastShown = null;  // the parts of the model the problems shown are about

  const canvas = root.querySelector(".wf-canvas");
  const tomlBox = root.querySelector("#wf-toml"), status = root.querySelector("#wf-status");
  if (status && !status.hasAttribute("aria-live")) status.setAttribute("aria-live", "polite");
  let dirty = false;  // unsaved changes: the page asks before it is left
  window.addEventListener("beforeunload", (ev) => { if (dirty) { ev.preventDefault(); ev.returnValue = ""; } });
  const form = root.querySelector("#wf-propose"), sourceIn = form && form.querySelector("input[name=source]");
  const modelIn = form && form.querySelector("input[name=model]");

  const human = (k) => { const t = String(k || "").replace(/[_-]+/g, " ").trim(); return t ? t[0].toUpperCase() + t.slice(1).toLowerCase() : t; };
  const stateById = (id) => wf.state.find((s) => s.id === id);
  const stateName = (id) => { const s = stateById(id); return s ? s.label || human(s.id) : id ? "a state that is not there" : "no state chosen"; };
  const edgeName = (e) => e.label || human(e.id);
  const roleName = (id) => (cat.roles.find((r) => r.id === id) || {}).name || human(id);
  const said = (c) => words[c] || "a condition holds";
  const stepTitle = (o) => o.title || human(o.id);
  const allSteps = () => [...wf.start.do, ...wf.state.flatMap((s) => s.work), ...wf.edge.flatMap((e) => e.do)];
  const outOf = (sid) => wf.edge.filter((e) => e.from === sid);
  // whether the work on a record is finished in a state: its author says so (``terminal``). Of a version only shown, one from before the
  // mark among them, the hub says it (``Hub.finished_in``)
  const finishedIn = (s) => s.terminal ?? (boot.finished || []).includes(s.id);
  const rests = (s) => !!s && s.terminal === true && !s.work.length;   // finished, with nothing waiting: a way out of it pulls the record back
  const pullsBack = (e) => !e.by_automation && rests(stateById(e.from)) && !!stateById(e.to) && !stateById(e.to).terminal;
  const more = (...inside) => el("details", {}, el("summary", {}, "More"), ...inside);
  const automated = (s) => s.work.length > 0 && s.work.every((w) => w.kind === "automation" || w.kind === "wait");
  const kindOf = (type, o) => (type === "do" ? "automation" : o.kind || "task");
  // work an agent of this hub could take, as the hub says (Engine.agents_could: an agent holds the role, and may take
  // on the risk and the skill); before the hub has said, what the work's own words allow
  let agentWork = Array.isArray(boot.agent_work) ? new Set(boot.agent_work) : null;
  const agentsMay = (o, kind) => (agentWork ? agentWork.has(o.id) : (kind === "task" || kind === "gate") && !o.persons_only
    && !list(o.gates).some((x) => x.gate === "a-person")
    && !(kind === "gate" && o.signer === "person"));
  // an automation that only sends the record elsewhere when its condition holds (a diversion with no action or
  // block): no stop of its own. On where the record enters, it is a way in to its state; on an edge, a way the edge
  // may go instead
  const routeOnly = (a) => !!a.to && !a.action && !a.block;
  const dur = (d) => { const m = /^(\d+)([mhdw])$/.exec(String(d || "").trim()); if (!m) return String(d || "");
    return `${m[1]} ${{ m: "minute", h: "hour", d: "day", w: "week" }[m[2]]}${m[1] === "1" ? "" : "s"}`; };
  const timingOf = (s) => [s.for ? "waits " + dur(s.for) : "", s.at ? "waits until a set time" : "",
    s.until ? "waits until " + said(s.until) : "", s.timeout ? "gives up after " + dur(s.timeout) : "",
    s.due ? (/^\d+[mhdw]$/.test(String(s.due).trim()) ? "due in " + dur(s.due) : "due by a date the record holds") : ""]
    .filter(Boolean).join("; ");

  // ---- the states, as the workflow's page shows them, each part a button that selects it
  const pop = settingsPopup(root, ro ? { body: "wf-detail" } : { id: "wf-panel" }), panel = pop.body;
  const toast = ro ? null : settingsToast(root);
  let quiet = false;  // a part is being selected on the drawing, not opened
  function choose(type, obj, owner) {
    if (ro) { view(type, obj, owner); return; }
    sel = obj ? { type, obj, owner } : null; showGraph();
    shown = pathOf(sel);
    if (sel && !quiet) openAt([sel]);
  }
  // ---- read only: what a click on a state, a way out or an automation says (boot.details, built by the hub from the
  // compiled workflow: nova/web/flow_details.py), in the same popup, read only; the one selected is drawn marked; Escape
  // or Close puts it away and gives focus back to what was selected.
  const det = boot.details || null;
  let viaKey = false;  // the last activation came from the keyboard: focus goes to the panel
  const detail = ro ? pop.body : null;
  const keyOf = (type, obj, owner) => type === "state" ? "state:" + obj.id : type === "edge" ? "edge:" + obj.id
    : type === "start" ? "start" : "do:" + (owner === wf.start ? "start" : owner.id) + ":" + obj.id;
  const panelOf = (type, obj, owner) => !det ? null : type === "state" ? det.states[obj.id] : type === "edge" ? det.edges[obj.id]
    : type === "start" ? det.start : owner === wf.start ? det.start : det.edges[owner.id];
  const focusKey = (k) => { const n = canvas.querySelector(`[data-pick="${CSS.escape(k)}"]`); if (n) n.focus({ preventScroll: true }); };
  function view(type, obj, owner, opt) {
    opt = Object.assign({}, opt); if (viaKey) { opt.keyboard = true; viaKey = false; }
    if (type === "work") { opt.anchor = obj.id; type = "state"; obj = owner; owner = null; }  // a click on its work: the state, with that work marked
    const keyed = keyOf(type, obj, owner);
    sel = { type, obj, owner, key: keyed, anchor: opt.anchor || (type === "do" ? obj.id : null) };
    showGraph();
    showView(!!opt.keyboard);
  }
  function showView(keyboard) {
    const d = sel && panelOf(sel.type, sel.obj, sel.owner);
    if (!d) { closeView(false); return; }
    if (pop.isOpen()) pop.draw();
    else pop.open({ readonly: true, close: "Close the details", cancel: () => closeView(true),
      levels: [{ draw: () => { const now = panelOf(sel.type, sel.obj, sel.owner); renderDetail(now); return { title: now.title }; } }] });
    pop.body.scrollTop = 0;
    if (keyboard) detail.querySelector("h3").focus();
    const mark = sel.anchor && detail.querySelector(`[data-anchor="${CSS.escape(sel.anchor)}"]`);
    if (mark) { mark.classList.add("hl"); mark.scrollIntoView({ block: "nearest" }); }
  }
  function closeView(refocus) {
    const key = sel && sel.key;
    sel = null;
    pop.shut();
    showGraph();
    if (refocus && key) focusKey(key);
  }
  function renderDetail(d) {
    const pick = (k) => { const [kind, id] = k === "start" ? ["start", ""] : k.split(":");
      if (kind === "state") view("state", stateById(id), null, { keyboard: true });
      else if (kind === "edge") view("edge", wf.edge.find((x) => x.id === id), null, { keyboard: true });
      else view("start", wf.start, null, { keyboard: true }); };
    const item = (it) => {
      const text = [it.k ? el("strong", { class: "wf-k" }, it.k + ": ") : null, it.t || ""];
      const body = it.pick ? el("button", { type: "button", class: "wf-link", onclick: () => pick(it.pick) }, text) : el("span", {}, text);
      return el("li", { class: "wf-item" + (it.id ? " do" : ""), "data-anchor": it.id || null },
        body, it.tag ? el("span", { class: "wf-tag" + (it.tag === "AI" ? " ai" : "") }, it.tag) : null,
        it.s ? el("small", { class: "wf-s" }, it.s) : null,
        it.extra ? el("small", { class: "wf-extra" }, it.more) : it.more ? el("details", {}, el("summary", {}, "Show"), el("p", { class: "wf-more" }, it.more)) : null,
        (it.tables || []).map((t) => el("table", { class: "wf-rows" }, el("caption", {}, t.h),
          el("thead", {}, el("tr", {}, t.head.map((h) => el("th", { scope: "col" }, h)))),
          el("tbody", {}, t.rows.map((r) => el("tr", {}, r.map((c, i) => el(i ? "td" : "th", i ? { "data-h": t.head[i] } : { scope: "row" }, c))))))));
    };
    detail.append(
      el("h3", { tabindex: "-1", id: "wfd-" + (++flowSeq) }, d.title),
      el("p", { class: "wf-sub" }, el("code", {}, d.sub), (d.chips || []).map((c) => el("span", { class: "wf-chip" }, c))),
      ...d.sections.map((sec) => el("section", { class: "wf-sec", "data-anchor": sec.id || null },
        el("h4", {}, sec.h), el("ul", {}, sec.items.map(item)))));
  }
  // ---- the workflow as a graph: each state a box with its work, each automation a box of its own on the way (it is
  // a stop the record passes through), each way out an arrow, named on its first leg. An automation that only sends
  // the record elsewhere is no stop: on an edge it is an arrow of its own (named by its title), and where a record
  // enters by one it is said on the state it enters. In the editor, select anything to change it; drag from a state's
  // right-hand port onto a state to add a way out between them.
  const SW = 236, AW = 200, AH = 46, LINE = 19, LINE2 = 32, STEP = 15;  // STEP: a further quiet line
  // the boxes are parts of the page, so their words keep to the page's type scale
  const W_FONT = FONT(12, 500), S_FONT = FONT(12, 500), N_FONT = FONT(14, 600), B_FONT = FONT(12, 600), L_FONT = FONT(12, 600);
  // what a proposed version adds or changes (boot.marks, nova/web/flow_changes.py): a tag on the part, which rings it,
  // and in its accessible name
  const marks = boot.marks || {};
  const mk = (kind, o) => (marks[kind] || {})[o.id];
  const tagOf = (m) => (m ? { t: m, k: m.toLowerCase() } : undefined);
  const TAG_W = 62;  // the room a row's tag takes
  const saidNew = (m, t) => (m ? t + ", " + m.toLowerCase() : t);
  function workLines(w, kind, room) {  // a work's title and who does it: one line when they fit, else two
    const title = stepTitle(w);
    const who = kind === "task" || kind === "gate" ? (w.role ? roleName(w.role) : "") : kind === "wait" ? timingOf(w) || "waits" : "";
    const one = title + (who ? " · " + who : "");
    if (textWidth(one, W_FONT) <= room) return [{ t: one }];
    if (!who) return wrapText(title, room, W_FONT, 2).map((t) => ({ t }));
    return [{ t: fit(title, room, W_FONT) }, { t: fit(who, room, S_FONT), s: true }];
  }
  const ACTION_NAMES = { "record.update": "Changes the record", "record.create": "Makes a record", "record.child": "Makes a record under it",
    "record.comment": "Writes a comment", "record.advance": "Moves a record on", "record.assign": "Gives the record to someone", "message.send": "Sends a message",
    "notice.send": "Tells people", "screen.show": "Shows a screen", "workflow.start": "Starts a workflow", "context.set": "Keeps values", "booking.book": "Books a slot" };
  const actionName = (id) => ACTION_NAMES[id] || human(String(id).split(".").pop());  // words, never the action's id
  const doKind = (a) => a.block ? ((cat.blocks || {})[a.block] || {}).title || "a block" : a.action ? actionName(a.action) : "automation";
  const inWords = (a) => wrapText("↳ enters here when " + said(a.when), SW - 22 - (mk("do", a) ? TAG_W : 0), S_FONT, 2);
  function nodes() {
    const ns = new Map();
    const add = (n) => { while (ns.has(n.id)) n.id += "'"; ns.set(n.id, n); return n; };  // an id typed twice is two boxes
    const entries = new Map(), diverts = [];
    for (const a of wf.start.do) if (routeOnly(a) && stateById(a.to)) (entries.get(a.to) || entries.set(a.to, []).get(a.to)).push(a);
    add({ id: "@start", kind: "start", obj: wf.start, w: 96, h: 40 });
    for (const s of wf.state) {
      const ins = entries.get(s.id) || [], inLines = ins.map(inWords);
      const rows = s.work.map((w) => {
        const kind = kindOf("work", w), ai = agentsMay(w, kind);
        const lines = workLines(w, kind, SW - 29 - (ai ? 40 : 10) - (mk("work", w) ? TAG_W : 0));
        return { w, kind, ai, lines, h: lines.length > 1 ? LINE2 : LINE };
      });
      const note = bad.has(s) ? "! problem" : automated(s) ? "automated" : finishedIn(s) ? "finished" : "";
      // in the editor a card is only as wide as its words, so a small workflow is seen whole
      const w = ro ? SW : Math.min(SW, Math.ceil(Math.max(130, 32 + textWidth(stateName(s.id), N_FONT) + textWidth(note, S_FONT),
        ...rows.flatMap((r) => r.lines.map((l) => textWidth(l.t, W_FONT) + (r.ai ? 77 : 47))),
        ...inLines.flatMap((ls) => ls.map((t) => textWidth(t, S_FONT) + 30)))));
      const h = 38 + inLines.reduce((t, l) => t + LINE + STEP * (l.length - 1), 0)
        + (rows.length ? rows.reduce((t, r) => t + r.h, 0) : LINE) + 14;
      add({ id: "s:" + s.id, kind: "state", obj: s, w, h, rows, ins, inLines, note });
    }
    const chains = [];
    const chain = (e, type, from) => {
      const ids = [from], on = type === "start" ? "start" : e.id;
      e.do.forEach((a) => {
        if (routeOnly(a)) {  // drawn from the stop before it (where what it reads was done), never a stop itself
          if (stateById(a.to)) diverts.push({ a, e, from: ids[ids.length - 1], to: "s:" + a.to });
          return;
        }
        // its title in whole words on up to three lines, and when it runs (or what does it) on up to two
        const tl = wrapText(stepTitle(a), AW - 46, B_FONT, 3), sl = wrapText(a.when ? "only when " + said(a.when) : doKind(a), AW - 46, S_FONT, 2);
        ids.push(add({ id: `a:${on}:${a.id}`, kind: "do", obj: a, owner: e, w: AW, h: AH + 15 * (tl.length - 1) + STEP * (sl.length - 1), tl, sl }).id);
      });
      if (e.to && stateById(e.to)) ids.push("s:" + e.to);
      chains.push({ e, type, ids });
    };
    chain(wf.start, "start", "@start");
    for (const e of wf.edge) if (stateById(e.from)) chain(e, "edge", "s:" + e.from);
    return { ns, chains, diverts };
  }
  // ---- the graph is drawn by the node graph component (window.NovaNodeGraph, a vendored script the page asks for):
  // nodes() is the model and the sizes of the boxes, graphData() says it in plain data, and the component lays it out,
  // draws it and says what was picked and, in the editor, what was joined or deleted
  let graph = null, marked = null;  // marked: the pick of what the editor's panel is open on
  const chosen = new Map(), stages = new Map();  // what a pick of the graph does; the state of each box that takes wires
  function graphData() {
    const { ns, chains, diverts } = nodes();
    const isSel = (o) => !!sel && sel.obj === o;
    const edgeOn = (e) => isSel(e) || (!!sel && sel.type === "do" && sel.owner === e);
    const can = (pick, fn, obj) => {
      if (!ro) { while (chosen.has(pick)) pick += "'"; if (sel && sel.obj === obj) marked = pick; }
      chosen.set(pick, fn);
      return pick;
    };
    chosen.clear(); stages.clear(); marked = null;
    const flawed = (o) => bad.has(o), ailing = (o) => (flawed(o) ? " — has a problem" : "");
    const flag = { t: "!", k: "problem" };
    const boxes = [...ns.values()].map((n) => {
      const box = { id: n.id, kind: n.kind, w: n.w, h: n.h };
      if (n.kind === "start") return Object.assign(box, { pill: true, title: (flawed(n.obj) ? "! " : "") + "Enters", tag: tagOf(marks.start), on: isSel(n.obj),
        label: saidNew(marks.start, "Where a record enters") + ailing(n.obj), pick: can("start", () => choose("start", wf.start), wf.start) });
      if (n.kind === "do") {
        const a = n.obj;
        return Object.assign(box, { mark: flawed(a) ? flag : { t: "A", k: "automation" }, title: n.tl, lines: n.sl, tag: tagOf(mk("do", a)), on: isSel(a),
          tip: `${stepTitle(a)} — done automatically (${doKind(a)})${a.when ? ", only when " + said(a.when) : ""}`,
          label: saidNew(mk("do", a), "Automation: " + stepTitle(a)) + ailing(a), pick: can(keyOf("do", a, n.owner), () => choose("do", a, n.owner), a) });
      }
      const s = n.obj, ends = finishedIn(s) || !outOf(s.id).length, note = n.note;
      const ins = n.ins.map((a, k) => ({  // a record already further on enters here, when its condition holds
        h: LINE + STEP * (n.inLines[k].length - 1), lines: n.inLines[k].map((t) => ({ t, s: true })), on: isSel(a),
        title: `${stepTitle(a)}: a record enters here when ${said(a.when)}`, label: saidNew(mk("do", a), "Enters here: " + stepTitle(a)) + ailing(a),
        mark: flawed(a) ? flag : undefined, tag: tagOf(mk("do", a)),
        pick: can(`in:${s.id}:${k}`, () => choose("do", a, wf.start), a) }));
      const rows = n.rows.map((r) => {
        const w = r.w, ki = r.kind === "gate" ? ["gate", "D"] : r.kind === "task" ? ["task", "T"] : ["automation", "A"];
        const who = det && det.states[s.id] && (det.states[s.id].agents || {})[w.id];  // the agents that could take it, by name
        return { h: r.h, mark: flawed(w) ? flag : { t: ki[1], k: ki[0] }, lines: r.lines, ai: r.ai, tag: tagOf(mk("work", w)), on: isSel(w) || (!!sel && sel.anchor === w.id),
          title: stepTitle(w) + (w.role ? " · " + roleName(w.role) : "") + (timingOf(w) ? " — " + timingOf(w) : "")
            + (r.ai ? " — an agent here could do it" + (who && who.length ? ": " + who.join(", ") : "") : ""),
          label: saidNew(mk("work", w), `${ki[0] === "gate" ? "Decision" : ki[0] === "task" ? "Task" : "Automation"}: ${stepTitle(w)}`) + ailing(w),
          pick: can(`work:${s.id}:${w.id}`, () => choose("work", w, s), w) };
      });
      return Object.assign(box, { title: fit(stateName(s.id), n.w - 24 - (note ? textWidth(note, S_FONT) + 8 : 0), N_FONT),
        note, tag: tagOf(mk("state", s)), tone: TONES[s.tone] || "default", rows: [...ins, ...rows], lines: s.work.length ? [] : [ends ? "No work here" : "No work here: it waits"],
        on: isSel(s), tip: stateName(s.id) + (s.help ? " — " + s.help : ""), label: saidNew(mk("state", s), "State: " + stateName(s.id)) + ailing(s),
        connect: !ro, pick: can("state:" + s.id, () => choose("state", s), s) });
    });
    for (const n of ns.values()) if (n.kind === "state") stages.set(n.id, n.obj);
    const wires = [], used = new Set();
    const wire = (id, from, to, o) => {  // a wire keeps its id as others come and go, so its name keeps the focus
      while (used.has(id)) id += "'";
      used.add(id);
      wires.push(Object.assign({ id, from, to }, o));
    };
    const named = (text, tip, label, pick, fn, obj) => ({ text: fit((flawed(obj) ? "! " : "") + text, 210, L_FONT), tip,
      label: label + ailing(obj), pick: can(pick, fn, obj) });
    // a name alone ("Withdraw the submission") is the same on many ways: what is read aloud says from where to where
    const fromTo = (e, to) => ", from " + stateName(e.from) + (to ? " to " + stateName(to) : ", not going anywhere yet");
    const byId = new Map(boxes.map((b) => [b.id, b]));
    for (const c of chains) {
      const e = c.e, from = c.type === "start" ? null : stateById(e.from), auto = !!from && automated(from);
      const cond = c.type !== "start" && !!e.when, on = edgeOn(e);
      const name = c.type === "start" ? e.label || "Filed" : edgeName(e);
      const n = c.type !== "start" ? e.do.length : 0;  // what it runs
      const when = e.when ? (auto ? " — when " : " — offered only when ") + said(e.when) : auto ? " — otherwise" : "";
      const more = (auto ? "; taken automatically, with no one's click" : "") + (n ? `; runs ${n} automation${n === 1 ? "" : "s"} on the way` : "");
      const tip = (c.type === "start" ? "where a record enters" : name + when) + more;
      const m = c.type !== "start" && mk("edge", e);
      const label = c.type === "start" ? tip : saidNew(m, name + fromTo(e, stateById(e.to) && e.to) + when + more);
      const pickE = () => choose(c.type === "start" ? "start" : "edge", e);
      const pickKey = c.type === "start" ? "start" : "edge:" + e.id;
      const way = c.type === "start" ? "start" : "e:" + e.id, own = way + ":1";  // own: the wire that carries the name
      for (const id of c.ids) {  // its automations are read after the state it leaves, way by way
        const box = byId.get(id);
        if (box.kind !== "do") continue;
        box.after = c.ids[0]; box.way = own;
        box.label += c.type === "start" ? ", on the way a record enters" : ", on " + name + " from " + stateName(e.from);
      }
      if (c.ids.length === 1) {  // nowhere to go yet: a stub, still named and selectable
        wire(own, c.ids[0], null, Object.assign({ cond: true, on },
          c.type !== "start" ? Object.assign(named(name + " → ?", tip + " (choose where it goes)", label + " (choose where it goes)", pickKey, pickE, e), { auto, count: n }) : {}));
        continue;
      }
      for (let i = 1; i < c.ids.length; i++) {  // its name on its first leg
        wire(way + ":" + i, c.ids[i - 1], c.ids[i], Object.assign({ cond, on, auto },
          i === 1 && c.type !== "start" ? Object.assign(named(name, tip, label, pickKey, pickE, e), { count: n, tag: tagOf(m) }) : {}));
      }
    }
    for (const d of diverts) {  // a way the edge may go instead, when its condition holds
      const enters = d.e === wf.start;  // a record may enter in another state than its first
      const tip = `${stepTitle(d.a)}: ${enters ? "a record" : edgeName(d.e)} ${enters ? "enters in" : "goes to"} ${stateName(d.a.to)} instead when ${said(d.a.when)}`;
      const label = saidNew(mk("do", d.a), stepTitle(d.a) + (enters ? ", to " + stateName(d.a.to) : fromTo(d.e, d.a.to)) + (d.e.to ? " instead of " + stateName(d.e.to) : "")
        + ", on " + (enters ? "the way a record enters" : edgeName(d.e)) + ", when " + said(d.a.when));
      wire(`d:${enters ? "start" : d.e.id}:${d.a.id}`, d.from, d.to, Object.assign({ cond: true, alt: true, on: isSel(d.a), tag: tagOf(mk("do", d.a)) },
        named(stepTitle(d.a), tip, label, keyOf("do", d.a, d.e), () => choose("do", d.a, d.e), d.a)));
    }
    for (const n of ns.values()) if (n.kind === "do") {  // an automation that sends the record on, or back when it fails
      for (const [k, fail] of [["to", false], ["on_fail", true]]) {
        if (!n.obj[k] || !stateById(n.obj[k])) continue;
        wire(n.id + ":" + k, n.id, "s:" + n.obj[k], { fail, cond: true, muted: !fail, text: fail ? "if it fails" : "sends it on",
          tip: (fail ? "if it fails, to " : "and sends it to ") + stateName(n.obj[k]) });
      }
    }
    const heard = new Map();  // two stops never go by one name: a second of the same says it is the second
    for (const o of [...boxes, ...wires]) if (o.pick && o.label) {
      const k = (heard.get(o.label) || 0) + 1;
      heard.set(o.label, k);
      if (k > 1) o.label += ` (${k})`;
    }
    return { nodes: boxes, edges: wires };
  }
  // a workflow with only its start: nothing to check yet
  const empty = () => !wf.state.length && !wf.edge.length && !wf.start.do.length;
  function showGraph() {
    if (!wf || (!ro && pop.isOpen())) return;  // nothing changes in the drawing until Done
    if (!ro) {
      if (!firstWords) canvas.before(firstWords = el("p", { class: "muted ed-first" }, "Add the first state"));
      firstWords.hidden = !!wf.state.length;
    }
    try {
      if (!window.NovaNodeGraph) throw new Error("the node graph's script is not there");
      const data = graphData();
      const props = Object.assign(data, { selected: ro ? sel && sel.key : marked,
        label: "The workflow as a graph: its states, the automations on the way, and the ways out" });
      if (graph) graph.update(props);
      else graph = window.NovaNodeGraph.create(canvas, Object.assign(props, { storageKey: boot.graph || null,
        onPick: (pick, how) => {
          if (pick === null) { if (sel) choose(null); return; }  // a click on the drawing beside everything
          const fn = chosen.get(pick);
          if (!fn) return;
          viaKey = !!(how && how.keyboard); fn(); viaKey = false;
        } }, ro ? {} : {
        onConnect: (from, to) => { const a = stages.get(from), b = stages.get(to); if (a && b) addEdge(a, b); },
        onDelete: (pick) => { const fn = chosen.get(pick); if (fn) { quiet = true; fn(); quiet = false; removeSelected(); } } }));
    } catch (err) {
      console.error(err);
      graph = null;
      canvas.textContent = "";
      canvas.append(el("p", { class: "muted" }, "The graph could not be loaded. Reload the page to try again."));
    }
  }
  // the boxes are sized by their words as measured: once the fonts are in, measure and draw them again
  const late = !!document.fonts && !document.fonts.check(N_FONT);  // the graph is first drawn without its font
  if (document.fonts) Promise.all([W_FONT, S_FONT, N_FONT].map((f) => document.fonts.load(f))).then(() => {
    if (late && !ro && graph) { graph.destroy(); graph = null; }  // in the editor, a view taken of wrong widths is not kept
    showGraph();
  }, () => {});
  if (ro) { showGraph(); return; }
  // ---- undo: the model as it was after each change, and what was selected before and after it
  const undoB = root.querySelector("[data-undo]"), redoB = root.querySelector("[data-redo]");
  const addB = root.querySelector("[data-add-state]"), settingsB = root.querySelector("[data-settings]");
  const done = el("div", { class: "ed-said" }), checked = el("div");  // what was just done; what the check found
  status.append(done, checked);
  const say = (words) => { done.textContent = words; };
  let past = [], at = 0, typing = null, shown = null;  // typing: the box whose typing is the newest step
  let held = null;  // while the popup is open: what was there as it opened
  const isTyping = (n) => !!n && n.matches("textarea, [contenteditable], input:not([type=checkbox]):not([type=radio])");
  const pathOf = (x) => !x ? null : x.type === "workflow" ? ["workflow"] : x.type === "start" ? ["start"] : x.type === "state" ? ["state", wf.state.indexOf(x.obj)]
    : x.type === "edge" ? ["edge", wf.edge.indexOf(x.obj)] : x.type === "work" ? ["work", wf.state.indexOf(x.owner), x.owner.work.indexOf(x.obj)]
    : ["do", x.owner === wf.start ? -1 : wf.edge.indexOf(x.owner), x.owner.do.indexOf(x.obj)];
  function selectionAt(path) {  // the same place in the model as it is now
    if (!path) return null;
    const [type, i, j] = path;
    if (type === "workflow") return { type };
    if (type === "start") return { type, obj: wf.start };
    const owner = type === "work" ? wf.state[i] : type === "do" ? (i < 0 ? wf.start : wf.edge[i]) : undefined;
    const obj = type === "state" ? wf.state[i] : type === "edge" ? wf.edge[i] : owner && (type === "work" ? owner.work : owner.do)[j];
    return obj ? { type, obj, owner } : null;
  }
  function tools() {
    const on = document.activeElement;
    undoB.disabled = at <= 0;
    redoB.disabled = at >= past.length - 1;
    if (on === undoB && undoB.disabled) redoB.focus(); else if (on === redoB && redoB.disabled) undoB.focus();
  }
  function restart() { past = wf ? [{ json: JSON.stringify(wf) }] : []; at = 0; typing = null; tools(); }
  function record() {
    const on = document.activeElement, json = JSON.stringify(wf);
    const field = isTyping(on) && !on.matches("[role=combobox]") ? on : null;  // each thing picked is a step of its own
    if (field) say("");
    if (!past.length || json === past[at].json) return;
    const entry = { json, sel: pathOf(sel), was: shown };
    shown = entry.sel;
    if (field && field === typing && at === past.length - 1) past[at] = Object.assign(entry, { was: past[at].was });
    else { past.length = at + 1; past.push(entry); at++; }
    typing = field;
    tools();
  }
  function step(by) {
    const to = at + by;
    if (!wf || to < 0 || to >= past.length) return;
    const path = by < 0 ? past[at].was : past[to].sel;
    at = to; typing = null; dirty = true;
    wf = norm(JSON.parse(past[at].json));
    sel = partAt(path);
    shown = pathOf(sel);
    toast.hide();
    showGraph(); tools(); schedule();
    say(by < 0 ? "Undone." : "Redone.");
    if (document.activeElement === document.body) focusPart();
  }
  const partAt = (path) => { const x = selectionAt(path); return x && x.type !== "workflow" ? x : null; };  // the workflow is no part of the drawing
  function focusPart(else_) { if (!(marked && graph && graph.focus(marked))) (else_ || addB).focus(); }
  // The id of a workflow not saved yet is made from its title, as a record type's is, and is never one another has (boot.taken).
  // One typed by hand is left as it is.
  const slug = (title) => String(title || "").normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "-")
    .replace(/^[^a-z]+|-+$/g, "") || "my-workflow";
  function idFrom(title) {
    const base = slug(title);
    let id = base;
    for (let n = 2; (boot.taken || []).includes(id); n++) id = base + "-" + n;
    return id;
  }
  const madeIds = new Map();  // each id made here -> what it was made from, before any number: the server is told which it is
  if (wf && (wf.id === "my-workflow" || wf.id === idFrom(wf.title))) madeIds.set(wf.id, wf.id === "my-workflow" ? wf.id : slug(wf.title));
  function nameId() { if (!boot.locked_id && wf && madeIds.has(wf.id)) { wf.id = idFrom(wf.title); madeIds.set(wf.id, slug(wf.title)); } }
  nameId();
  function changed(rebuild) {
    dirty = true;
    nameId();
    if (pop.isOpen()) {  // one step, and drawn, once Done is pressed
      held.touched = true;
      if (rebuild) pop.draw();
    } else {
      toast.hide(); record(); showGraph();
    }
    schedule();
  }
  function schedule() { clearTimeout(timer); timer = setTimeout(check, 500); }

  async function check(force) {
    clearTimeout(timer);  // it reads all there is now: one that waited would only check the same again
    if (!force && tab !== "toml" && wf && empty()) {  // it is not told that it has no states until something is there
      checking++; lastSent = null; lastRes = null; lastShown = null; bad = new Set(); checked.style.minHeight = ""; checked.textContent = "";
      return null;
    }
    const body = JSON.stringify(tab === "toml" || !wf ? { source: tomlBox.value } : { model: wf });
    if (body === lastSent && !force) return lastRes;
    lastSent = body;
    const mine = ++checking;
    // what was found stands several lines high at the foot of the page: its room is kept until the answer, or the page moves under the hand that
    // goes on working
    checked.style.minHeight = checked.getBoundingClientRect().height + "px";
    checked.textContent = "Checking…";
    try {
      const r = await fetch("/api/workflows/check", { method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json" }, body });
      const res = await r.json();
      if (mine !== checking) return res;
      lastRes = res;
      let fresh = Object.keys(res.words || {}).some((c) => words[c] !== res.words[c]);
      words = Object.assign({}, words, res.words || {});
      fresh = Object.keys(res.gate_words || {}).some((x) => gateWords[x] !== res.gate_words[x]) || fresh;
      gateWords = Object.assign({}, gateWords, res.gate_words || {});
      Object.assign(sourceWords, res.source_words || {});
      if (Array.isArray(res.agent_work) && (res.ok || res.agent_work.length)) {
        const now = new Set(res.agent_work);
        if (!agentWork || now.size !== agentWork.size || [...now].some((x) => !agentWork.has(x))) { agentWork = now; fresh = true; }
      }
      if (fresh) { showGraph(); for (const [n, get] of sayers) n.textContent = get(); }
      showProblems(res.problems || [res.error || "could not check"], res.ends, res.places, res.unnamed, res.warnings);
      return res;
    } catch (e) {
      checked.style.minHeight = "";
      checked.textContent = "Could not reach Nova to check the workflow.";
    }
  }
  // a problem that is about one part of the workflow is a button that leads to it, and the graph marks that part
  const about = (at) => (at.length ? selectionAt(at) : { obj: null });  // [] is the workflow's own settings
  function lead(where) {
    const now = about(where.at);
    if (!now) return;
    const first = { type: "start", obj: wf.start };
    const entries = !where.at.length ? [["event", "schedule", "input"].includes(where.field) ? first : { type: "workflow" }]
      : now.type === "work" ? [{ type: "state", obj: now.owner }, now]
        : now.type === "do" ? [now.owner === wf.start ? first : { type: "edge", obj: now.owner }, now] : [now];
    sel = partAt(pathOf(entries[entries.length - 1]));
    showGraph();
    const card = marked && graph && graph.focus(marked) ? canvas.querySelector(`[data-pick="${CSS.escape(marked)}"]`) : null;
    if (card) card.scrollIntoView({ block: "nearest" });
    openAt(entries);
    const spot = where.param ? `[data-param="${CSS.escape(where.param)}"]` : where.field ? `[data-k~="${CSS.escape(where.field)}"]` : null;
    const gate = where.gate && panel.querySelector(`[data-gate="${CSS.escape(where.gate)}"]`);  // the problem is a gate's: its settings are opened
    if (gate) gate.querySelector("details").open = true;
    const controls = ":is(input:not([disabled]), select, textarea)";
    const ctl = gate ? gate.querySelector(controls) || gate.querySelector("summary") : spot && panel.querySelector(`${spot} ${controls}`);
    if (!ctl) return;
    for (let box = ctl.closest("details"); box; box = box.parentElement.closest("details")) box.open = true;
    ctl.focus({ preventScroll: true });
    ctl.scrollIntoView({ block: "nearest" });
  }
  function problemItem(words, where) {
    if (where && "type" in where) return el("li", {}, "In the record type, not in this workflow: " + words + " ",
      where.href ? el("a", { href: where.href, target: "_blank" }, "Open the record type") : null);
    const there = where && tab === "visual" && wf && about(where.at);
    if (!there) return el("li", {}, words);
    return el("li", {}, el("button", { type: "button", class: "ed-go", onclick: () => {
      const now = about(where.at);  // the list may be a moment behind the model: never lead to another part
      if (now && now.obj === there.obj) lead(where); } }, words));
  }
  function showProblems(problems, ends, where, unnamed, warnings) {  // unnamed: where records follow this workflow, when there is something to say
    lastShown = [problems, ends, where, unnamed, warnings];
    where = where || [];
    const was = bad;
    bad = new Set(tab === "visual" && wf ? where.map((w) => w && w.at && (about(w.at) || {}).obj).filter(Boolean) : []);
    checked.style.minHeight = "";
    checked.textContent = "";
    if (problems.length && where.length === problems.length && where.every((w) => w && w.needs === "record")) {
      checked.append(el("span", { class: "loz" }, "one thing to choose"), " ",
        problemItem("Choose what this workflow is about.", where[0]).firstChild);
    } else if (!problems.length) {
      checked.append(el("span", { class: "loz success" }, "ready"), " Nova accepts this workflow. Say what changes and propose it.");
      if (ends && ends.length) checked.append(el("div", { class: "muted" }, "The work on a record is finished in: " + ends.join(", ") + "."));
    } else {
      checked.append(el("span", { class: "loz removed" }, problems.length + (problems.length === 1 ? " problem" : " problems")),
        el("ul", { class: "ed-problems" }, problems.map((p, i) => problemItem(p, where[i]))));
    }
    for (const w of warnings || []) checked.append(el("p", { class: "ed-type" }, el("span", { class: "loz moved" }, "warning"), " " + w + "."));
    if (unnamed) checked.append(el("p", { class: "ed-type" }, el("span", { class: "loz moved" }, "its records"), " " + unnamed.says + " ",
      unnamed.href ? el("a", { href: unnamed.href, target: "_blank" }, unnamed.link[0].toUpperCase() + unnamed.link.slice(1)) : null));
    const naming = form.querySelector(".wf-naming"), pick = naming.querySelector("select"), choices = (unnamed && unnamed.choices) || [];
    if (JSON.stringify([...pick.options].map((o) => o.value)) !== JSON.stringify(choices.map((c) => c.ref)))
      pick.replaceChildren(...choices.map((c) => el("option", { value: c.ref }, c.name)));
    naming.hidden = !choices.length;
    pick.parentElement.hidden = choices.length < 2;
    if (was.size !== bad.size || [...bad].some((o) => !was.has(o))) showGraph();
  }

  // ---- the fields (settingsFields), with a condition read back in words under the box it is typed in
  const F = settingsFields(changed);
  const text = (label, obj, k, o) => F.text(label, obj, k, o && o.says ? Object.assign({ under: () => saysLine(obj, k) }, o) : o);
  const { select, checks, csv, bool } = F;
  // The record's screen a way out or a piece of work asks, picked from the screens its type has. A name of one it has not, and a list
  // of which the first whose condition holds is asked, are set under More (``open``: the definition holds one of those).
  function screenAsked(o) {
    const c = o.screen, now = (v) => { o.screen = v; changed(true); }, many = Array.isArray(c);
    const may = !!screensAt().new, names = screenNames(), shown = names.map(screenChoice);
    const button = (words, f, more) => el("button", Object.assign({ type: "button", class: "secondary", onclick: f }, more || {}), words);
    const picked = (label, obj, opts) => {
      const box = select(label, obj, "screen", kept(shown, obj.screen), opts), pick = box.querySelector("select");
      if (pick) { pick.dataset.screens = "1"; pick.addEventListener("change", () => drawScreenActs()); }
      return box;
    };
    const main = !many ? (names.length || c || may ? el("div", {},
      picked("What they fill in", o, { blank: "nothing", rebuild: true }), screenActs(o, o)) : null)
      : hint("What they fill in depends on a condition, set under More.");
    if (!many) {
      const written = text("Screen, by name", o, "screen", { placeholder: "e.g. sign-off" });
      written.querySelector("input").addEventListener("change", () => changed(true));
      return { main, open: !!c && !names.includes(c), more: [written,
        el("p", {}, button("Choose it by a condition", () => now([{ when: "", screen: o.screen || "" }, { screen: o.screen || "" }])))] };
    }
    return { main, open: true, more: el("fieldset", { "data-k": "screen" }, el("legend", {}, "Screen of the record"),
      el("small", {}, "The first whose condition holds is asked; the last may go without one."),
      c.map((x, i) => el("div", {},
        text("When", x, "when", { placeholder: "e.g. record.amount > 10000", says: true }),
        picked("Screen", x, { blank: "choose a screen" }), screenActs(x, o),
        button("Remove", () => now(c.length > 2 ? c.filter((y) => y !== x) : (c[1 - i] || {}).screen || undefined), { "aria-label": "Remove choice " + (i + 1) }))),
      el("p", {}, button("+ Condition", () => { c.splice(Math.max(0, c.length - 1), 0, { when: "", screen: "" }); changed(true); }))) };
  }
  // The screens of the type the workflow is about, and beside a name, Edit and New screen (``screen_kind.workflow_screens``). Both
  // open in a new tab, so nothing unsaved here is lost; coming back, the names are asked again and put into the selects that are
  // there, which changes nothing of the workflow until one is chosen.
  function screensAt() { return (cat.screen_acts || {})[wf.record] || {}; }
  function screenNames() { return screensAt().names || (cat.screens || {})[wf.record] || []; }
  function screenChoice(n) { return [n, human(n), (screensAt().from || (cat.screen_from || {})[wf.record] || {})[n]]; }
  function screenNameFor(way) {  // a name for a new one, after the way or the work, that no screen has yet
    const taken = [...screenNames(), "create", "view", "edit"];
    const stem = String(way.label || way.title || way.id || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "screen";
    let name = stem;
    for (let i = 2; taken.includes(name); i++) name = stem + "-" + i;
    return name;
  }
  function screenActs(obj, way) {
    const box = el("p", { class: "wf-screen-acts small" });
    box.draw = () => {
      const at = screensAt(), name = typeof obj.screen === "string" ? obj.screen : "";
      box.textContent = "";
      box.hidden = !at.new;
      if (!at.new) return;
      const use = name || screenNameFor(way), own = (at.own || {})[use] || [];
      const edit = name && (at.edit || {})[name];
      if (edit) box.append(el("a", { href: edit, target: "_blank", "aria-label": "Edit the screen " + human(name) }, "Edit"), " ");
      box.append(el("a", { href: at.new + "&use=" + encodeURIComponent(use), target: "_blank" }, "New screen"),
        el("span", { class: "muted" }, ` opens in a new tab and, once approved, goes into Standard as \u201c${use}\u201d, where it waits for Standard's own approval.`
          + (at.hidden ? " Other spaces may show another." : own.length ? ` ${own.join(", ")} ${own.length === 1 ? "shows its" : "show their"} own there.` : "")));
    };
    box.draw();
    return box;
  }
  function drawScreenActs() { document.querySelectorAll(".wf-screen-acts").forEach((n) => n.draw()); }
  window.addEventListener("focus", () => {
    const rec = wf && wf.record;
    if (!rec || !screensAt().new) return;
    fetch("/api/define/workflow-screens?for=" + encodeURIComponent(rec), { headers: { Accept: "application/json" } })
      .then((r) => (r.ok ? r.json() : null)).then((got) => {
        if (!got || !got[rec]) return;
        cat.screen_acts[rec] = got[rec];
        if (!wf || wf.record !== rec) return;
        document.querySelectorAll("select[data-screens]").forEach((pick) => {
          const there = [...pick.options].map((o) => o.value);
          screenNames().filter((n) => !there.includes(n)).forEach((n) => pick.append(el("option", { value: n }, human(n))));
        });
        drawScreenActs();
      }).catch(() => {});
  });
  function saysLine(obj, k) {  // a condition, in words, under the box it is typed in
    const get = () => (obj[k] ? "Reads as: " + said(obj[k]) : "");
    const n = el("small", { class: "wf-says" }, get());
    sayers.push([n, get]);
    return n;
  }
  // What a piece of work reads: its ``context`` (given with it, whoever does it) and, for a task an agent may do, its ``sources`` (the
  // records, spaces and types its agent searches). One box finds both, and each choice goes in the list it belongs to.
  const sourceId = (x) => (typeof x === "string" ? x.trim() : `${x.kind}:${x.kind === "type" ? x.type : x.ref}${x.in_use ? "@in_use" : ""}`);
  // ``given``: what may be named here, each [value, words, group, what is said beside it]. An entry written that is none of them
  // stays, shown as it is written.
  function readsBox(s, given, searches) {
    const isGiven = new Map(given.map(([v, t]) => [v, t])), types = searches ? cat.sources || [] : [];
    const beside = new Map(given.map(([v, , , note]) => [v, note]));
    types.forEach((t) => t.reach.forEach((w) => { sourceWords[w.value] = w.words; }));
    const options = given.map(([v, t, group, note, from]) => ({ title: t, about: note || "", group, from, find: group, reach: [{ value: v, words: t }] }))
      .concat(types.map((t) => ({ title: t.title, about: "every one, searched by its agent", group: "Searched by its agent", from: t.from, reach: t.reach })));
    return pickBox({ label: "Context", k: "context sources", options: () => options, url: searches ? "/api/sources/suggest" : null,
      hint: () => (searches ? "Search, or find any record or space" : "Search what it may read"),
      help: "Whoever takes this work must be allowed to read all of it.",
      chosen: () => (s.context || []).map((c) => ({ value: c, words: isGiven.get(c) || c, note: beside.get(c) }))
        .concat((s.sources || []).map((x) => ({ value: sourceId(x), words: sourceWords[sourceId(x)] || sourceId(x), note: "searched" }))),
      add: (way) => {
        if (isGiven.has(way.value)) {
          const now = new Set(s.context || []).add(way.value);
          s.context = given.map(([v]) => v).filter((v) => now.has(v)).concat([...now].filter((v) => !isGiven.has(v)));
        } else {
          sourceWords[way.value] = way.words;
          s.sources = (s.sources || []).concat(way.value);
          if (s._sources_for) { s.sources_for = s._sources_for; delete s._sources_for; }
        }
        changed(false);
      },
      drop: (v) => {
        if ((s.context || []).includes(v)) s.context = s.context.filter((c) => c !== v);
        else {
          s.sources = (s.sources || []).filter((x) => sourceId(x) !== v);
          if (!s.sources.length) {  // whom they are searched for says nothing without one: kept aside for the next one chosen
            delete s.sources;
            if (s.sources_for) { s._sources_for = s.sources_for; delete s.sources_for; }
          }
        }
        changed(false);
      } });
  }
  // The work and the automations that may have run by the time the work ``s``, on a state, is open: the start's, those on the
  // ways that lead there, and the work of the states they leave.
  function earlierThan(s) {
    const at = wf.state.find((st) => (st.work || []).includes(s));
    if (!at) return { work: [], automations: wf.start.do };
    const arcs = wf.edge.flatMap((e) => [[e.from, e.to], ...e.do.flatMap((a) => [[e.from, a.to], [e.from, a.on_fail]])])
      .filter(([, to]) => to);
    const before = new Set(), look = [at.id];
    while (look.length) { const to = look.pop();
      for (const [from, t] of arcs) if (t === to && !before.has(from)) { before.add(from); look.push(from); } }
    const here = before.has(at.id) ? at.work : at.work.slice(0, at.work.indexOf(s));
    const states = wf.state.filter((st) => st !== at && before.has(st.id));
    const work = states.flatMap((st) => st.work || []).concat(here).filter((w) => w !== s && w.id);
    const led = wf.edge.filter((e) => before.has(e.from) && [e.to, ...e.do.flatMap((a) => [a.to, a.on_fail])]
      .some((to) => to === at.id || before.has(to)));
    return { work: work.filter((w) => w.kind !== "automation"),
      automations: [...wf.start.do, ...led.flatMap((e) => e.do), ...work.filter((w) => w.kind === "automation")] };
  }
  // What the work ``s`` may be shown, as the check takes it: [value, words, group, what is said beside it].
  function mayRead(s, kind) {
    const out = [], add = (value, words, group, note, from) => out.push([value, words, group, note, from]);
    const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);
    for (const d of cat.data_classes) add("record:" + d.id, /\brecords$/i.test(d.name) ? d.name : d.name + " records", "The record");
    if ((s.context || []).some((c) => c.startsWith("record:")))
      for (const f of (cat.record_fields || {})[wf.record] || []) if (f.type === "attachment")
        add("file:" + f.name, "The file in " + f.label, "The record");
    const inputs = (wf.input || []).filter((f) => f.name);
    add("input", "what the starter gave", "What the start gave");
    for (const f of inputs) add("input." + f.name, cap(f.label || f.name), "What the start gave");
    const earlier = earlierThan(s);
    for (const o of earlier.work) {
      add(o.id, "answers of " + stepTitle(o), "Answers of earlier steps");
      for (const f of o.fields || []) if (f.name) add(o.id + "." + f.name, `${f.label || f.name}, from ${stepTitle(o)}`, "Answers of earlier steps");
    }
    for (const a of earlier.automations) {
      const does = actionOf(a.action);
      if (!a.id || a.for_each || !does) continue;
      for (const o of does.output || []) add(a.id + "." + o.name, `${cap(o.label || o.name)}, from ${a.title || actionWords(does)}`, "From earlier automations", "", does.from);
    }
    // a decision an agent could take may not read words that strangers wrote
    const strangers = new Set(cat.outside_providers), closed = kind === "gate" && s.signer === "any";
    for (const p of cat.providers) if (!(closed && strangers.has(p)))
      add("provider:" + p, cap((cat.provider_words || {})[p] || human(p)), "Shown by Nova and its modules",
        strangers.has(p) ? "words written by strangers" : "", (cat.provider_from || {})[p]);
    // an action of the organization's own, worked out for whoever does the work
    for (const a of cat.context_actions || []) if ((!a.types || a.types.includes(wf.record)) && !(closed && a.outside))
      add(a.value, a.title, "Worked out by your actions", a.outside ? "words written by strangers" : "", a.from);
    return out;
  }
  const TYPES = ["string", "text", "number", "decimal", "boolean", "choice", "list", "date", "datetime", "member"];
  function fieldsEditor(obj, k, title, help, gone) {  // gone: told the name of a field that is removed
    const wrap = el("div");
    function draw() {
      wrap.textContent = "";
      const rows = (obj[k] || []).map((f, i) => el("tr", {},
        el("td", {}, el("input", { value: f.name || "", placeholder: "name", "aria-label": "field name",
          oninput: (ev) => { f.name = ev.target.value; changed(false); } })),
        el("td", {}, el("select", { "aria-label": "field type", onchange: (ev) => {
            f.type = ev.target.value;
            if (f.type === "decimal" && f.scale === undefined) f.scale = 2;  // an exact number keeps its places
            if (f.type !== "decimal") delete f.scale;
            changed(false); draw(); } },
          TYPES.map((t) => el("option", { value: t, selected: (f.type || "string") === t ? "selected" : null }, t)))),
        el("td", { title: "required" }, el("input", { type: "checkbox", "aria-label": "required", checked: !!f.required,
          onchange: (ev) => { f.required = ev.target.checked; changed(false); } })),
        el("td", {}, f.type === "choice" && !f.choices_from
          ? el("input", { value: (f.choices || []).join(", "), placeholder: "a, b, c", "aria-label": "choices",
              oninput: (ev) => { f.choices = ev.target.value.split(",").map((x) => x.trim()).filter(Boolean); changed(false); } })
          : el("span", {}, el("input", { value: f.label || "", placeholder: "label", "aria-label": "field label",
              oninput: (ev) => { f.label = ev.target.value; changed(false); } }),
            f.type === "decimal" ? el("input", { type: "number", min: "0", max: "10", value: String(f.scale ?? 2),
              class: "dz-n", title: "places kept", "aria-label": "places kept",
              oninput: (ev) => { const n = parseInt(ev.target.value, 10); if (n >= 0 && n <= 10) { f.scale = n; changed(false); } } })
              : null)),
        el("td", {}, el("button", { type: "button", class: "subtle", title: "remove", "aria-label": "remove field",
          onclick: () => { obj[k].splice(i, 1); if (gone) gone(f.name); changed(false); draw(); } }, "×"))));
      wrap.append(el("table", { class: "ed-fields" },
        rows.length ? el("tr", {}, el("th", {}, "Name"), el("th", {}, "Type"), el("th", {}, "Req."), el("th", {}, "Label / choices"), el("th")) : null,
        rows),
        el("button", { type: "button", class: "secondary", onclick: () => {
          obj[k] = obj[k] || []; obj[k].push({ name: "", type: "string" }); changed(false); draw(); } }, "+ Add field"));
    }
    draw();
    return el("fieldset", {}, el("legend", {}, title), help ? el("small", { class: "muted" }, help) : null, wrap);
  }

  // ---- blocks
  const blocksFor = (kind) => Object.values(cat.blocks || {}).filter((b) => b.kind === kind);
  function chooseBlock(s, kind, bid) {
    if (bid) {
      const b = cat.blocks[bid];
      s.block = bid;
      delete s.action; delete s.skill; delete s.fields;
      const params = {};
      for (const f of b.inputs) if (s.params && s.params[f.name] !== undefined) params[f.name] = s.params[f.name];
        else if (f.required && (f.default === undefined || f.default === null)) params[f.name] = "";  // the catalog sends null
      s.params = params;
    } else {
      delete s.block;
      if (kind === "automation") { s.action = "message.send"; s.params = {}; }
      else { delete s.params; s.fields = [{ name: "done", type: "boolean", label: "Done" }]; }
    }
    changed(true);
  }
  function paramValue(f, raw) {
    if (raw === "") return undefined;
    if (raw.includes("{{")) return raw;  // read from the run
    if (f.type === "number" && raw.trim() !== "" && !isNaN(Number(raw))) return Number(raw);
    if (f.type === "decimal" && /^-?\d+(\.\d+)?$/.test(raw.trim())) return raw.trim();  // as text: exact
    if (f.type === "boolean" && (raw === "true" || raw === "false")) return raw === "true";
    return raw;
  }
  // ---- an action's typed form: its declared parameters as controls, "Insert from the run", and the JSON as it is
  const unset = new Set();  // the steps given an empty ``params`` only to draw their form
  const jsonMode = new Set();  // the steps whose parameters are shown as JSON (the form's own state: never saved)
  // an action by its title (a module's that has none: its name in words)
  const actionWords = (a) => (a.title === a.id ? human(a.id.slice(a.id.indexOf(".") + 1)) : a.title);
  function actionOf(id) { return (cat.actions || []).find((a) => a.id === id) || null; }
  // whom every record names, and their managers (reporter.manager), but not where the type has a field of that name
  const namedPeople = (had) => wf.record ? (cat.people || []).filter(([p]) => !had.some(([x]) => x === p)) : [];
  // Each is [path, words, kind of value when it is declared]; what an earlier automation gives also has its name and the value's.
  function runRefs(s) {  // what a parameter may read from the run: {{...}} placeholders
    const kindOf = (f) => (f.list ? "list" : f.type);
    const refs = [["run.record", "the run's record", "reference"], ["run.today", "today's date", "date"]];
    for (const f of wf.input || []) if (f.name) refs.push(["input." + f.name, "what the starter gave: " + (f.label || f.name), kindOf(f)]);
    for (const f of (cat.record_fields || {})[wf.record] || []) refs.push(["record." + f.name, "the record: " + f.label, kindOf(f)]);
    refs.push(...namedPeople(refs).map(([v, t]) => [v, t, "member"]));
    for (const o of allSteps()) {
      if (o === s || !o.id || [wf.start, ...wf.edge].some((e) => e.do.includes(o))) continue;
      refs.push([o.id + ".by", `${o.title || o.id}: who did it`, "member"], [o.id + ".outcome", `${o.title || o.id}: how it ended`, "choice"]);
      for (const f of o.fields || []) if (f.name) refs.push([o.id + "." + f.name, `${o.title || o.id}: ${f.label || f.name}`, kindOf(f)]);
    }
    for (const a of ranBefore(s)) {  // what each gives back, under its name
      const from = a.title || actionWords(actionOf(a.action));
      for (const o of actionOf(a.action).output)
        refs.push([a.id + "." + o.name, `${from}: ${o.label}`, kindOf(o), from, o.label]);
    }
    return refs;
  }
  // The automations certainly run by the time ``s``, an automation, is, whose action says what it gives back: those before it on
  // its own way out or start, those of the start, and those of a way out every way to here takes. One with a condition is not
  // certain. None for an organization's action where the workflow reads a scheme besides its record's: the server would refuse.
  function ranBefore(s) {
    const own = wf.start.do.includes(s) ? wf.start : wf.edge.find((e) => e.do.includes(s));
    if (!own) return [];
    const taker = actionOf(s.action), scheme = (cat.record_schemes || {})[wf.record];
    if (taker && taker.output && allSteps().some((o) => list(o.context).some((c) => c.startsWith("record:") && c.slice(7) !== scheme))) return [];
    const until = (L) => { const i = L.findIndex((a) => a.on_fail); return i < 0 ? L : L.slice(0, i + 1); };
    const before = own.do.slice(0, own.do.indexOf(s));
    let ran = before;
    if (own !== wf.start) {
      // a diversion (``to``) has run every automation of its way out; a failure (``on_fail``) may have run none after it
      const arcs = wf.edge.flatMap((e) => [[e, e.from, e.to], ...e.do.flatMap((a) => [[e, e.from, a.to], [null, e.from, a.on_fail]])]);
      const reached = (without) => {
        const seen = new Set([wf.start.to, ...wf.start.do.flatMap((a) => [a.to, a.on_fail])]);
        for (const at of seen) for (const [e, from, to] of arcs) if (from === at && to && e !== without) seen.add(to);
        return seen.has(own.from);
      };
      const every = wf.edge.filter((e) => e !== own && e.do.length && !pullsBack(e) && !reached(e));
      ran = [...until(wf.start.do), ...every.flatMap((e) => e.do), ...before];
    }
    return ran.filter((a) => a.id && !a.when && !a.for_each && ((actionOf(a.action) || {}).output || []).length);
  }
  // A box for a number, a date, a choice or yes/no takes a value of the run in place of its own: chosen from the list beside
  // it, it is shown as a chip with its words, and taking the chip off brings the plain box back.
  const RUN_KINDS = { number: ["number", "decimal"], date: ["date", "datetime"], choice: ["choice", "string", "text"], boolean: ["boolean"] };
  const wantedKind = (t) => (t === "decimal" ? "number" : t === "datetime" ? "date" : t in RUN_KINDS ? t : "");
  function fromTheRun(s, held, want, box, put) {
    const refs = runRefs(s).filter(([, , kind]) => !kind || RUN_KINDS[want].includes(kind));
    const path = typeof held === "string" && /^\{\{\s*([A-Za-z0-9_.\-]+)\s*\}\}$/.exec(held);
    const ref = path && refs.find(([v]) => v === path[1]);
    if (!ref) return el("div", { class: "with-ref" }, box, fromRun(s, put, refs));
    const words = ref[3] ? `${ref[4]}, from ${ref[3]}` : ref[1];
    return el("div", { class: "with-ref" }, el("span", { class: "run-chip" }, el("span", {}, words),
      el("button", { type: "button", class: "subtle", "aria-label": "Remove " + words, title: "Remove", onclick: () => put(undefined) }, "×")));
  }
  function fromRun(s, put, refs, name) {  // "Insert from the run": adds a placeholder to what a control holds
    name = name || "Insert from the run";
    const all = refs || runRefs(s), groups = [...new Set(all.map((r) => r[3]).filter(Boolean))];
    return el("select", { class: "run-ref", "aria-label": name, onchange: (ev) => {
        const v = ev.target.value; ev.target.value = ""; if (v) put(v === "mover" ? v : "{{" + v + "}}"); } },
      el("option", { value: "" }, name.startsWith("Insert from the run") ? "Insert" : name),
      all.filter((r) => !r[3]).map(([v, t]) => el("option", { value: v }, t)),
      groups.map((g) => el("optgroup", { label: g }, all.filter((r) => r[3] === g).map((r) => el("option", { value: r[0] }, r[4])))));
  }
  function setParam(s, name, v) { if (v === undefined) delete s.params[name]; else s.params[name] = v; changed(false); }
  const placeholder = (t) => /^\{\{[^{}]*\}\}$/.test(t.trim());
  function jsonBox(label, value, apply, rows) {  // a JSON textarea: a bad one is marked and not applied; a bare {{x}} is text
    const box = el("textarea", { rows: rows || 6, class: "code", spellcheck: "false", "aria-label": label,
      oninput: (ev) => { const t = ev.target.value; try { apply(placeholder(t) ? t.trim() : JSON.parse(t || "null")); ev.target.classList.remove("bad-json"); }
        catch (e) { ev.target.classList.add("bad-json"); } } });
    box.value = value === undefined ? "" : JSON.stringify(value, null, 2);
    return box;
  }
  function withRun(s, box) {  // a JSON box with "Insert from the run": a placeholder alone, or added to what is typed
    return el("div", { class: "with-ref" }, box, fromRun(s, (v) => { box.value = box.value.trim() ? box.value + v : v;
      box.dispatchEvent(new Event("input", { bubbles: true })); }));
  }
  function objectControl(s, f) {  // a table of name = value; ``set`` and ``data`` pick the names from the record's fields
    const cur = s.params[f.name];
    if (cur !== undefined && (typeof cur !== "object" || cur === null || Array.isArray(cur)))  // not a table: shown as it is
      return withRun(s, jsonBox(f.label || f.name, cur, (v) => setParam(s, f.name, v === null ? undefined : v)));
    const wrap = el("div", { class: "obj-rows" });
    // ``data`` is for the type the step names (nothing when it is read from the run); the other tables are the run's record's
    const of = f.name === "data" ? s.params.type : s.params.ref !== undefined ? typeNamed(s.params.ref) : wf.record;
    const theirs = ["set", "data", "decrement", "append"].includes(f.name);   // its names are a record's fields
    const known = theirs ? (cat.record_fields || {})[of] || [] : [];
    const kinds = Object.fromEntries(known.map((k) => [k.name, k.type]));
    // the fields it can be about: an amount comes off a number, an entry is added to a list
    const fits = known.filter((k) => (f.name === "decrement" ? !k.list && /^(number|integer|decimal|money)$/.test(k.type)
      : f.name === "append" ? k.list || k.type === "list" || k.type === "table" : true));
    const shown = (v) => v === null || typeof v === "object" ? JSON.stringify(v) : String(v);
    const value = (key, raw, was) => {  // what was there when the text is as it was; else typed as it was, or as the field is
      if (raw === shown(was)) return was;
      if (raw.includes("{{")) return raw;
      if (typeof was !== "string") { try { return JSON.parse(raw); } catch (e) { return raw; } }
      if (["number", "decimal"].includes(kinds[key]) && raw.trim() !== "" && !isNaN(Number(raw)))   // (an amount to take off is a number)
        return kinds[key] === "decimal" && f.name !== "decrement" ? raw.trim() : Number(raw);
      if (kinds[key] === "boolean" && (raw === "true" || raw === "false")) return raw === "true";
      return raw;
    };
    const picked = theirs && fits.length > 0;  // a name is then picked from the type's fields, by label
    // the control of a value: the field's own kind where it can hold what is there, else a text box
    function control(key, was) {
      const field = known.find((k) => k.name === key), kind = field && field.type, now = shown(was);
      const write = (ev) => { s.params[f.name][key] = value(key, ev.target.value, was); changed(false); };
      const attrs = { "aria-label": "value of " + key };
      // one person or one record is picked (an entry added to a list of them is one too)
      if (field && (f.name === "append" || !field.list) && (was === "" || typeof asReference(was) === "string")) {
        if (field.type === "member" && (typeof was === "string")) return personValue(field, was, write, attrs);
        if (field.type === "reference" && field.target) return recordValue(field, key, was);
      }
      const choices = kind === "boolean" ? [["true", "yes"], ["false", "no"]]
        : field && field.choices && !field.list ? field.choices.map((c) => [String(c), (field.labels || {})[c] || human(String(c))]) : null;
      if (choices && (now === "" || choices.some(([v]) => v === now))) return el("select", Object.assign({ onchange: write }, attrs),
        el("option", { value: "" }, "not set"), choices.map(([v, t]) => el("option", { value: v, selected: v === now ? "selected" : null }, t)));
      const type = kind === "date" && /^(\d{4}-\d{2}-\d{2})?$/.test(now) ? "date"
        : /^(number|integer|decimal|money)$/.test(kind || "") && /^(-?\d+(\.\d+)?)?$/.test(now) ? "number" : "text";
      return el("input", Object.assign({ type, value: now, step: type === "number" ? "any" : null, oninput: write }, attrs));
    }
    function personValue(field, was, write, attrs) {
      const people = new Set(cat.persons || []);
      const options = (cat.members || []).filter(([id]) => field.agents || people.has(id))
        .map(([id, name, what]) => [id, what ? `${name} (${what})` : name]);
      if (was && !options.some(([v]) => v === was)) {  // written some other way, or from the run: kept, and said as it is
        const path = /^\{\{\s*([A-Za-z0-9_.\-]+)\s*\}\}$/.exec(was), ref = path && runRefs(s).find(([v]) => v === path[1]);
        const who = (cat.members || []).find(([id]) => "member:" + id === was);
        options.push([was, ref ? refWords(ref) : who ? who[1] : was]);
      }
      return el("select", Object.assign({ onchange: write }, attrs), el("option", { value: "" }, "not set"),
        options.map(([v, t]) => el("option", { value: v, selected: v === was ? "selected" : null }, t)));
    }
    function recordValue(field, key, was) {  // found by key or title, as a form's own record field finds one
      const held = asReference(was);
      const put = (v) => { s.params[f.name][key] = v; changed(false); };
      const address = /^[A-Za-z][A-Za-z0-9_]*\/[A-Za-z0-9_.\-]+$/.test(held);
      if (held && !address) {  // from the run, or words written by hand: kept as it is
        const path = /^\{\{\s*([A-Za-z0-9_.\-]+)\s*\}\}$/.exec(held), ref = path && runRefs(s).find(([v]) => v === path[1]);
        return el("div", { class: "with-ref" }, runChip(ref ? refWords(ref) : path ? held : "Written by hand: " + held,
          () => { put(""); draw(); }));
      }
      const id = "set-record-" + (++pickedN);
      const types = field.target.includes("*") ? "" : "of=" + encodeURIComponent(field.target.join(","));
      const input = el("input", { type: "text", "data-picker": true, "data-find": "/api/choices" + (types ? "?" + types : ""), "data-only": true,
        list: id, "aria-label": "value of " + key, placeholder: "Search by key or title", autocomplete: "off" });
      const options = el("datalist", { id }), box = el("span", { class: "rec-box" }, input, options);
      if (held) {  // its name, where the reader may open it
        input.value = held;
        fetch("/api/choices?held=" + encodeURIComponent(held), { credentials: "same-origin" })
          .then((r) => (r.ok ? r.json() : Promise.reject()))
          .then((got) => { const h = got.held; if (!h) return;
            options.append(el("option", { value: held }, h.state ? RECORD_STATES[h.state] : h.words)); input.value = held; })
          .catch(() => {});
      }
      pickerFor(input);
      input.addEventListener("change", () => { if (input.value !== held) put(input.value); });
      return box;
    }
    function draw() {
      wrap.textContent = "";
      const obj = s.params[f.name] || {};
      for (let key of Object.keys(obj).filter((k) => !(f.skip || []).includes(k))) {
        const row = el("div", { class: "obj-row" });
        const was = obj[key];
        const rename = (ev) => {
          const to = ev.target.value.trim(); if (!to || to === key || to in s.params[f.name]) { ev.target.value = key; return; }
          s.params[f.name] = Object.fromEntries(Object.entries(s.params[f.name]).map(([k, v]) => [k === key ? to : k, v]));
          key = to;  // the row's other controls, pressed before it is drawn again, are about the new name
          changed(false); whenLetGo(draw); };
        const name = picked ? el("select", { "aria-label": "name", onchange: rename },
          kept(fits.map((k) => [k.name, k.label]), key).map(([v, t]) => el("option",
            { value: v, selected: v === key ? "selected" : null, disabled: v !== key && v in obj }, t)))
          : el("input", { type: "text", "aria-label": "name", value: key, onchange: rename });
        const val = control(key, was);
        const field = known.find((k) => k.name === key);
        const want = field && !field.list ? wantedKind(field.choices ? "choice" : field.type) : "";
        const put = (t) => { s.params[f.name][key] = t === undefined ? "" : t; changed(false); draw();
          const at = wrap.querySelectorAll(".obj-row")[Object.keys(s.params[f.name]).filter((k) => !(f.skip || []).includes(k)).indexOf(key)];
          const to = at && (at.querySelector(".run-chip button") || at.querySelector("[aria-label^='value of']"));
          if (to) to.focus(); };
        const taken = want ? fromTheRun(s, s.params[f.name][key], want, val, put) : null;
        row.append(name, ...(taken ? [taken] : [val, fromRun(s, (t) => {  // written into a text box; another control takes it in its place
          if (val.tagName === "INPUT" && val.type === "text") { val.value += t; val.dispatchEvent(new Event("input", { bubbles: true })); }
          else put(t); })]),
          el("button", { type: "button", class: "subtle", "aria-label": "Remove " + key, title: "Remove", onclick: () => {
            delete s.params[f.name][key]; if (!Object.keys(s.params[f.name]).length) delete s.params[f.name]; changed(false); draw(); } }, "×"));
        wrap.append(row);
      }
      wrap.append(el("button", { type: "button", class: "secondary", onclick: () => {
        const o = s.params[f.name] = s.params[f.name] || {};
        const free = picked && fits.find((k) => !(k.name in o) && !(f.skip || []).includes(k.name));
        let n = free ? free.name : "", i = 1; while (n === "" || n in o) n = "name" + (i++);
        o[n] = ""; changed(false); draw(); } }, "+ Add"));
    }
    draw();
    return el("div", {}, wrap);
  }
  // record.update's ``increment``: fields each up by one (a list, as it is written), or by an amount (a table of field = amount)
  const amountsFit = (v) => v === undefined || (Array.isArray(v) ? v.every((x) => typeof x === "string") && new Set(v).size === v.length
    : isTable(v) && Object.values(v).every((x) => typeof x === "string" || typeof x === "number"));
  function increaseControl(s, f) {
    const of = s.params.ref !== undefined ? typeNamed(s.params.ref) : wf.record;
    const numbers = ((cat.record_fields || {})[of] || []).filter((k) => !k.list && /^(number|integer|decimal|money)$/.test(k.type))
      .map((k) => [k.name, k.label]);
    const box = el("div", { class: "obj-rows pick-param", role: "group", "aria-label": f.label || f.name });
    const names = () => { const v = s.params[f.name]; return v === undefined ? [] : Array.isArray(v) ? v : Object.keys(v); };
    const write = (v) => {
      if (Array.isArray(v) ? v.length : Object.keys(v).length) s.params[f.name] = v; else delete s.params[f.name];
      changed(false);
    };
    const amount = (raw) => (raw === "" ? 1 : /^-?\d+(\.\d+)?$/.test(raw) ? Number(raw) : raw);
    function rename(from, to) {
      const v = s.params[f.name];
      if (!to || to === from || names().includes(to)) return draw();
      write(Array.isArray(v) ? v.map((x) => (x === from ? to : x)) : Object.fromEntries(Object.entries(v).map(([k, x]) => [k === from ? to : k, x])));
      draw();
    }
    function draw() {
      const now = names(), table = !Array.isArray(s.params[f.name]);
      box.replaceChildren(el("span", {}, f.label || f.name), ...now.map((key) => {
        const held = table ? s.params[f.name][key] : undefined, text = held === undefined ? "" : String(held);
        const name = numbers.length ? el("select", { "aria-label": "field to increase", onchange: (ev) => rename(key, ev.target.value) },
          kept(numbers, key).map(([v, t]) => el("option", { value: v, selected: v === key ? "selected" : null, disabled: v !== key && now.includes(v) }, t)))
          : el("input", { type: "text", "aria-label": "field to increase", value: key, onchange: (ev) => rename(key, ev.target.value.trim()) });
        const by = el("input", { type: "text", value: text, placeholder: "by 1", "aria-label": "amount for " + key, oninput: (ev) => {
          const raw = ev.target.value.trim(), v = s.params[f.name];
          if (Array.isArray(v) && raw === "") return;
          const to = Array.isArray(v) ? Object.fromEntries(v.map((k) => [k, 1])) : v;
          to[key] = held !== undefined && raw === text ? held : amount(raw);
          write(to);
        } });
        return el("div", { class: "obj-row" }, name, by,
          fromRun(s, (t) => { by.value = t; by.dispatchEvent(new Event("input", { bubbles: true })); }),
          el("button", { type: "button", class: "subtle", "aria-label": "Remove " + key, title: "Remove", onclick: () => {
            const v = s.params[f.name];
            write(Array.isArray(v) ? v.filter((x) => x !== key) : Object.fromEntries(Object.entries(v).filter(([k]) => k !== key)));
            draw(); } }, "×"));
      }), el("button", { type: "button", class: "secondary", disabled: numbers.length && numbers.every(([v]) => now.includes(v)) ? true : null,
        onclick: () => {
          const v = s.params[f.name], free = numbers.find(([n]) => !now.includes(n));
          let name = free ? free[0] : "field", i = 1; while (now.includes(name)) name = "field" + (i++);
          write(v === undefined ? [name] : Array.isArray(v) ? v.concat(name) : Object.assign({}, v, { [name]: 1 }));
          draw();
        } }, "Add a field"));
    }
    draw();
    return box;
  }
  // ---- a parameter that is one record: found by its key or title (api_choices), and only what the person may open is named
  const recordsSeen = new Map();  // what the server answered, by parameter and the address written
  let pickedN = 0;
  const RECORD_STATES = { closed: "A record you may not open", gone: "A record that is gone" };
  const asReference = (v) => v && typeof v === "object" && typeof v.reference === "string" ? v.reference : v;
  const refWords = (ref) => (ref[3] ? `${ref[4]}, from ${ref[3]}` : ref[1]);
  function runChip(words, drop) {
    return el("span", { class: "run-chip" }, el("span", {}, words),
      el("button", { type: "button", class: "subtle", "aria-label": "Remove " + words, title: "Remove", onclick: drop }, "×"));
  }
  function recordControl(s, f) {
    const key = s.action + "." + f.name, label = f.label || f.name, held = asReference(s.params[f.name]);
    const focused = () => panel.querySelector(`[data-param="${CSS.escape(f.name)}"] .run-chip button, [data-param="${CSS.escape(f.name)}"] input`);
    const put = (v) => { if (v !== held) setParam(s, f.name, v); renderPanel(); const to = focused(); if (to) to.focus(); };
    const thisOne = !!wf.record && (f.of || []).some((t) => t === "*" || t === wf.record);
    const refs = runRefs(s).filter(([v, , kind]) => (!kind || ["reference", "string", "text"].includes(kind)) && !(thisOne && v === "run.record"));
    const run = typeof held === "string" && held.includes("{{") && !(thisOne && /^\{\{\s*run\.record\s*\}\}$/.test(held));
    const address = typeof held === "string" && /^[A-Za-z][A-Za-z0-9_]*\/[A-Za-z0-9_.\-]+$/.test(held);
    if (held !== undefined && held !== "" && (run || !address && !held.includes("{{"))) {  // from the run, or words written by hand
      const path = /^\{\{\s*([A-Za-z0-9_.\-]+)\s*\}\}$/.exec(held), ref = path && refs.concat(runRefs(s)).find(([v]) => v === path[1]);
      return el("div", { class: "with-ref" }, runChip(ref ? refWords(ref) : path ? held : "Written by hand: " + held, () => put(undefined)));
    }
    const id = "param-record-" + (++pickedN), asked = `/api/choices?for=${encodeURIComponent(key)}`;
    const input = el("input", { type: "text", "data-picker": true, "data-find": asked, "data-only": f.by_name ? null : true, list: id,
      "aria-label": label, placeholder: "Search by key or title", autocomplete: "off" });
    const options = el("datalist", { id }), box = el("span", { class: "rec-box" }, input, options);
    const option = (value, words, about) => { if (![...options.options].some((o) => o.value === value))
      options.append(el("option", { value, "data-line": about || null }, words)); };
    if (thisOne) option("{{run.record}}", "This record", "the one the run is about");
    const fill = (got) => {
      for (const r of got.records || []) option(r.target, r.words, r.about);
      const h = got.held;
      if (h) option(held, h.state ? RECORD_STATES[h.state] : h.words, h.about);  // (an answer drops an address its reader may not open)
      if (held) input.value = held;  // (the picker shows its name)
    };
    const cached = recordsSeen.get(key + " " + (address ? held : ""));
    if (cached) fill(cached);
    else {
      if (held && !address) input.value = held;
      fetch(asked + (address ? "&held=" + encodeURIComponent(held) : ""), { credentials: "same-origin" })
        .then((r) => (r.ok ? r.json() : Promise.reject()))
        .then((got) => { recordsSeen.set(key + " " + (address ? held : ""), got); fill(got); })
        .catch(() => fill(address ? { held: { target: held, words: "A record that could not be looked up" } } : {}));
    }
    pickerFor(input);
    // What is chosen or typed in the box is kept without the popup being drawn again, so the focus stays where it went; drawn
    // again only for a parameter whose rows follow this one, and the focus is then put back where it was.
    const followed = ((actionOf(s.action) || {}).params || []).some((x) => x.fields_of === f.name);
    input.addEventListener("change", () => {
      if (input.value === (asReference(s.params[f.name]) || "")) return;
      setParam(s, f.name, input.value || undefined);
      if (followed) redrawKeeping();
    });
    return el("div", { class: "with-ref" }, box, refs.length ? fromRun(s, put, refs) : null);
  }
  function redrawKeeping() {  // the panel drawn again, the focus put back on the control it went to
    setTimeout(() => whenLetGo(() => {
      const on = document.activeElement, at = on && panel.contains(on) && on.closest("[data-param]"), named = at && on.getAttribute("aria-label");
      const back = at && `[data-param="${CSS.escape(at.dataset.param)}"] ` + (named ? `[aria-label="${CSS.escape(named)}"]` : on.tagName.toLowerCase());
      renderPanel();
      const to = back && panel.querySelector(back); if (to) to.focus();
    }));
  }
  // ---- a parameter that is rows: a table whose entries the columns say, a row for each
  const fieldsSeen = new Map();  // the fields of a fixed record, by parameter and address
  const isTable = (v) => !!v && typeof v === "object" && !Array.isArray(v);
  // what a definition says of a setting, as the popup says things: a sentence (its first word stays as written when it is code)
  const sentence = (t) => (/^[a-z][a-z'’-]*[\s,]/.test(t) ? t[0].toUpperCase() + t.slice(1) : t) + (/[.!?)}]$/.test(t) ? "" : ".");
  function rowsControl(s, f) {
    const label = f.label || f.name, keyed = f.columns.find((c) => c.name === f.key), rest = f.columns.filter((c) => c !== keyed);
    const oneOf = (f.one || label).replace(/^an? /, ""), rowName = (row) => `${oneOf[0].toUpperCase()}${oneOf.slice(1)} ${row + 1}`;
    const cur = s.params[f.name], flat = f.value;
    const shows = cur === undefined || (isTable(cur) && Object.values(cur).every((v) => (flat ? typeof v === "string"
      : isTable(v) && Object.entries(v).every(([k, x]) => typeof x === "string" && rest.some((c) => c.name === k)))));
    const whole = typeof cur === "string" && placeholder(cur);
    const refs = () => runRefs(s);
    const wordsOf = (held) => { const path = /^\{\{\s*([A-Za-z0-9_.\-]+)\s*\}\}$/.exec(held), ref = path && refs().find(([v]) => v === path[1]);
      return ref ? refWords(ref) : held; };
    const box = el("div", { class: "rows-box", role: "group", "aria-label": label });
    if (whole) {
      box.append(el("div", { class: "with-ref" }, runChip(wordsOf(cur), () => { delete s.params[f.name]; changed(false); renderPanel(); })));
      return box;
    }
    if (!shows) {
      box.append(el("p", { class: "muted" }, "This is written in a way rows can't show. It is kept as it is: use Edit as JSON to change it."));
      return box;
    }
    // the fields of the record a sibling parameter names, where it is a fixed one: their labels, for the key column
    // (where that is the run's own record, the template it was made from says what fields it has)
    let held = f.fields_of ? asReference(s.params[f.fields_of]) : null, from = s.action + "." + f.fields_of;
    const own = f.made_from && (!held || /^\{\{\s*(run\.record|record\.id)\s*\}\}$/.test(held)) && madeFrom(s, f.made_from);
    if (own) [from, held] = own;
    const address = typeof held === "string" && /^[A-Za-z][A-Za-z0-9_]*\/[A-Za-z0-9_.\-]+$/.test(held);
    // or that record is named in words by another parameter (``named_by``): the server finds it for this workflow
    const sibling = ((actionOf(s.action) || {}).params || []).find((x) => x.name === f.fields_of);
    const words = !held && sibling && sibling.named_by ? s.params[sibling.named_by] : null;
    const named = typeof words === "string" && words && !words.includes("{{") ? words : null;
    const asked = address ? from + " " + held : named ? from + " named " + named : null;
    let fields = asked ? fieldsSeen.get(asked) || [] : [];
    const entries = () => Object.entries(s.params[f.name] || {});
    function write(list) {
      if (list.length) s.params[f.name] = Object.fromEntries(list); else delete s.params[f.name];
      changed(false);
    }
    function cell(row, key, was, col) {   // one cell of the row ``row``: the key's, or a column's
      const name = `${col.label}, ${rowName(row)}`, isKey = col === keyed;
      const known = fields.find((x) => x.name === key);
      const holds = isKey ? key : flat ? was : was[col.name] || "";
      const set = (v) => {
        const list = entries();
        if (isKey) {
          if (v !== key && list.some(([k]) => k === v)) { note.textContent = `There is already a row for ${v ? "that field" : "a field not chosen yet"}.`; return false; }
          list[row][0] = v;
        } else if (flat) list[row][1] = v;
        else { const o = Object.assign({}, list[row][1]); if (v === "") delete o[col.name]; else o[col.name] = v; list[row][1] = o; }
        write(list);
        return true;
      };
      const put = (v) => { if (set(v)) draw(`[aria-label="${CSS.escape(name)}"], [data-cell="${CSS.escape(name)}"] button`); };
      const typed = !isKey && flat && known && known.type;   // the fixed template says the field takes a date or one of a list
      const choices = isKey ? (fields.length ? fields.filter((x) => col.takes !== "figure" || x.figure).map((x) => [x.name, x.label]) : null)
        : typed === "choice" ? known.choices.map((c) => [c, c]) : col.type === "choice" ? (col.choices || []).map((c) => [c, (col.labels || {})[c] || c]) : null;
      let control;
      if (!isKey && holds.includes("{{") && placeholder(holds)) control = runChip(wordsOf(holds), () => put(""));
      else if (choices && !(typed && holds.includes("{{"))) {
        control = el("select", { "aria-label": name, onchange: (ev) => put(ev.target.value) },
          el("option", { value: "" }, isKey ? "Choose a field" : "not set"),
          kept(choices, holds).map(([v, t]) => el("option", { value: v, selected: v === holds ? "selected" : null }, t)));
      } else {
        const type = typed === "date" && /^(\d{4}-\d{2}-\d{2})?$/.test(holds) ? "date" : "text";
        control = col.type === "text" && type !== "date" ? el("textarea", { rows: col.name === "source" ? 4 : 2, "aria-label": name })
          : el("input", { type, "aria-label": name, placeholder: isKey ? "the field's tag" : null });
        control.value = holds;
        control.addEventListener(isKey ? "change" : "input", () => { if (!set(control.value) && isKey) control.value = key; });
      }
      const insert = !isKey && control.tagName !== "SPAN" && (col.type !== "choice" || typed) ? fromRun(s, (v) => {
        if ((control.tagName === "TEXTAREA" || control.type === "text") && control.value) {
          control.value += v; control.dispatchEvent(new Event("input", { bubbles: true })); control.focus();
        } else put(v);
      }, refs(), "Insert from the run into " + name) : null;
      const none = isKey && choices && !choices.length;
      return el("div", { class: "rows-cell", "data-cell": name, "data-col": col.name },
        el("span", { class: "rows-label", "aria-hidden": "true" }, col.label, col.required ? [" ", el("span", { class: "muted" }, "required")] : null),
        el("div", { class: "with-ref" }, control, insert),
        none ? el("small", { class: "muted" }, "No field of the one chosen can take a figure.") : null);
    }
    const note = el("p", { class: "muted", role: "status" });
    function move(row, by) {
      const list = entries(), [it] = list.splice(row, 1);
      list.splice(row + by, 0, it);
      write(list);
      draw(`[data-row="${row + by}"] [data-move="${by < 0 ? "up" : "down"}"]:not([disabled]), [data-row="${row + by}"] [data-move]:not([disabled])`);
    }
    function draw(focus) {
      note.textContent = "";
      const list = entries();
      const tool = (row, how, words, run, off) => el("button", { type: "button", class: "subtle", "data-move": how, disabled: off || null,
        "aria-label": `${words} ${rowName(row)}`, onclick: run }, words);
      box.replaceChildren(...list.map(([key, was], row) => el("fieldset", { class: "rows-row", "data-row": row },
        el("legend", {}, rowName(row)),
        [keyed, ...rest].map((col) => cell(row, key, was, col)),
        el("div", { class: "rows-tools" }, list.length > 1 ? [tool(row, "up", "Move up", () => move(row, -1), row === 0),
          tool(row, "down", "Move down", () => move(row, 1), row === list.length - 1)] : null,
          tool(row, "remove", "Remove", () => { const l = entries(); l.splice(row, 1); write(l);
            draw(l.length ? `[data-row="${Math.min(row, l.length - 1)}"] :is(select, input, textarea)` : "[data-add]"); })))),
        el("button", { type: "button", class: "secondary", "data-add": true, onclick: () => {
          const l = entries();
          if (!l.some(([k]) => k === "")) write(l.concat([["", flat ? "" : {}]]));
          draw(`[data-row="${entries().findIndex(([k]) => k === "")}"] :is(select, input, textarea)`);
        } }, `Add ${f.one || "a row"}`), note);
      const to = focus && box.querySelector(focus);
      if (to) to.focus();
    }
    draw();
    if (asked && !fieldsSeen.has(asked))
      fetch(`/api/choices?for=${encodeURIComponent(from)}&fields=${encodeURIComponent(held || "")}`
        + (named ? `&named=${encodeURIComponent(named)}&workflow=${encodeURIComponent(wf.id || "")}` : ""), { credentials: "same-origin" })
        .then((r) => (r.ok ? r.json() : Promise.reject()))
        .then((got) => { fieldsSeen.set(asked, got.fields || []); fields = got.fields || [];
          if (!fields.length || !box.isConnected) return;
          const on = box.contains(document.activeElement) ? document.activeElement : null, named = on && on.getAttribute("aria-label");
          draw(named ? `[aria-label="${CSS.escape(named)}"]` : on && on.matches("[data-add]") ? "[data-add]" : null); })
        .catch(() => {});
    return box;
  }
  // Who a notice tells, picked from the groups and people the editor already offers, and from the run. What is written is the JSON
  // as it was: one as text, several as a list; one of a shape the picker does not know stays in the list and is shown as it is.
  function toldControl(s, f) {
    const label = f.label || f.name, known = new Set(cat.persons || []);
    const people = (cat.members || []).filter(([id]) => known.has(id));
    const held = () => { const v = s.params[f.name]; return v === undefined || v === "" ? [] : Array.isArray(v) ? v : [v]; };
    const keyOf = (v) => (typeof v === "string" ? v : JSON.stringify(v));
    // what the run holds that names people: a member, or a list of them
    const many = (prefix, words, fields) => (fields || []).filter((x) => x.name && x.list && x.type === "member")
      .map((x) => [`${prefix}.${x.name}`, `${words}: ${x.label || x.name}`]);
    const fromRunRefs = [["run.started_by", "whoever started the run"],
      ...runRefs(s).filter(([, , kind]) => kind === "member"),
      ...many("record", "the record", (cat.record_fields || {})[wf.record]), ...many("input", "what the starter gave", wf.input)];
    const cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);
    const runWords = new Map(fromRunRefs.map(([v, t]) => [v, v.endsWith(".by") ? "Whoever did: " + t.replace(/: who did it$/, "") : cap(t)]));
    const groupWords = (id) => { const r = cat.roles.find((x) => x.id === id); return r && `Everyone in ${r.name}`; };
    function wordsFor(v) {
      if (typeof v !== "string") return keyOf(v);
      const path = /^\{\{\s*([A-Za-z0-9_.\-]+)\s*\}\}$/.exec(v);
      if (path) return runWords.get(path[1]) || v;
      if (v.startsWith("role:")) return groupWords(v.slice(5)) || v;
      const who = (cat.members || []).find(([id]) => id === v.replace(/^member:/, ""));
      return who ? who[1] : v;
    }
    const way = (value, words, group, about, from) => ({ title: words, about: about || "", find: about || "", from: from || "", group,
      reach: [{ value, words }] });
    const options = () => {
      const on = new Set(held().map(keyOf));
      return [...cat.roles.map((r) => way("role:" + r.id, groupWords(r.id), "Groups", "", r.from)),
        ...people.filter(([id]) => !on.has(id)).map(([id, name, what]) => way("member:" + id, name, "People", what)),
        ...[...runWords].map(([v, t]) => way(`{{${v}}}`, t, "From the run"))];
    };
    const write = (list) => {
      if (!list.length) delete s.params[f.name];
      else s.params[f.name] = list.length === 1 && !Array.isArray(s.params[f.name]) ? list[0] : list;
      changed(false);
    };
    return el("div", { class: "pick-param" }, pickBox({ label, k: f.name, hint: () => "Search people and groups", options,
      chosen: () => held().map((v) => ({ value: keyOf(v), words: wordsFor(v) })),
      add: (w) => write(held().concat(w.value)),
      drop: (key) => { const list = held().slice(), at = list.findIndex((v) => keyOf(v) === key); if (at >= 0) list.splice(at, 1); write(list); } }));
  }
  function paramControl(s, f) {  // one declared parameter as the control its type asks for
    const cur = s.params[f.name], t = f.type || "string", want = f.list ? "" : wantedKind(t);
    if (s.action === "notice.send" && f.name === "to" && (cur === undefined || typeof cur === "string" || Array.isArray(cur)))
      return toldControl(s, f);
    if (s.action === "record.update" && f.name === "increment" && amountsFit(cur)) return increaseControl(s, f);
    const put = (v) => { setParam(s, f.name, v); renderPanel();
      const to = panel.querySelector(`[data-param="${CSS.escape(f.name)}"] .run-chip button, [data-param="${CSS.escape(f.name)}"] input, [data-param="${CSS.escape(f.name)}"] select`);
      if (to) to.focus(); };
    const asText = (v) => v === undefined || v === null ? "" : typeof v === "object" ? JSON.stringify(v) : String(v);
    if (t === "object") return objectControl(s, f);
    if (t === "record") return recordControl(s, f);
    if (t === "rows") return rowsControl(s, f);
    if (t === "member" && !f.list) return pickControl(s, f, (cat.members || []).map(([id, name, what]) => [id, what ? `${name} (${what})` : name]),
      [["run.started_by", "whoever started the run", "member"], ...runRefs(s).filter(([, , kind]) => !kind || kind === "member")]);
    if (f.states_of) return pickControl(s, f, statesOf(s.params[f.states_of]), runRefs(s).filter(([, , kind]) => !kind));
    if (t === "boolean" && f.tick && (cur === undefined || typeof cur === "boolean"))
      return el("label", { class: "radio" }, el("input", { type: "checkbox", checked: cur === true,
        onchange: (ev) => setParam(s, f.name, ev.target.checked || undefined) }), f.label || f.name);
    if (t === "json" || t === "list") {
      let place;
      if (cur === undefined || typeof cur !== "string") place = withRun(s, jsonBox(f.label || f.name, cur, (v) => setParam(s, f.name, v === null ? undefined : v), 3));
      else {
        const text = el("input", { type: "text", value: cur, "aria-label": f.label || f.name, oninput: (ev) => setParam(s, f.name, ev.target.value || undefined) });
        place = el("div", { class: "with-ref" }, text, fromRun(s, (v) => { text.value += v; text.dispatchEvent(new Event("input", { bubbles: true })); }));
      }
      return el("div", {}, place, el("small", { class: "muted" }, "JSON: text, a list or a table; or a value in double braces."));
    }
    if (t === "boolean") {
      const selb = el("select", { "aria-label": f.label || f.name, onchange: (ev) => setParam(s, f.name, ev.target.value === "" ? undefined : ev.target.value === "true") },
        el("option", { value: "" }, "not set"), el("option", { value: "true" }, "yes"), el("option", { value: "false" }, "no"));
      if (cur !== undefined && typeof cur !== "boolean") selb.append(el("option", { value: asText(cur) }, asText(cur)));
      selb.value = cur === undefined ? "" : asText(cur);
      return fromTheRun(s, cur, want, selb, put);
    }
    if (t === "choice" && f.choices) {
      const selc = el("select", { "aria-label": f.label || f.name, onchange: (ev) => setParam(s, f.name, ev.target.value || undefined) },
        el("option", { value: "" }, "not set"), f.choices.map((c) => el("option", { value: c }, (f.labels || {})[c] || c)));
      if (cur !== undefined && !f.choices.includes(cur)) selc.append(el("option", { value: asText(cur) }, asText(cur)));
      selc.value = asText(cur);
      return want ? fromTheRun(s, cur, want, selc, put) : selc;
    }
    const input = t === "text" ? el("textarea", { rows: 2, "aria-label": f.label || f.name }) : el("input", { type: "text", "aria-label": f.label || f.name });
    input.value = asText(cur);
    input.addEventListener("input", () => setParam(s, f.name, cur !== undefined && input.value === asText(cur) ? cur : paramValue(f, input.value)));
    if (f.name === "type") input.addEventListener("change", () => renderPanel());  // the names ``data`` offers are the type's
    if (((actionOf(s.action) || {}).params || []).some((x) => x.named_by === f.name)) input.addEventListener("change", redrawKeeping);
    if (want) return fromTheRun(s, cur, want, input, put);
    return el("div", { class: "with-ref" }, input, fromRun(s, (v) => { input.value += v; input.dispatchEvent(new Event("input", { bubbles: true })); }));
  }
  // the type of the record a parameter names: a fixed address's, a reference field's single target, else the run's record's
  function typeNamed(v) {
    const held = asReference(v) || "", field = /^\{\{\s*record\.([A-Za-z0-9_]+)\s*\}\}$/.exec(held);
    if (/^[A-Za-z][A-Za-z0-9_]*\//.test(held)) return held.split("/")[0];
    const f = field && ((cat.record_fields || {})[wf.record] || []).find((x) => x.name === field[1]), of = f ? list(f.target) : [];
    return of.length === 1 && of[0] !== "*" ? of[0] : wf.record;
  }
  // A state is its workflow's (#768): for the run's own record, the states being edited here (and any its type lists too); for
  // another, those its type lists, else those of the workflows its records follow.
  function statesOf(v) {
    const held = asReference(v) || "", listed = cat.record_states || {};
    if (held && !/^\{\{\s*(run\.record|record\.id)\s*\}\}$/.test(held)) {
      const t = typeNamed(v);
      return listed[t] || (cat.followed_states || {})[t] || [];
    }
    const here = wf.state.map((st) => [st.id, stateName(st.id)]);
    return here.concat((listed[wf.record] || []).filter(([id]) => !stateById(id)));
  }
  // One of a list the editor knows, or a value from the run. What is written and is not in the list is kept and shown as it is.
  function pickControl(s, f, options, refs) {
    const cur = s.params[f.name], label = f.label || f.name, held = cur === undefined ? "" : typeof cur === "string" ? cur : JSON.stringify(cur);
    const at = () => panel.querySelector(`[data-param="${CSS.escape(f.name)}"] .run-chip button, [data-param="${CSS.escape(f.name)}"] select`);
    const put = (v) => { setParam(s, f.name, v); renderPanel(); const to = at(); if (to) to.focus(); };
    const path = /^\{\{\s*([A-Za-z0-9_.\-]+)\s*\}\}$/.exec(held), ref = path && refs.find(([v]) => v === path[1]);
    if (ref) return el("div", { class: "with-ref" }, runChip(refWords(ref), () => put(undefined)));
    const select = el("select", { "aria-label": label, onchange: (ev) => put(ev.target.value || undefined) },
      el("option", { value: "" }, "not set"), options.map(([v, t]) => el("option", { value: v }, t)),
      held && !options.some(([v]) => v === held) ? el("option", { value: held }, held) : null);
    select.value = held;
    return el("div", { class: "with-ref" }, select, fromRun(s, put, refs));
  }
  // the fixed template the run's record was made from, where the start makes it from one before the automation ``s``
  function madeFrom(s, name) {
    const maker = wf.start.makes && wf.start.do.find((a) => a.id === wf.start.makes);
    if (!maker || maker === s || (wf.trigger || {}).event || wf.start.do.indexOf(s) > -1 && wf.start.do.indexOf(s) < wf.start.do.indexOf(maker)) return null;
    const spec = ((actionOf(maker.action) || {}).params || []).find((x) => x.name === name && x.type === "record");
    return spec ? [maker.action + "." + name, asReference((maker.params || {})[name])] : null;
  }
  function actionForm(s) {
    const a = actionOf(s.action);
    if (!s.params) { s.params = {}; unset.add(s); }  // the controls write into it; taken off again if they wrote nothing
    const asJson = jsonMode.has(s) || !a || !a.params || (a.open && !a.params.length);
    const known = a && a.params ? new Set(a.params.map((f) => f.name)) : null;
    const other = known ? Object.keys(s.params).filter((k) => !known.has(k) && k !== "remark") : [];
    const json = el("textarea", { rows: 8, class: "code", spellcheck: "false", "aria-label": "Parameters (JSON)",
      oninput: (ev) => { try { s.params = JSON.parse(ev.target.value || "{}"); ev.target.classList.remove("bad-json"); changed(false); }
        catch (e) { ev.target.classList.add("bad-json"); } } });
    json.value = JSON.stringify(s.params || {}, null, 2);
    const unread = el("small", { class: "muted", role: "alert" });  // said when a switch would drop text that does not read
    const toggle = a && a.params && !(a.open && !a.params.length) ? el("button", { type: "button", class: "subtle", "data-params-toggle": asJson ? "form" : "json", onclick: (ev) => {
      if (ev.target.closest("fieldset").querySelector(".bad-json")) { unread.textContent = "Put the JSON right first: what does not read would be lost."; return; }
      if (asJson) jsonMode.delete(s); else jsonMode.add(s); renderPanel(); } }, asJson ? "Use the form" : "Edit as JSON") : null;
    const rows = asJson ? [el("label", {}, "Parameters (JSON)", json,
      el("small", {}, "Values in double braces, e.g. {{run.record}} or {{sort.reason}}, are filled in from the run, as data."))]
      : a.params.map((f) => {
          const control = paramControl(s, f);
          const tick = control.matches("label.radio");  // a tick says its own label beside its box
          const picks = control.matches(".pick-param");  // a picker says its own label, and needs no words on what to type
          return el(tick || picks || f.type === "record" || f.type === "rows" || control.querySelector(".run-chip") ? "div" : "label", { "data-param": f.name },
            tick || picks ? null : el("span", {}, f.label || f.name, f.required ? [" ", el("span", { class: "muted" }, "required")] : null),
            control, f.help && !picks ? el("small", {}, sentence(f.help)) : null); });
    return el("fieldset", { "data-action-form": a && a.params ? "typed" : "json" }, el("legend", {}, "What it does"),
      select("Action", s, "action", (cat.actions || []).map((x) => [x.id, actionWords(x), x.from]).sort((p, q) => p[1].localeCompare(q[1])),
        { blank: "choose", rebuild: true }),
      throughNote(s),
      ...rows,
      a && a.open && !asJson ? el("small", { class: "muted" }, "It keeps any name it is given: add them in the JSON.") : null,
      other.length ? el("small", { class: "muted" }, `Also kept, not on this form: ${other.join(", ")}. Edit as JSON to change them.`) : null,
      toggle, unread,
      a && (a.asks || []).length ? checks("May ask Nova for, while it runs", s, "reads", a.asks, { help: "Whoever approves this workflow reads them here." }) : null,
      a && a.also ? el("small", { class: "muted", "data-k": "also" }, `It ${a.also}.`) : null,
      a && (a.changes || []).length ? checks(a.also ? "May change, comment on or move" : "May change", s, "writes", a.changes, { help: "Whoever approves this workflow reads them here." }) : null);
  }
  // what an automation (or the script that keeps a task's answer) sends through an action first (``nova/through.py``), in words: read only
  function throughNote(s) {
    if (!s || !s.through) return null;
    const named = (id) => actionWords((cat.actions || []).find((x) => x.id === id) || { id });
    return el("p", { class: "muted", "data-k": "through" }, `The agent's answer goes through ${named(s.through.action)}, which changes nothing, ` +
      `into what ${named(s.action)} writes, before anybody has read it. Change this as JSON.`);
  }
  // under "More", for an action of the organization's own that runs after a step an agent may take (``nova/agent_writes.py``)
  function afterAgent(s, type, owner) {
    if (!owner || owner === wf.start || !String(s.action || "").startsWith("own.")) return null;
    const todo = [type === "do" ? owner.from : owner.id], seen = new Set();
    let agent = false;
    while (todo.length && !agent) {
      const id = todo.pop();
      if (seen.has(id)) continue;
      seen.add(id);
      const st = stateById(id);
      agent = !!st && st.work.some((w) => w !== s && w.kind === "task" && (w.skill || w.block));
      wf.edge.filter((e) => e.to === id).forEach((e) => todo.push(e.from));
    }
    if (!agent) return null;
    const sw = (label, k, on, help) => el("label", { class: "radio", "data-k": k }, el("input", { type: "checkbox", checked: s[k] === on,
      onchange: (ev) => { if (ev.target.checked) s[k] = on; else delete s[k]; if (k === "as") delete s.tells_agent; changed(true); } }), label, el("small", {}, help));
    return [type === "do" ? sw("Write the agent's answer before anybody has read it", "unread", true,
        "Only into a draft, which says it was not read until a person has.") : null,
      sw("Read and change as the workflow", "as", "workflow", "What the action and this step both name, not only what the agent may read."),
      s.as ? csv("What the agent may not read but may be told", s, "tells_agent",
        { placeholder: "e.g. Batch -> Submission.summary", help: "Whoever approves this workflow reads each one." }) : null];
  }
  function paramsEditor(s, b) {
    if (!s.params) { s.params = {}; unset.add(s); }
    const rows = b.inputs.map((f) => {
      const cur = s.params[f.name];
      const ph = f.default !== undefined && f.default !== null ? `default: ${f.default}` : (f.choices ? f.choices.join(" | ") : "");
      return el("label", { "data-param": f.name }, el("span", {}, el("code", {}, f.name), " ", f.required ? el("span", { class: "muted" }, "required") : null),
        el("input", { type: "text", value: cur === undefined ? "" : String(cur), placeholder: ph,
          oninput: (ev) => { const v = paramValue(f, ev.target.value); if (v === undefined) delete s.params[f.name]; else s.params[f.name] = v; changed(false); } }),
        f.help ? el("small", {}, sentence(f.help)) : null);
    });
    const tip = b.kind === "task"
      ? "A plain value is written into the agent's prompt. A value in double braces, e.g. {{sort.reason}}, is read from the run and stays data: the work must also read it (What it reads)."
      : "A plain value, or one read from the run in double braces, e.g. {{run.record}} or {{sort.reason}}.";
    return el("fieldset", {}, el("legend", {}, "Block parameters"), ...rows, el("small", { class: "muted" }, tip),
      el("p", {}, el("a", { href: "/blocks/" + b.id, target: "_blank" }, "Open the block"),
        el("span", { class: "muted" }, ` · returns ${b.outputs.join(", ") || "the fields of " + b.capability}` +
          (b.kind === "task" ? ` · agents need ${b.capability} in their profile` : ""),
          b.active ? "" : " · not approved yet: the workflow cannot be approved until it is")));
  }

  // ---- adding, renaming and removing
  const ID = /^[a-z0-9]+(-[a-z0-9]+)*$/;
  function fresh(prefix, taken) { let n = 1, id; do { id = `${prefix}-${n++}`; } while (taken.has(id)); return id; }
  const stepIds = () => new Set(allSteps().map((o) => o.id));
  // A state goes where its edges put it: the first way into one that has none yet moves it to just after the state that
  // way comes from (the order the states are written in is only how they are listed: the hub reads the forward order
  // from the graph).
  function place(e) {
    const to = stateById(e.to), from = stateById(e.from);
    if (!to || !from || to === from || wf.start.to === to.id) return;
    if (wf.edge.some((x) => x !== e && x.to === to.id)) return;
    const was = wf.state.indexOf(to);
    wf.state.splice(was, 1);
    wf.state.splice(wf.state.indexOf(from) + 1, 0, to);
  }
  // The types the workflow may be about: every one the hub offers this person; one the workflow already names (written
  // as text, or by someone with wider reach) stays in the list, so touching the diagram never drops it.
  function aboutOptions() {
    const types = (cat.types && cat.types.length ? cat.types : (cat.subject ? [{ id: cat.subject, about: cat.subject_about || cat.subject_label }] : []))
      .map((t) => [t.id, t.about || t.label, t.from]);   // the server writes the phrase ("a booking", "a work order"): one rule for the article
    if (wf.record && !types.some(([v]) => v === wf.record)) types.push([wf.record, (cat.said || {})[wf.record] || human(wf.record).toLowerCase()]);   // not offered here: said is a family's phrase, else named without an article
    return types;
  }
  function recordEvents() {  // what happens to a record of the type the workflow is about, as ``trigger.event`` says it
    const about = (aboutOptions().find(([v]) => v === wf.record) || [])[1];
    return about ? [["created", "is made"], ["updated", "is changed"], ["transitioned", "moves to another state"], ["signed", "is signed"]]
      .map(([k, words]) => ["record." + k + ":" + wf.record, about + " " + words]) : [];
  }
  // A new workflow about a type with states of its own starts from them (boot.starters: nova/web/workflow_editor.py,
  // from_lifecycle), as long as nothing was changed in the diagram; after that only when the person asks. boot.starter: what
  // any other starts from.
  const starters = boot.starters || {}, starts = [boot.starter, ...Object.values(starters)].filter(Boolean).map(norm);
  const drawn = (d) => JSON.stringify([d.start, d.state, d.edge, d.input || []]);
  const typeName = () => ((cat.types || []).find((t) => t.id === wf.record) || {}).label || human(wf.record);
  function startFrom(d) {
    if (!d || drawn(d) === drawn(wf)) return;
    const { start, state, edge, input } = JSON.parse(JSON.stringify(d));
    Object.assign(wf, { start, state, edge, input });
    if (pop.isOpen()) held.redraw = true;  // drawn anew once Done is pressed
    else { sel = null; if (graph) { graph.destroy(); graph = null; } }  // another diagram altogether: a fresh view of it
    say(d === boot.starter ? "The diagram is the plain start again." : `The stages are now the states of ${typeName()}, and its moves the ways out.`);
  }
  function followType() {
    if (boot.starter && starts.some((d) => drawn(d) === drawn(wf))) startFrom(starters[wf.record] || boot.starter);
  }
  function fromItsStates() {  // offered while the diagram has other stages than the type has states
    const own = starters[wf.record], ids = (d) => JSON.stringify(d.state.map((s) => s.id).sort());
    return !own || ids(own) === ids(wf) ? null : el("p", {},
      el("button", { type: "button", class: "secondary", onclick: () => { startFrom(own); changed(true); } }, "Start from this type's states"),
      el("small", { class: "muted" }, " One stage for each state, in place of what is drawn here. Undo brings it back."));
  }
  // What is added from inside the popup is part of its draft: it opens one level in, and Cancel leaves it out with the rest.
  function inside(type, obj, owner) {  // a part of the open one, one level in; ``fresh``: just made
    changed(false);
    pop.push(Object.assign(level({ type, obj, owner }), { fresh: true }));
  }
  const slugOf = (words) => String(words || "").toLowerCase().normalize("NFKD").replace(/[\u0300-\u036f]/g, "").replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
  function addState() {  // nothing is in the diagram until "Add state": the new one is in the popup's draft
    const json = JSON.stringify(wf), was = pathOf(sel), was_dirty = dirty;
    const near = sel && sel.type === "state" ? sel.obj : null;
    const from = near && !near.terminal ? near : [...wf.state].reverse().find((x) => !x.terminal);
    const s = { id: fresh("state", new Set(wf.state.map((x) => x.id))), label: "", work: [] };
    const after = from ? wf.state.indexOf(from) : wf.state.length - 1;
    wf.state.splice(after + 1, 0, s);
    if (!wf.start.to && !wf.start.do.length) wf.start.to = s.id;
    openAt([{ type: "state", obj: s }], { focus: true,
      held: { json, was, at: was, dirty: was_dirty, touched: false, opener: addB, added: { from: from ? from.id : undefined, label: "", ownId: false, spare: s.id } } });
  }
  function followName(s, words) {  // a new state's id follows its name until somebody types one
    if (!held || !held.added || held.added.ownId) return;
    const taken = new Set(["start", ...wf.state.filter((x) => x !== s).map((x) => x.id)]);
    const stem = slugOf(words) || held.added.spare;
    let id = stem, n = 2;
    while (taken.has(id)) id = `${stem}-${n++}`;
    setStateId(s, id);
    const box = panel.querySelector("[data-k=id] input");
    if (box) box.value = id;
  }
  function makeEdge(s, to, label) {  // to: the state it goes to (itself: round again); without it, the next one
    const i = wf.state.indexOf(s), other = to || wf.state[i + 1] || wf.state.find((x) => x !== s) || s;
    const e = { id: fresh("way", new Set(wf.edge.map((x) => x.id))), label: label || (!to ? "Move on" : to === s ? "Again" : "To " + stateName(to.id)),
      from: s.id, to: other.id, do: [] };
    const last = wf.edge.map((x) => x.from).lastIndexOf(s.id);  // with the others out of the same state
    wf.edge.splice(last < 0 ? wf.edge.length : last + 1, 0, e);
    place(e);
    return e;
  }
  function addEdge(s, to) {  // drawn on the diagram from one state to another: there at once, and its settings open
    const json = JSON.stringify(wf), was = pathOf(sel), was_dirty = dirty;
    const e = makeEdge(s, to);
    sel = { type: "edge", obj: e }; dirty = true; nameId(); showGraph(); schedule();  // no step yet: Done makes the one
    say(`Added a way out from "${stateName(s.id)}" to "${stateName(e.to)}".`);
    openAt([sel], { focus: true, fresh: true, held: { json, was, at: was, dirty: was_dirty, touched: false, drawn: true } });
  }
  const KIND_NEW = {
    task: () => ({ title: "New task", kind: "task", risk: "low", fields: [{ name: "done", type: "boolean", label: "Done" }] }),
    gate: () => ({ title: "New decision", kind: "gate", risk: "low" }),
    automation: () => ({ title: "Do it automatically", kind: "automation", action: "message.send", params: {} }),
    wait: () => ({ title: "Wait", kind: "wait" }),
  };
  function addWork(s, kind) {
    const w = Object.assign({ id: fresh("work", stepIds()) }, KIND_NEW[kind]());
    s.work.push(w);
    inside("work", w, s);
  }
  function addPullBack(s) {  // to where the work on it was: the state it came from, else where a record enters
    const open = (id) => { const x = stateById(id); return x && x !== s && !x.terminal ? x : null; };
    const other = wf.edge.filter((x) => x.to === s.id).map((x) => open(x.from)).find(Boolean) || open(wf.start.to) || wf.state.find((x) => open(x.id));
    if (!other) return say("There is no state to pull it back to: add one where the work goes on.");
    const e = { id: fresh("pull-back", new Set(wf.edge.map((x) => x.id))), label: "Pull back", from: s.id, to: other.id, do: [] };
    wf.edge.push(e);
    place(e);
    inside("edge", e);
  }
  function addDo(e) {
    const a = { id: fresh("auto", stepIds()), title: "Do it automatically", action: "message.send", params: {} };
    e.do.push(a);
    inside("do", a, e);
  }
  function fixId(v, what) {
    v = v.trim();
    if (!ID.test(v) || v.includes("--")) { say(`${what}: lower-case letters, digits and single dashes.`); return null; }
    return v;
  }
  function renameState(s, v) {
    const nid = fixId(v, "A state's id"), old = s.id;
    if (!nid || nid === old) return renderPanel();
    setStateId(s, nid);
    changed(true);
  }
  function setStateId(s, nid) {  // and every word that names it
    const old = s.id;
    if (nid === old) return;
    s.id = nid;
    if (wf.start.to === old) wf.start.to = nid;
    for (const e of wf.edge) { if (e.from === old) e.from = nid; if (e.to === old) e.to = nid; }
    for (const a of allSteps()) {
      for (const k of ["to", "on_fail"]) if (a[k] === old) a[k] = nid;
      if (Array.isArray(a.moves)) a.moves = a.moves.map((m) => (m === old ? nid : m));
    }
    inGates("state", old, nid);
  }
  function renameStep(s, v) {
    const nid = fixId(v, "An id"), old = s.id;
    if (!nid || nid === old) return renderPanel();
    s.id = nid;
    inGates("work", old, nid);
    const re = new RegExp("(?<![A-Za-z0-9_-])" + old.replace(/-/g, "\\-") + "\\.", "g");
    for (const o of [...allSteps(), ...wf.edge]) {
      for (const k of ["after", "not_by"]) if (Array.isArray(o[k])) o[k] = o[k].map((a) => (a === old ? nid : a));
      if (o.review_of === old) o.review_of = nid;
      if (o.context) o.context = o.context.map((c) => (c === old ? nid : c.startsWith(old + ".") ? nid + c.slice(old.length) : c));
      for (const f of ["when", "agent_criteria", "until", "at"]) if (typeof o[f] === "string") o[f] = o[f].replace(re, nid + ".");
      if (o.params) o.params = JSON.parse(JSON.stringify(o.params).replace(new RegExp("\\{\\{\\s*" + old + "\\.", "g"), "{{" + nid + "."));
    }
    changed(true);
  }
  function renameEdge(e, v) {
    const nid = fixId(v, "A way out's id"), old = e.id;
    if (!nid || nid === old) return renderPanel();
    e.id = nid;
    // a condition that reads the choice: <work>.outcome == '<edge>'
    const re = new RegExp("(\\.outcome\\s*[!=]=\\s*)(['\"])" + old.replace(/-/g, "\\-") + "\\2", "g");
    for (const o of [...allSteps(), ...wf.edge]) for (const f of ["when", "agent_criteria"])
      if (typeof o[f] === "string") o[f] = o[f].replace(re, (m, a, q) => a + q + nid + q);
    changed(true);
  }
  function inGates(type, old, nid) {  // a state or a piece of work the gates name: renamed, or (no nid) gone
    for (const o of [wf.start, ...wf.edge, ...wf.state.flatMap((s) => s.work)]) eachGate(o.gates, (x) => {
      for (const s of (gateOf(x.gate) || { settings: [] }).settings.filter((y) => y.type === type)) {
        if (Array.isArray(x[s.name])) x[s.name] = x[s.name].map((v) => (v === old ? nid : v)).filter(Boolean);
        else if (x[s.name] === old) x[s.name] = nid;
      }
    });
  }
  function forget(id) {  // what pointed at a removed piece of work or automation
    inGates("work", id);
    for (const o of allSteps()) {
      for (const k of ["after", "not_by"]) if (Array.isArray(o[k])) o[k] = o[k].filter((a) => a !== id);
      if (o.review_of === id) delete o.review_of;
      if (o.context) o.context = o.context.filter((c) => c !== id && !c.startsWith(id + "."));
    }
  }
  function dropPart(type, obj, owner) {  // a state, its work, a way out or an automation, and what pointed at it
    if (type === "state") {
      for (const w of obj.work) forget(w.id);
      for (const e of wf.edge.filter((x) => x.from === obj.id || x.to === obj.id)) for (const a of e.do) forget(a.id);
      wf.state = wf.state.filter((x) => x !== obj);
      wf.edge = wf.edge.filter((x) => x.from !== obj.id && x.to !== obj.id);
      if (wf.start.to === obj.id) delete wf.start.to;
      inGates("state", obj.id);
      for (const a of allSteps()) for (const k of ["to", "on_fail"]) if (a[k] === obj.id) delete a[k];
    } else if (type === "edge") {
      for (const a of obj.do) forget(a.id);
      wf.edge = wf.edge.filter((x) => x !== obj);
    } else {
      const items = type === "work" ? owner.work : owner.do;
      items.splice(items.indexOf(obj), 1);
      if (type === "do" && owner === wf.start && wf.start.makes === obj.id) delete wf.start.makes;
      forget(obj.id);
    }
  }
  const partSaid = (type, obj) => ({ state: () => `the state "${stateName(obj.id)}", its work and every way into or out of it`,
    work: () => `the work "${stepTitle(obj)}"`, edge: () => `the way out "${edgeName(obj)}" and its automations`,
    do: () => `the automation "${stepTitle(obj)}"` }[type]());
  function besideIt(type, obj, owner) {  // where focus goes on the drawing once it is gone
    const i = wf.state.indexOf(obj), beside = wf.state[i - 1] || wf.state[i + 1];
    return type === "work" ? "state:" + owner.id : type === "edge" ? "state:" + obj.from
      : type === "do" ? (owner === wf.start ? "start" : "edge:" + owner.id) : beside ? "state:" + beside.id : "start";
  }
  async function remove(trigger) {  // Delete on the drawing: it asks first
    const { type, obj, owner } = sel;
    const what = partSaid(type, obj);
    const ok = await askConfirm(trigger, `Remove ${what}?`, { danger: true, title: "Remove this?", label: "Remove" });
    if (!ok) return;
    const near = besideIt(type, obj, owner);
    dropPart(type, obj, owner);
    sel = null; changed(true);
    say(`Removed ${what}.`);
    if (!(graph && graph.focus(near))) addB.focus();
  }
  function removeIn({ type, obj, owner }) {  // from its popup: no question on top of it, since Cancel and Undo bring it back
    const what = partSaid(type, obj), near = besideIt(type, obj, owner), deeper = pop.levels().length > 1;
    dropPart(type, obj, owner);
    changed(false);
    if (deeper) return pop.pop();
    pop.shut();
    finish();
    say(`Removed ${what}.`);
    toast.say("Removed.", "Undo", () => step(-1));
    if (!(graph && graph.focus(near))) addB.focus();
  }
  function removeSelected() { if (sel && sel.type !== "start") remove(document.activeElement); }

  // ---- the popup: what a part opens with, and what Done and Cancel do
  const put = (...k) => panel.append(...k.flat(3).filter((x) => x !== null && x !== undefined && x !== false));
  const stateOptions = () => wf.state.map((s) => [s.id, stateName(s.id)]);
  const loz = (s) => el("span", { class: "loz " + (TONES[s.tone] || "default") }, s.label || human(s.id) || "New state");
  const hint = (words) => el("p", { class: "sp-hint" }, words);
  const KINDS = { task: ["Task", "task", "Someone fills something in"], gate: ["Decision", "sign", "Someone signs which way it goes"],
    automation: ["Automation", "bolt", "Nova does it"], wait: ["Wait", "clock", "Until something holds, or for a time"] };
  const kindMark = (kind) => el("span", { class: "sp-ki " + (KINDS[kind] ? kind : "task") }, setIcon((KINDS[kind] || KINDS.task)[1]));
  function renderPanel() { if (pop.isOpen()) pop.draw(); }
  function level(entry) {
    return { entry, backWords: { state: "Back to the state", edge: "Back to the way out", start: "Back to the start" }[entry.type],
      draw() {
        sel = entry.type === "workflow" ? null : entry;
        sayers = [];
        return ({ workflow: workflowPanel, start: startPanel, state: statePanel, edge: edgePanel, work: stepPanel, do: stepPanel })[entry.type](entry.obj, entry.owner);
      } };
  }
  function openAt(entries, o) {
    o = o || {};
    toast.hide();
    starting.schedule = starting.event = false;
    const root_ = entries[0], at_ = pathOf(root_);
    held = o.held || { json: JSON.stringify(wf), was: at_, at: at_, dirty, touched: false,
      opener: root_.type === "workflow" ? settingsB : null };
    held.root = root_;
    const levels = entries.map(level);
    if (o.fresh) levels[levels.length - 1].fresh = true;
    pop.open({ levels, ok: held.added ? "Add state" : "Done", focus: o.focus, check: checkPopup, done: finish, cancel: leave });
  }
  function checkPopup() {  // a new state has a name before it is one
    if (!held.added || String(held.root.obj.label || "").trim()) return true;
    held.error = "Give the state a name.";
    pop.draw();
    panel.querySelector("input.sp-name").focus();
    return false;
  }
  function closed() {  // the drawing and the problems are the model's again
    typing = null;
    if (held.redraw && graph) { graph.destroy(); graph = null; }  // another diagram altogether: a fresh view of it
  }
  function finish() {
    const h = held;
    for (const s of unset) if (s.params && !Object.keys(s.params).length) delete s.params;
    unset.clear();
    if (!h.touched && !h.drawn) { wf = norm(JSON.parse(h.json)); sel = partAt(h.at); }  // nothing was set: as it was, to the letter
    else {
      const s = h.root.obj;
      if (h.added && h.added.from && wf.state.includes(s) && stateById(h.added.from)) {
        makeEdge(stateById(h.added.from), s, String(h.added.label || "").trim() || "To " + stateName(s.id));
      }
      sel = h.root.type === "workflow" ? null : partAt(pathOf(h.root));
    }
    closed();
    held = null;
    shown = h.was;
    record();
    shown = pathOf(sel);
    showGraph(); tools();
    if (h.touched) { if (h.added) say(`Added the state "${stateName(h.root.obj.id)}".`); schedule(); }
    if (lastShown) showProblems(...lastShown);  // its buttons lead into the model as it now is
    focusPart(h.opener);
  }
  function leave(levels) {
    const h = held;
    const kept = h.touched ? { json: JSON.stringify(wf), paths: levels.map((l) => pathOf(l.entry)), added: h.added, drawn: h.drawn, redraw: h.redraw } : null;
    held.redraw = false;
    wf = norm(JSON.parse(h.json));
    dirty = h.dirty;
    sel = partAt(h.at);
    closed();
    held = null;
    shown = pathOf(sel);
    showGraph(); tools();
    if (lastShown) showProblems(...lastShown);
    if (h.touched || h.drawn) schedule();
    focusPart(h.opener);
    if (kept) toast.say("Your changes were left out.", "Bring them back", () => bring(kept));
  }
  function bring(kept) {  // the draft a Cancel left out, open again where it was
    const json = JSON.stringify(wf), was = pathOf(sel), was_dirty = dirty;
    wf = norm(JSON.parse(kept.json));
    dirty = true;
    const entries = kept.paths.map(selectionAt);
    openAt(entries, { held: { json, was, at: kept.added || kept.drawn ? was : kept.paths[0], dirty: was_dirty, touched: true, added: kept.added,
      drawn: kept.drawn, redraw: kept.redraw, opener: kept.added ? addB : kept.paths[0][0] === "workflow" ? settingsB : null } });
  }
  // ---- each part's settings
  // How a workflow starts: the trigger's event and schedule (either, both or neither), the record its start makes, where a record
  // enters and what runs on the way. A schedule of days at a time is set by pressing the days; any other is written under More.
  const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
  function daysOf(words_) {  // the days and time of a schedule that says those, else null
    const m = /^(daily|weekdays|weekly ([a-z]{3}(?:,[a-z]{3})*)) (\d{1,2}:\d{2})$/.exec(String(words_ || "").trim().toLowerCase());
    if (!m) return null;
    const days = m[2] ? m[2].split(",") : m[1] === "daily" ? DAYS : DAYS.slice(0, 5);
    return days.every((d) => DAYS.includes(d)) ? { days, time: m[3].padStart(5, "0") } : null;
  }
  const scheduleOf = (days, time) => { const on = DAYS.filter((d) => days.includes(d)).join(",");
    return !on ? undefined : (on === DAYS.join(",") ? "daily" : on === DAYS.slice(0, 5).join(",") ? "weekdays" : "weekly " + on) + " " + time; };
  // where the clock starts it in each space, the record is made there: a place named under What it makes is taken off
  function noPlace() {
    for (const a of (wf.start || {}).do || []) {
      const place = a.action === "record.create" && a.id === wf.start.makes && (cat.places || {})[(a.params || {}).type];
      if (place && a.params.data) delete a.params.data[place.field];
    }
  }
  // a new workflow with a schedule and a record it makes starts in each space that uses it, until that is unticked
  function inEachSpace() {
    if (boot.locked_id || !(cat.places || {})[wf.record] || !(wf.start || {}).makes || !(wf.trigger || {}).schedule || wf.trigger.event) return;
    wf.trigger = Object.assign({}, wf.trigger, { in_spaces: true });
    noPlace();
  }
  const starting = { schedule: false, event: false, time: "08:00" };  // what was pressed and not yet said, while the popup is open
  function triggerFields() {
    const trigger = (k) => (wf.trigger || {})[k];
    const setTrigger = (k, v) => { wf.trigger = Object.assign({}, wf.trigger, { [k]: v }); if (!v) delete wf.trigger[k];
      if (!Object.keys(wf.trigger).length) delete wf.trigger; };
    const starts = { get event() { return trigger("event"); }, set event(v) { setTrigger("event", v); },
      get schedule() { return trigger("schedule"); }, set schedule(v) { setTrigger("schedule", v); },
      get start_check() { return trigger("start_check"); }, set start_check(v) { setTrigger("start_check", v); },
      get start_note_check() { return trigger("start_note_check"); }, set start_note_check(v) { setTrigger("start_note_check", v); },
      get in_spaces() { return trigger("in_spaces"); }, set in_spaces(v) { setTrigger("in_spaces", v); if (v) noPlace(); } };
    const at = daysOf(starts.schedule), other = !!starts.schedule && !at;  // a schedule the days cannot show
    const timed = !!starts.schedule || starting.schedule, heard = !!starts.event || starting.event;
    const how = [timed ? "schedule" : null, heard ? "event" : null, timed || heard ? null : "hand"].filter(Boolean);
    const press = F.press("It is started", "schedule event", how,
      [["hand", [setIcon("hand"), "By hand"]], ["schedule", [setIcon("clock"), "On a schedule"]], ["event", [setIcon("bolt"), "When something happens"]]],
      (which, on) => {
        if (which === "hand") { starting.schedule = starting.event = false; starts.schedule = starts.event = undefined; }
        else { starting[which] = on; if (!on) starts[which] = undefined; else if (which === "schedule") starts.schedule = "weekly mon " + starting.time; }
        if (which !== "event" && (!on || which === "hand")) starts.in_spaces = undefined;
        else if (which === "schedule") inEachSpace();
        changed(true);
      });
    const set = (days, time) => { starting.schedule = true; starting.time = time; starts.schedule = scheduleOf(days, time); changed(true); };
    const days = at ? at.days : [], time = at ? at.time : starting.time;
    const clock = el("input", { type: "time", value: time, onchange: (ev) => { if (ev.target.value) set(days, ev.target.value); } });
    const written = () => {
      const box = text("The schedule, as written", starts, "schedule", { placeholder: "e.g. monthly 1 09:00",
        help: "Hourly, every 15m, daily 07:00, weekly mon,fri 08:00, monthly 1 09:00 or monthly last 17:00." });
      box.querySelector("input").addEventListener("change", () => changed(true));  // the days follow it
      return box;
    };
    return { main: [press, hint("Who may start it by hand is set on the workflow's Access tab."),
      timed && !other ? [F.press("On", "schedule", days, DAYS.map((d) => [d, human(d)]),
        (d, on) => set(on ? days.concat(d) : days.filter((x) => x !== d), time)), F.two(el("label", {}, "At", clock))] : null,
      other ? hint("Its schedule is written under More.") : null,
      timed && (wf.start || {}).makes && ((cat.places || {})[wf.record] || starts.in_spaces) ? F.bool("In each space that uses it", starts, "in_spaces", { rebuild: true,
        help: "Each time, the clock starts one run for every space that uses this workflow, and its record is made there. Unticked, it starts one run, in the place chosen under What it makes." }) : null,
      heard ? text("When this happens", starts, "event", { placeholder: "Choose what happens", offers: recordEvents,
        help: "The record's fields fill the start form, so nobody does." }) : null],
    checks: [checkPick("Check a start with", starts, "start_check", "an action of the organization that may refuse a start and say why"),
      checkPick("Say above the start form", starts, "start_note_check", "an action whose words are shown before starting; it refuses nothing")].filter(Boolean),
    more: timed ? written() : null, open: other || !!(starts.start_check || starts.start_note_check) };
  }
  // start.makes: the automation that makes the record the run is about, when it is started with none. "A new <type>" is an automation of
  // record.create, made here with its values; "What “…” makes" is the first of the automations, where it may be the one.
  function makesFields(st) {
    const made = st.makes ? st.do.find((a) => a.id === st.makes) : null, plain = made && made.action === "record.create";
    const first = st.do[0], held_back = !!first && ["when", "for_each", "on_fail", "to"].some((k) => first[k]);
    const may = first && first.action && first !== made && !held_back && !!wf.record && !wf.new_record;
    const other = made && !plain ? made : may ? first : null;  // the automation the list offers by what it makes
    const params = plain ? made.params || {} : {};
    const types = (cat.types || []).map((t) => [t.id, t.label, t.from]);
    const about = { get type() { return made && !plain ? "made:" + made.id : params.type; }, set type(v) {
      if (!v) { if (plain) dropPart("do", made, st); else delete st.makes; return; }
      if (v.startsWith("made:")) { st.makes = v.slice(5); inEachSpace(); return; }
      wf.record = v;
      if (plain) { if (params.type !== v) made.params = Object.assign({}, made.params, { type: v, data: {} }); return; }
      const a = { id: fresh("make", stepIds()), title: "Make the record", action: "record.create", params: { type: v, data: {} } };
      st.do.unshift(a);
      st.makes = a.id;
      inEachSpace();
    } };
    if (made && !cat.places) askPlaces();   // (where an automation makes it too: whether it is made in each space is asked then)
    const place = plain ? (cat.places || {})[params.type] : null, data = params.data && typeof params.data === "object" ? params.data : {};
    const refOf = (v) => (v && typeof v === "object" ? v.reference || "" : v || "");
    const where = place ? { get at() { return refOf(data[place.field]); }, set at(v) {
      made.params.data = Object.assign({}, made.params.data);
      if (v) made.params.data[place.field] = { reference: v }; else delete made.params.data[place.field];
    } } : null;
    const why = !first || !first.action || other || plain ? null
      : held_back ? `"${stepTitle(first)}" can't be what makes it: it runs on a condition, for each of several, or sends the record elsewhere.`
      : !wf.record ? `To say "${stepTitle(first)}" makes it, say first what the workflow is about.` : null;
    return F.section("What it makes", null,
      F.two(select("A new", about, "type", [...(other ? [["made:" + other.id, `What "${stepTitle(other)}" makes`]] : []),
        ...kept(types, params.type)], { blank: "nothing: it is started on a record", rebuild: true, help: "The run is about it from then on." }),
        where && !(wf.trigger || {}).in_spaces ? select("In the space", where, "at", kept(place.options, where.at), { blank: "not said here", rebuild: true }) : null),
      why ? hint(why) : null,
      plain && !cat.places ? el("p", { class: "sp-hint", role: "status" }, "Looking up where it can be made…") : null,
      made && !plain ? F.row(kindMark("automation"), stepTitle(made), "Makes the record", () => pop.push(level({ type: "do", obj: made, owner: st }))) : null,
      plain && params.type && cat.places ? el("fieldset", { "data-k": "data" }, el("legend", {}, "The values of its fields"),
        objectControl(made, { name: "data", label: "The values of its fields", skip: place && !place.more ? [place.field] : [] })) : null);
  }
  let placesAsked = false;
  function askPlaces() {  // the spaces and folders a record may be made in: there may be thousands, so not with the page
    if (placesAsked) return;
    placesAsked = true;
    fetch("/api/workflows/places", { credentials: "same-origin" }).then((r) => (r.ok ? r.json() : {})).catch(() => ({}))
      .then((res) => { cat.places = res.places || {}; if (pop.isOpen()) inEachSpace(); renderPanel(); });  // (asked once the type is chosen: ticked then)
  }
  function startPanel(st) {
    const starts = triggerFields();
    put(el("h2", { class: "sp-name" }, "How it starts"),
      starts.main,
      makesFields(st),
      F.section("Where a new record goes", null, F.two(
        select("Enters in", st, "to", stateOptions(), { blank: "no state: it only runs its automations", rebuild: true }),
        text("Called", st, "label", { placeholder: "Filed", help: "Its arrival in the record's history." }))),
      doChips(st, "First, Nova does"),
      startGates(st),
      fieldsEditor(wf, "input", "What the starter gives", "", notRead),
      starts.more || starts.checks.length ? F.more(starts.open, starts.more, starts.checks) : null);
    return { title: "Start", where: el("span", {}, "Start") };
  }
  function doChips(e, label, help) {  // the automations on the way, each a chip that opens one level in
    return F.section(null, null, F.chips(label, "do", e.do.map((a) => ({ words: stepTitle(a),
      open: () => pop.push(level({ type: "do", obj: a, owner: e })),
      drop: () => { dropPart("do", a, e); changed(true); } })),
      F.adds([["Add an automation", "bolt", () => addDo(e)]]), help));
  }
  function startGates(st) {  // what a record being made is asked
    const L = list(st.gates);
    return gateBox("What has to hold to make one", L, (g) => !lib.later.includes(g.id), () => { if (L.length) st.gates = L; else delete st.gates; },
      L.length ? el("small", {}, "Every gate below has to hold.") : null);
  }
  const TONE_WORDS = [["", "Plain"], ["waiting", "Waiting"], ["active", "Being worked"], ["attention", "Needs attention"], ["done", "Done"], ["ended", "Ended"]];
  function who(s, key) {  // a state's edit_by or comment_by: groups, the people a field of the record names, whoever wrote it or has its work
    const said = { ...(s[key] || {}) };
    const at = new Proxy(said, { set(t, k, v) {  // what says nothing is left out, and a state that says nothing has no key
      if (v && v.length !== 0) t[k] = v; else delete t[k];
      if (Object.keys(t).length) s[key] = t; else delete s[key];
      return true;
    } });
    const fields = gateFields().filter((f) => f.only).map((f) => [f.name, f.only]);
    const pieces = wf.state.flatMap((x) => x.work.filter((w) => ["task", "gate"].includes(w.kind || "task")).map((w) => [w.id, stepTitle(w)]));
    return [checks("Groups", at, "roles", cat.roles.map((r) => [r.id, r.name]), { none: "no group yet" }),
      key === "edit_by" && fields.length ? checks("Whom the record names", at, "fields", fields) : null,
      key === "edit_by" ? bool("Whoever has written it", at, "authors") : null,
      pieces.length ? checks("Whoever has this work on it", at, "work", pieces) : null];
  }
  // a key that is true or says nothing: switched off, it is taken off
  const flag = (obj, k) => ({ get [k]() { return obj[k]; }, set [k](v) { if (v) obj[k] = true; else delete obj[k]; } });
  const textOnly = (words_) => hint(words_.replace(/\.$/, "") + ". Changed in its text.");
  function keptHere(s) {  // what the state does to what is kept in the record, and the signatures given there
    const inside = s.within && !s.contents && !s.signatures;
    const signed = s.signatures && s.signatures.map((m) => "\u201c" + (m.meaning || m) + "\u201d");
    return inside ? null : F.section("What is kept in it", "What the state does to the records kept in this one.",
      select("While it is here", s, "contents", kept(cat.contents, s.contents), { blank: "nothing is said", rebuild: true,
        after: () => { if (s.contents !== "open") delete s.contents_go_on; } }),
      s.contents === "open" || s.contents_go_on ? F.switchRow("Each goes on", flag(s, "contents_go_on"), "contents_go_on",
        { icon: "to", help: "Each " + cat.words.contents_go_on + "." }) : null,
      signed ? textOnly(cat.words.signatures + ": " + (signed.length ? signed.join(", ") : "None")) : null);
  }
  function handFields(e, from, back, auto) {  // what is said of the move a person makes along it; the rare ones go under More
    const hand = !back && !auto && (!!e.by_hand || !!from && !(from.work || []).length);
    const set = ["comment", "confirm", "sign", "stamp"].some((k) => e[k] !== undefined);
    const fields = gateFields().map((f) => [f.name, f.label]);
    for (const n of e.stamp || []) if (!fields.some(([v]) => v === n)) fields.push([n, human(n)]);
    const main = [
      hand || e.comment ? F.switchRow("Ask for a comment", flag(e, "comment"), "comment", { icon: "sign",
        help: hand ? "Whoever moves the record says why. Without a comment the move is refused." : "Said of a move made by hand." }) : null,
      hand || e.confirm ? text("Asked before the move", e, "confirm", { area: true, rows: 2, placeholder: "Optional: what the person is told first" }) : null,
      !back && !auto || e.sign ? text("What the signature means", e, "sign", { placeholder: "Optional: the move is then signed" }) : null,
    ].filter(Boolean);
    const rare = [
      !back && !auto && (!!from && !!(from.work || []).length) || e.by_hand
        ? F.switchRow("It is taken by hand", flag(e, "by_hand"), "by_hand", { icon: "sign",
          help: "No work leads this way: whoever may move the record takes it, on its page or a board." }) : null,
      hand || e.stamp ? checks("Fields it fills with who and when", e, "stamp", fields, { none: "no field to choose" }) : null,
      hand || e.escalation ? F.switchRow("Escalation may take it", flag(e, "escalation"), "escalation",
        { icon: "flag", help: cat.words.escalation + "." }) : null,
    ].filter(Boolean);
    return { main: main.length ? F.section("When a person makes this move", null, main) : null, rare,
      open: set || !!(e.by_hand || e.stamp || e.escalation) };
  }
  function saidOnly(e) {  // what an edge says that has no control
    return [e.writes ? textOnly(cat.words.writes) : null, e.out_of_use ? textOnly(cat.words.out_of_use) : null,
      e.drop_revision ? textOnly("It " + cat.words.drop_revision.replace("{}", stateName(e.to))) : null];
  }
  function statePanel(s) {
    const entry = sel, added = held.added && held.root.obj === s ? held.added : null;
    const before = [...new Set(wf.edge.filter((e) => e.to === s.id && e.from !== s.id).map((e) => e.from))].map(stateById).filter(Boolean);
    if (added && added.from && stateById(added.from)) before.push(stateById(added.from));
    const after = [...new Set(outOf(s.id).map((e) => e.to))].map(stateById).filter(Boolean);
    const where = [before.length ? before.map(loz) : el("span", {}, wf.start.to === s.id ? "Start" : "No way in yet"), setIcon("to"), loz(s),
      after.length ? [setIcon("to"), after.map(loz)] : null].flat(2).filter(Boolean);
    const people = s.work.some((w) => ["task", "gate"].includes(w.kind || "task")), auto = s.work.some((w) => w.kind === "automation" || w.kind === "wait");
    const mixed = "A state is worked by people or automated, never both";
    const over = s.terminal ? "A finished state holds no work for anyone" : null;
    const busy = !s.terminal && s.work.some((w) => w.kind !== "wait");
    const mark = (label, k, icon, help, off) => F.switchRow(label, flag(s, k), k, { icon, help, disabled: off });
    // the sections of who may do what here: one a state says stays in sight, whatever else it says
    const narrows = !(s.within || s.final || s.put_aside);
    const rows = s.work.map((w) => {
      const kind = kindOf("work", w), who = w.role ? roleName(w.role) : "";
      return F.row(kindMark(kind), stepTitle(w), [(KINDS[kind] || [human(kind)])[0], who, timingOf(w)].filter(Boolean).join(", "),
        () => pop.push(level({ type: "work", obj: w, owner: s })));
    });
    const ways = outOf(s.id).map((e) => {
      const to = stateById(e.to), gates = list(e.gates);
      return F.row(to ? loz(to) : el("span", { class: "loz" }, "?"), edgeName(e),
        pullsBack(e) ? "Pull back" : gates.length ? "Only if: " + gates.map(gateSays).join("; ") : e.when ? "Only when " + said(e.when) : "Always open",
        () => pop.push(level({ type: "edge", obj: e })));
    });
    put(F.name("Name", s, "label", { placeholder: "Name the state", after: added ? (v) => followName(s, v) : null }),
      added && held.error ? el("p", { class: "sp-error", role: "alert" }, held.error) : null,
      text("What people see here", s, "help", { area: true, rows: 2, placeholder: "Say in a sentence what is going on while a record is here" }),
      added ? F.section("How a record gets here", null, F.two(
        select("From", added, "from", wf.state.filter((x) => x !== s).map((x) => [x.id, stateName(x.id)]), { blank: "no way in yet", rebuild: true }),
        text("The button people press", added, "label", { placeholder: "e.g. Send for review" }))) : null,
      F.section(null, null, F.choice("How it looks", "tone", s.tone || "", TONE_WORDS.map(([v, t]) => [v, t, "loz " + (TONES[v] || "default")]),
        (v) => { if (v) s.tone = v; else delete s.tone; changed(true); }, { tags: true })),
      F.section("While a record is here", null, F.cards(
        mark("It is finished", "terminal", "flag", busy ? "Remove the work here first." : "What waits goes on, and lists count it as done.", busy),
        s.terminal ? mark("Its work was never done", "uncounted", "box", "The work ended here without being done.")
          : mark("It doesn't count above", "uncounted", "box", "No part of how far the work above it is: there is no work in it."),
        mark("It is locked", "locked", "lock", "People change nothing on it here."),
        mark("It is in force", "in_force", "check", "This is the one to go by. One state can say so."),
        mark("It is put aside", "put_aside", "box", "Lists of the work leave it out."),
        mark("It is final", "final", "lock", "Once here, a record stays as it is: nobody can change it or move it on."))),
      s.comment_by || narrows && s.locked && !s.edit_by
        ? F.section("Who may comment here", "In the record's file, while it stays locked. Nothing chosen: nobody does; comments on the record's page are "
          + "the permission specification's.", who(s, "comment_by")) : null,
      s.edit_by || narrows && !s.locked && !s.comment_by
        ? F.section("Who may edit it here", "Nothing chosen: everyone the permission specification lets. Choosing only takes away from them.",
          who(s, "edit_by")) : null,
      keptHere(s),
      F.section("Work", s.terminal ? "A finished state has none for anyone" : automated(s)
        ? "Its work is automated, so the record leaves by the first way out whose condition holds" : "What has to happen here",
      rows, s.work.length > 1 || s.in_order ? mark("One piece after the other", "in_order", "to", "Its work is done in this order.") : null,
      F.adds(Object.entries(KINDS).map(([k, [words, icon]]) => [words, icon, () => addWork(s, k),
        k !== "wait" && over ? over : (k === "task" || k === "gate") && auto ? mixed : (k === "automation" || k === "wait") && people ? mixed : null]))),
      F.section("Ways out", "Where a record goes from here", ways,
        F.adds([rests(s) ? ["Add a pull back", null, () => addPullBack(s)]
          : ["Add a way out", null, () => inside("edge", makeEdge(s))]])),
      F.more(!!s.phase || !!s.within,
        select("Is a step inside", s, "within", wf.state.filter((x) => x !== s && !x.within).map((x) => [x.id, stateName(x.id)]),
          { blank: "no: it is a state of its own", rebuild: true, help: "People see the record as being in that state while it is worked on here." }),
        text("Id", s, "id", { onchange: (v) => { if (added) added.ownId = true; renameState(s, v); },
          help: added && !added.ownId ? "Follows the name until you change it." : "The value of the record's state field." }),
        text("Phase", s, "phase", { help: "States with the same phase show as one step." })));
    return { title: added ? "New state" : "State " + stateName(s.id), where,
      remove: added ? null : { label: "Remove state", run: () => removeIn(entry) } };
  }
  function edgePanel(e) {
    const entry = sel, from = stateById(e.from), auto = !!from && automated(from), back = pullsBack(e);
    const when = () => text(auto ? "When" : "Offered only when", e, "when", { placeholder: "e.g. check.band in ['critical']", says: true,
      help: auto ? "The record leaves this way when it holds; the last way may go without." : "Without one it is always offered." });
    const onSaid = () => select("Nova takes it", e, "on", cat.on.map(([v, t]) => [v, t[0].toLowerCase() + t.slice(1)]), { blank: "no: a person or its work takes it",
      rebuild: true, after: () => { if (e.on) for (const k of ["when", "gates", "do", "main", "screen", "by_hand", "stamp", "confirm", "comment", "sign", "by_automation"]) delete e[k]; },
      help: "People get no button for it. It is asked nothing, and no gate or automation is on it." });
    if (e.on) {
      put(hint("When the work on a record here is cancelled, Nova moves it along this way. A state with no such way keeps its record."),
        el("div", { class: "sp-route" }, select("From", e, "from", stateOptions(), { blank: "choose a state", rebuild: true }), setIcon("to"),
          select("To", e, "to", stateOptions(), { blank: "choose a state", rebuild: true, after: () => place(e) })),
        text("Label", e, "label", { placeholder: "Optional: what the move is called" }),
        text("A word of help", e, "help", { area: true, rows: 2, placeholder: "Optional" }),
        saidOnly(e), onSaid(), F.more(false, text("Id", e, "id", { onchange: (v) => renameEdge(e, v), help: "Lower-case letters, digits and single dashes." })));
      return { title: "Way out when its work is cancelled", where: el("span", {}, "Way out"), remove: { label: "Remove way out", run: () => removeIn(entry) } };
    }
    const asked = auto || back ? null : screenAsked(e);
    const hand = handFields(e, from, back, auto || !!e.by_automation);
    put(back ? hint("Someone takes up a finished record again by hand. They say why, and pick who has the work it goes back to. "
        + "Leave this out where a record must never come back.") : null,
      F.name("Label", e, "label", { placeholder: "Name the button", help: "The words on the button people press." }),
      el("div", { class: "sp-route" }, select("From", e, "from", stateOptions(), { blank: "choose a state", rebuild: true }), setIcon("to"),
        select("To", e, "to", stateOptions(), { blank: "choose a state", rebuild: true, after: () => place(e) })),
      edgeGates(e, auto),
      back ? null : doChips(e, "On the way, Nova does"),
      text("A word of help beside the button", e, "help", { area: true, rows: 2, placeholder: "Optional" }),
      asked ? asked.main : null,
      hand.main, saidOnly(e),
      F.more((!!e.when) || !!e.by_automation || (!!asked && asked.open) || hand.open || !!e.main, !(back && !e.when) ? when() : null, asked ? asked.more : null,
        back ? null : F.switchRow("Nova makes this move", e, "by_automation", { icon: "bolt", help: "People get no button for it: an automation moves the record this way." }),
        back ? null : onSaid(),
        back && !e.main ? null : F.switchRow("The main button", flag(e, "main"), "main", { icon: "check",
          help: "Drawn as the way on, on the record's page." }),
        hand.rare,
        text("Id", e, "id", { onchange: (v) => renameEdge(e, v), help: "Lower-case letters, digits and single dashes." })));
    return { title: (back ? "Pull back " : "Way out ") + edgeName(e), where: el("span", {}, back ? "Pull back" : "Way out"),
      remove: { label: back ? "Remove pull back" : "Remove way out", run: () => removeIn(entry) } };
  }
  // ---- gates: what has to hold before a way out is taken, and who may take a piece of work. Each is picked from the library
  // (cat.gates, nova/web/gate_pages.py), set with controls, and said in words; nothing has to be typed that can be picked.
  const lib = Object.assign({ list: [], groups: {}, fields: {}, above: {}, goes: {}, compared: [], later: [], own: {}, move: {}, also: {} }, cat.gates);
  const gateOf = (id) => lib.list.find((g) => g.id === id);
  const gateFields = () => lib.fields[wf.record] || [];
  function eachGate(listed, f) { for (const x of list(listed)) if (x.any || x.all) eachGate(x.any || x.all, f); else f(x); }
  const gateSays = (x) => gateWords[JSON.stringify(x)] || (x.any ? "Any one of these" : x.all ? "All of these" : (gateOf(x.gate) || {}).title || human(x.gate));
  const openGates = new WeakSet();  // the gates whose settings are shown
  let newGate = null;  // the one just added: the next drawing gives it focus
  const slot = (x, name) => ({  // a setting as the controls take one: left empty, it is not written
    get v() { return x[name]; }, set v(v) { if (v === undefined || v === "" || v === false || Array.isArray(v) && !v.length) delete x[name]; else x[name] = v; } });
  const gateOffers = (s, g) => ({  // what a setting of the gate is picked from, on the way out or the work the panel shows; nothing for one that is written
    field: () => gateFields().filter((f) => (!s.of || s.of.includes(f.type)) && (!f.through || g.id === "named-in")).map((f) => [f.name, f.label]),
    group: () => cat.roles.map((r) => [r.id, r.name, r.from]),
    work: () => wf.state.filter((st) => st.id !== sel.obj.from).flatMap((st) => st.work)
      .filter((w) => w !== sel.obj && ["task", "gate"].includes(w.kind || "task")).map((w) => [w.id, stepTitle(w)]),
    state: () => stateOptions().filter(([id]) => id !== sel.obj.from),
    state_above: () => lib.above[wf.record] || [],
    choice: () => s.choices,
  }[s.type] || (() => null))();
  function gateSetting(g, x, s) {
    const label = s.label || human(s.name), at = slot(x, s.name), help = s.help, options = gateOffers(s, g);
    const pick = (from) => (s.many ? checks(label, at, "v", from, { none: "nothing here to pick", help })
      : select(label, at, "v", kept(from, x[s.name]), { blank: s.required || s.type === "value" ? "choose" : "nothing", rebuild: true, help }));
    const by = g.settings.some((y) => y.type === "value") && gateFields().find((f) => f.name === x.field);  // the field compared with a value
    const goes = (c) => (c === "one" ? by.list || ["list", "table"].includes(by.type) : !lib.goes[c] || lib.goes[c].includes(by.type) && !by.list);
    if (s.type === "choice") return pick(options.filter(([c]) => !by || goes(c) || x[s.name] === c));
    if (options) return pick(options);
    if (s.type === "yes") return bool(label, at, "v");
    if (s.type === "number") return text(label, at, "v", { number: true, help });
    if (x.is && !lib.compared.includes(x.is)) return null;  // filled, empty, changed: compared with nothing
    if (by && by.choices) return pick(by.choices);
    if (by && by.type === "boolean") {
      const yes = { get v() { return x[s.name] === undefined ? "" : String(x[s.name]); }, set v(v) { if (v) x[s.name] = v === "true"; else delete x[s.name]; } };
      return select(label, yes, "v", [["true", "yes"], ["false", "no"]], { blank: "choose" });
    }
    const box = text(label, at, "v", { number: !!by && ["number", "decimal"].includes(by.type), help });
    if (by && by.type === "date") box.querySelector("input").type = "date";
    return box;
  }
  function gateList(L, may, keep, inner) {  // the gates of a list, each with its settings behind its words, and the box that adds one
    const row = (x) => {
      const get = () => gateSays(x), off = () => "Take off: " + get(), group = x.any || x.all, g = gateOf(x.gate);
      const words = el("span", {}, get()), from = fromMark((g || {}).from), gone = el("span", { class: "visually-hidden" }, off());
      sayers.push([words, get], [gone, off]);
      const more = el("details", { open: openGates.has(x) || !!group, ontoggle: (ev) => (ev.target.open ? openGates.add(x) : openGates.delete(x)) },
        el("summary", {}, words, from),
        group ? gateList(group, may, keep, true) : g ? [el("small", {}, g.summary), g.settings.map((s) => gateSetting(g, x, s))]
          : el("small", {}, "This gate is not in the library."));
      if (x === newGate) { newGate = null; setTimeout(() => more.isConnected && more.querySelector("summary").focus(), 0); }
      return el("li", { "data-gate": x.gate || null }, more, el("button", { type: "button", class: "subtle", title: "Take off",
        onclick: () => { const was = get(); L.splice(L.indexOf(x), 1); keep(); changed(true); say(was + ": taken off."); } },
        el("span", { "aria-hidden": "true" }, "×"), gone));
    };
    const only = { field: gateFields().filter((f) => f.only).map((f) => ["fields", f.name, f.only]),
      group: cat.roles.filter((r) => lib.groups[r.id]).map((r) => ["groups", r.id, lib.groups[r.id]]) };
    const settable = (g) => g.settings.every((s) => !s.required || (gateOffers(s, g) || [1]).length);  // it has something to be set to here
    const things = lib.list.filter((g) => g.for.includes(wf.record) && may(g) && settable(g)).map((g) => {
      const ways = g.id === "named-in" ? only.field : g.id === "in-group" ? only.group : [];  // who it is, is most of what these say
      return { title: g.title, about: g.summary, from: g.from, find: [g.summary, ...ways.map((w) => w[2])].join(" "),
        reach: ways.length ? ways.map(([k, v, t]) => ({ value: JSON.stringify({ gate: g.id, [k]: [v] }), words: t }))
          : [{ value: JSON.stringify({ gate: g.id }), words: g.title }] };
    });
    const add = (x, words) => {
      const g = gateOf(x.gate);
      if (!x.any && g.settings.length && Object.keys(x).length === 1) openGates.add(x);  // it has still to be set
      if (words) gateWords[JSON.stringify(x)] = words;
      L.push(x); newGate = x; keep(); changed(true); say((words || "Any one of these") + ": added.");
    };
    return [L.length ? el("ul", { class: "ed-gates" }, L.map(row)) : null, el("div", { class: "sp-gate-add" },
      pickBox({ label: inner ? "Add a gate to these" : "Add a gate", k: null, hint: () => "Search the gates", options: () => things, chosen: () => [], drop: () => {},
        add: (way) => add(JSON.parse(way.value), way.words) }),
      sel.type === "edge" ? el("button", { type: "button", class: "subtle", onclick: () => add({ any: [] }) }, "+ Any one of several") : null)];
  }
  function gateBox(title, L, may, keep, ...lines) {
    const box = el("fieldset", { "data-k": "gates persons_only not_by" }, el("legend", {}, title), lines, gateList(L, may, keep));
    // a setting changed: the list is the model's before the control itself writes in it and says so (searching for one changes nothing)
    for (const ev of ["input", "change"]) box.addEventListener(ev, (x) => { if (x.target.closest(".ed-gates")) keep(); }, true);
    return box;
  }
  function edgeGates(e, auto) {  // the access list, what the type says of the move, and the gates: all of them have to hold
    const own = lib.own[e.id];  // with no list of its own, whoever the space's permission specification lets move such records
    const listed = auto ? "Nova takes it by itself, so its gates are about the record, never about a person."
      : own ? `Who may take it: ${own} (from the access list of this way out).`
      : `Who may take it: whoever may move ${lib.move[wf.record] || "records"} in the space.`;
    const type = (lib.also[wf.record] || []).filter((t) => t.to === e.to && (t.from.includes(e.from) || t.from.includes("*"))).flatMap((t) => t.says);
    const L = list(e.gates);
    return gateBox("Only if", L, (g) => !auto || g.about === "record", () => { if (L.length) e.gates = L; else delete e.gates; },
      el("p", { "data-access": "" }, listed, " ", lib.access && !auto ? el("a", { href: lib.access, target: "_blank" }, "Access") : null),
      type.length ? el("p", {}, "By the record type: " + type.join("; ") + ".") : null,
      L.length ? el("small", {}, "Every gate below has to hold too.") : null);
  }
  function workGates(s, kind) {  // of a piece of work: who may take it. The older words for it are read as gates, and written so once one is changed
    const L = [...(s.persons_only ? [{ gate: "a-person" }] : []), ...list(s.gates)], did = {};
    for (const n of list(s.not_by)) {
      const [, field, editors] = /^record\.([^.]+)(\.editors)?$/.exec(n) || [];
      if (n === "run") did.started = true;
      else if (n === "record.editors") did.wrote = true;
      else { const k = editors ? "wrote_in" : field ? "fields" : "work"; (did[k] = did[k] || []).push(field || n); }
    }
    if (Object.keys(did).length) L.push(Object.assign({ gate: "not-earlier" }, did));
    return gateBox("Gates", L, (g) => g.work && !(g.id === "a-person" && kind === "gate"),
      () => { if (L.length) s.gates = L; else delete s.gates; delete s.persons_only; delete s.not_by; });
  }
  // ---- a person's work: who it is given to and when it is due
  function fieldRefs(s, type) {  // what the run holds in fields of one type (not lists of them), as [name, words]
    const of = (prefix, words, fields) => (fields || []).filter((f) => f.name && !f.list && type.test(f.type))
      .map((f) => [`${prefix}.${f.name}`, `${words}: ${f.label || f.name}`]);
    return [...of("record", "the record", (cat.record_fields || {})[wf.record]), ...of("input", "what the starter gave", wf.input),
      ...allSteps().filter((o) => o !== s).flatMap((o) => of(o.id, stepTitle(o), o.fields))];
  }
  // a value the form does not offer (written as text) stays in its list, so it is shown and not lost
  const kept = (options, v) => (!v || options.some(([x]) => x === v) ? options : [...options, [v, String(v)]]);
  function inserting(s, control, refs, name, join) {  // a text control with a list beside it that writes into it
    const box = control.querySelector("input");
    return el("div", {}, control, fromRun(s, (v) => { box.value = join && box.value.trim() ? box.value + join + v : v;
      box.dispatchEvent(new Event("input", { bubbles: true })); }, refs, name));
  }
  // Who does it, as chips; what they write is ``assign_to`` (one person, fixed) or ``default_to`` (offered first, in order). The two
  // as they are written, and anything a chip cannot show, are under More (``open``: the definition holds such a thing).
  function whoFields(s, kind, roles) {
    const named = fieldRefs(s, /^member$/), people = [["run.started_by", "whoever started the run"], ...named, ...namedPeople(named),
      ...allSteps().filter((o) => o !== s && ["task", "gate"].includes(o.kind || "task"))
        .map((o) => [o.id + ".by", `whoever did: ${stepTitle(o)}`])];
    const plain = { "record.assignee": "the record's assignee", "record.reporter": "the record's reporter" };
    const options = [["mover", "whoever moves the record"], ...people.map(([v, t]) => [`{{${v}}}`, plain[v] || t])];
    const words = new Map(options), cap = (t) => t.charAt(0).toUpperCase() + t.slice(1);
    const offered = list(s.default_to), chosen = s.assign_to ? [s.assign_to] : offered;
    const odd = chosen.some((v) => !words.has(v)) || (!!s.assign_to && offered.length > 0);
    const write = (values, only) => {
      delete s.assign_to; delete s.default_to;
      if (values.length === 1 && values[0] !== "mover" && !only) s.assign_to = values[0];
      else if (values.length) s.default_to = values;
      changed(true);
    };
    const only = !s.assign_to && offered.length > 0;
    const add = el("select", { "aria-label": "Add who does it", onchange: (ev) => { if (ev.target.value) write(chosen.concat(ev.target.value), only); } },
      el("option", { value: "" }, "Add who does it"), options.filter(([v]) => !chosen.includes(v)).map(([v, t]) => el("option", { value: v }, cap(t))));
    const chips = F.chips("Who does it", "assign_to default_to", chosen.filter((v) => words.has(v)).map((v) => ({ words: cap(words.get(v)),
      drop: () => write(chosen.filter((x) => x !== v), only) })), add,
      odd ? "More of it is written under More." : chosen.length ? (chosen.length > 1 ? "Offered in this order." : null) : "With nobody named, whoever moves the record picks.");
    const first = { get v() { return list(s.default_to); }, set v(x) { s.default_to = x.length ? x : undefined; } };
    const fixed = select("Give it to", s, "assign_to", kept(people.map(([v, t]) => [`{{${v}}}`, t]), s.assign_to), { blank: "picked as the record moves", rebuild: true });
    const order = csv("Or offer first, in order", first, "v", { placeholder: "e.g. mover, {{record.keeper}}" });
    order.querySelector("input").addEventListener("change", () => changed(true));
    return { open: odd, main: [chips,
      chosen.length === 1 && chosen[0] !== "mover" && words.has(chosen[0]) ? el("label", { class: "radio" },
        el("input", { type: "checkbox", checked: only, onchange: (ev) => write(chosen, ev.target.checked) }), "Only offered first: whoever moves the record may pick another") : null,
      hint("The groups on the workflow's Access tab limit who can be picked.")],
    more: [fixed, inserting(s, order, [["mover", "whoever moves the record"], ...people], "Add a person to offer", ", "),
      kind === "task" ? select("An agent's work that comes back goes to", s, "people_role", kept(roles, s.people_role),
        { blank: "no group in particular", help: "When its sponsor rejects it, or the agent gives it up." }) : null] };
  }
  // a time as a number and its unit (``30m``, ``4h``, ``2d``, ``1w``)
  function duration(label, obj, k) {
    const m = /^(\d+)([mhdw])$/.exec(String(obj[k] || "").trim());
    const num = el("input", { type: "number", min: "1", step: "1", value: m ? m[1] : "", "aria-label": label });
    const unit = el("select", { "aria-label": label + ": unit" }, [["m", "minutes"], ["h", "hours"], ["d", "days"], ["w", "weeks"]]
      .map(([v, t]) => el("option", { value: v, selected: v === (m ? m[2] : "d") ? "selected" : null }, t)));
    const write = () => {
      if (/^[1-9]\d*$/.test(num.value)) obj[k] = num.value + unit.value;
      else if (/^\d+[mhdw]$/.test(String(obj[k] || "").trim())) obj[k] = undefined;
      else return;
      changed(false);
    };
    num.addEventListener("input", write);
    unit.addEventListener("change", write);
    return { open: !!obj[k] && !m, box: el("fieldset", { class: "sp-duration", "data-k": m || !obj[k] ? k : null }, el("legend", {}, label), el("div", {}, num, unit),
      obj[k] && !m ? el("small", {}, "A date is written under More.") : null) };
  }
  function dueFields(s, roles) {
    const within = duration("Done within", s, "due");
    const written = text("Due", s, "due", { help: "A time after the work opens (30m, 4h, 2d, 1w), or a date the run holds: {{record.due}} - 2d." });
    written.querySelector("input").addEventListener("change", () => changed(true));
    return { open: within.open, main: [within.box, F.two(
      select("Priority", s, "priority", kept([["urgent", "urgent: top of every queue"]], s.priority), { blank: "normal", help: "Urgent needs a due time." }),
      select("When it is overdue, tell", s, "escalate_to", kept(roles, s.escalate_to), { blank: "no group", help: "Needs a due time." }))],
    more: inserting(s, written, [["run.today", "today's date"], ...fieldRefs(s, /^date(time)?$/)], "Use a date from the run") };
  }
  // ``fields_from``: the form of the answer is one the run holds. Offered: only what a proposal takes, of what the run holds by then.
  const FIELDS_FROM = /^(provider:|action:)?[a-z][a-z0-9\-]*(\.[A-Za-z_][A-Za-z0-9_\-]*)+$/;
  function formsHeld(s) {
    const out = [], earlier = earlierThan(s);
    for (const a of earlier.automations) if (a.id && !a.for_each) for (const [name, label] of (actionOf(a.action) || {}).forms || [])
      out.push([`${a.id}.${name}`, `${label}, from ${a.title || actionWords(actionOf(a.action))}`]);
    for (const c of s.context || []) {
      const p = c.startsWith("provider:") && c.slice(9), a = c.startsWith("action:") && (cat.context_actions || []).find((x) => x.value === c);
      if (p && p in (cat.provider_from || {})) out.push([c + ".form", "The form of " + ((cat.provider_words || {})[p] || human(p))]);
      if (a && !a.outside) out.push([c + ".form", "The form " + a.title + " works out"]);
    }
    return out.filter(([v]) => FIELDS_FROM.test(v));
  }
  function formPick(s) {
    if (!s.fields_from && !formsHeld(s).length && !(s.context || []).length) return null;
    const pick = el("select", { onchange: (ev) => { s.fields_from = ev.target.value || undefined; changed(false); } });
    const fill = () => {  // again as it is opened: what the work reads may have changed since
      pick.replaceChildren(el("option", { value: "" }, "no: ask what is written below"),
        ...kept(formsHeld(s), s.fields_from).map(([v, t]) => el("option", { value: v }, t)));
      pick.value = s.fields_from || "";
    };
    fill();
    pick.addEventListener("focus", fill);
    return el("label", { "data-k": "fields_from" }, "Ask a form the run holds", pick,
      el("small", {}, "Its fields are asked one by one. Where it holds none, the ones below are asked."));
  }
  function stepPanel(s, owner) {
    const entry = sel, type = sel.type, kind = kindOf(type, s);
    const others = allSteps().filter((o) => o !== s);
    const roles = cat.roles.map((r) => [r.id, r.name, r.from]);
    const where = type === "do" ? [el("span", {}, owner === wf.start ? "On the way in" : `On the way "${edgeName(owner)}"`)]
      : [el("span", {}, "Work in"), loz(owner)];
    put(F.name("Title", s, "title", { placeholder: "Name the work" }),
      type === "work" ? [F.choice("What kind", "kind", s.kind || "task", Object.entries(KINDS).map(([v, [words, icon]]) => [v, [setIcon(icon), words]]), (v) => {
        s.kind = v;
        if (s.kind === "automation" && !s.action && !s.block) { s.action = "message.send"; s.params = {}; }
        changed(true);
      }), hint((KINDS[kind] || ["", "", ""])[2] + ". A state is worked by people (tasks, decisions) or automated (automations, waits), never both.")] : null);
    const who = kind === "task" || kind === "gate" ? whoFields(s, kind, roles) : null, due = who ? dueFields(s, roles) : null;
    const asked = kind === "task" && type === "work" ? screenAsked(s) : null;
    const blk = s.block && (cat.blocks || {})[s.block];
    if (kind !== "gate" && kind !== "wait" && blocksFor(kind).length) {
      put(el("label", {}, "Use a block",
        el("select", { onchange: (ev) => chooseBlock(s, kind, ev.target.value) },
          el("option", { value: "" }, kind === "task" ? "no: write the task here" : "no: use an action"),
          blocksFor(kind).map((b) => el("option", { value: b.id, "data-from": b.from || null, selected: s.block === b.id ? "selected" : null },
            `${b.title} (${b.runtime === "prompt" ? "agent prompt" : b.runtime === "python" ? "Python" : "engine"})` + (b.from ? ` (from ${b.from})` : "")))),
        el("small", {}, kind === "task" ? "An agent with the block in its profile carries it out."
          : "A Python or engine block: deterministic, approved and signed.")));
    }
    if (blk) put(paramsEditor(s, blk));
    if (who) put(who.main, due.main);
    if (kind === "wait") {
      put(el("fieldset", {}, el("legend", {}, "What it waits for"),
        el("small", { class: "muted" }, "Fill in one of the first three."),
        text("Until this holds", s, "until", { says: true, help: "Checked whenever a record changes, and by the clock." }),
        text("Or for", s, "for", { help: "30m, 4h, 3d or 1w." }),
        text("Or until", s, "at", { help: "A date or time from the run, plus or minus a duration." }),
        text("Give up after", s, "timeout", { help: "With Until only: it then ends as timed out." })));
    }
    if (kind === "gate") {
      const outs = outOf(owner.id);
      put(el("fieldset", {}, el("legend", {}, "Decision and signature"),
        el("p", { class: "muted" }, outs.length > 1 ? "Its choices are the ways out of this state: " + outs.map(edgeName).join(", ") + "."
          : "A decision chooses between ways out: give this state more than one."),
        text("Meaning of the signature", s, "meaning", { placeholder: "I have reviewed this and I am responsible for it" }),
        select("Who may decide", s, "signer", [["person", "a person only, who signs"], ["any", "a person, or an agent within criteria (an agent attests, never signs)"]], { rebuild: true }),
        s.signer === "any" ? text("Agents may decide only when", s, "agent_criteria", { placeholder: "e.g. code.amount <= 80", says: true }) : null));
    }
    if (kind === "task" && blk) {
      put(el("fieldset", {}, el("legend", {}, "Instructions"),
        el("small", { class: "muted" }, "The block's prompt is the agent's instructions; a person who takes the work sees it too."),
        select("Review the draft of", s, "review_of", others.map((o) => [o.id, stepTitle(o)]), { blank: "nothing", help: "The person sees that work's answer, filled in." })));
    } else if (kind === "task") {
      put(el("fieldset", {}, el("legend", {}, "Instructions"),
        text("Shown to whoever does it", s, "instructions", { area: true, rows: 3 }),
        select("Review the draft of", s, "review_of", others.map((o) => [o.id, stepTitle(o)]), { blank: "nothing", help: "The person sees that work's answer, filled in." })));
      const sk = s.skill && cat.skills[s.skill];
      put(formPick(s));
      put(fieldsEditor(s, "fields", "What it produces",
        !sk ? "" : sk.output.length ? `Leave empty to use the skill's fields: ${sk.output.join(", ")}.`
          : owner && outOf(owner.id).length === 1 ? "Leave empty: for an agent, taking the way out is its whole answer." : "Leave empty."));
    }
    if (asked) put(asked.main);
    let single = null;
    if (kind === "task" || kind === "gate") {
      const ctxOpts = mayRead(s, kind);
      put(el("fieldset", {}, el("legend", {}, "What it reads"),
        readsBox(s, ctxOpts, kind === "task" && !blk),
        kind === "task" && s.as === "workflow" ? el("small", { class: "muted", "data-k": "as" }, "An agent is given this as the workflow reads it, "
          + `including what it may not open itself: ${(s.tells_agent || []).join(", ") || "nothing is named"}. Changed in the JSON.`) : null));
      single = csv("Single fields", { get v() { return (s.context || []).filter((c) => !ctxOpts.some(([v]) => v === c)); },
        set v(x) { s.context = (s.context || []).filter((c) => ctxOpts.some(([v]) => v === c)).concat(x); } }, "v",
        { placeholder: "e.g. edit.reference_codes" });
    } else if (kind === "automation" && !blk) {
      put(actionForm(s));
    }
    if (type === "do") {
      const earlier = owner.do.slice(0, owner.do.indexOf(s));
      const byHand = owner !== wf.start && (owner.by_hand || ((wf.state.find((x) => x.id === owner.from) || {}).work || []).length === 0);
      put(el("fieldset", {}, el("legend", {}, "Where the record goes"),
        el("small", { class: "muted" }, byHand ? "After the record has moved" : "Before the record moves"),
        owner === wf.start ? null : select("Sends the record instead to", s, "to", stateOptions(), { blank: "nowhere else: it goes where the way goes", rebuild: true,
          help: "Only when its condition holds: give it Only when as well." }),
        select("If it fails, the record goes to", s, "on_fail", stateOptions(), { blank: "nowhere: it waits, and the organization is told", rebuild: true }),
        owner === wf.start || s.on_fail || s.to ? null : el("label", { class: "radio" }, el("input", { type: "checkbox", checked: !!s.refuses,
          onchange: (ev) => { if (ev.target.checked) s.refuses = true; else delete s.refuses; changed(true); } }),
          "If it fails, refuse the answer and leave the work open"),
        s.run_anyway
          ? checks("Also waits for", s, "after", earlier.map((o) => [o.id, stepTitle(o)]), { none: "no earlier automation on this way",
              help: "It already waits for an earlier one whose answers it reads." })
          : el("label", {}, "Also waits for", el("div", { class: "checks" }, earlier.length ? earlier.map((o) => el("label", {},
              el("input", { type: "checkbox", checked: true, disabled: true }), stepTitle(o))) : el("span", { class: "muted" }, "no earlier automation on this way")),
              el("small", {}, "If an earlier one fails, this does not run and the record stays.")),
        earlier.length ? el("label", { class: "radio" }, el("input", { type: "checkbox", checked: !!s.run_anyway,
          onchange: (ev) => { if (ev.target.checked) s.run_anyway = true; else delete s.run_anyway; changed(true); } }),
          "Run anyway when an earlier automation fails") : null));
    }
    if (kind === "task" || kind === "gate") {
      const skills = Object.values(cat.skills).map((k) => ({ title: k.title, about: k.id, from: k.from, find: k.id, reach: [{ value: k.id, words: k.title }] }))
        .sort((a, b) => a.title.localeCompare(b.title));
      put(el("fieldset", {}, el("legend", {}, "Who may do it"),
        select("Risk", s, "risk", [["low", "low: an agent's work goes ahead"], ["medium", "medium: goes ahead, the owner is told"],
          ["high", "high: held until the owner approves"]], {}),
        blk ? null : pickBox({ label: "Agent skill", k: "skill", hint: () => (s.skill ? "Search for another skill" : "None: people only. Search skills"),
          help: "An agent takes the work only with a skill it has.", options: () => skills,
          chosen: () => (s.skill ? [{ value: s.skill, words: (cat.skills[s.skill] || { title: s.skill }).title }] : []),
          add: (way) => { s.skill = way.value; changed(false); }, drop: () => { s.skill = undefined; changed(false); } }),
        s.from_their_chat || (kind === "task" && /^\{\{\s*(run\.)?record\.meta\.assignee\s*\}\}$/.test(s.assign_to || ""))
          ? bool("Whoever has the record may do it from their own chat too", s, "from_their_chat", { rebuild: false }) : null,
        throughNote(s.save), workGates(s, kind)));
    }
    const odd = !!who && (who.open || due.open || (!!asked && asked.open));
    put(F.more(!!s.when || odd || !!s.unread || !!s.as || !!(single && single.querySelector("input").value),
      text("Only when", s, "when", { placeholder: "e.g. check.band in ['critical']", says: true,
        help: type === "do" ? "It runs on this way only when this holds." : "Skipped when this does not hold." }),
      who ? [who.more, due.more] : null, asked ? asked.more : null, single, afterAgent(s, type, owner),
      text("Id", s, "id", { onchange: (v) => renameStep(s, v), help: "Later work reads its answers by it." })));
    return { title: (type === "do" ? "Automation " : "Work ") + stepTitle(s), where,
      remove: { label: type === "do" ? "Remove automation" : "Remove work", run: () => removeIn(entry) } };
  }
  function notRead(name) {  // a start field was removed: no work reads it any more
    if (!name || (wf.input || []).some((f) => f.name === name)) return;
    const was = "input." + name;
    for (const s of allSteps()) if (Array.isArray(s.context)) s.context = s.context.filter((c) => c !== was && !c.startsWith(was + "."));
  }
  function deadlineOf() {  // [deadline] only once something is in it
    const get = (k) => (wf.deadline || {})[k];
    const set = (k, v) => { wf.deadline = Object.assign({}, wf.deadline, { [k]: v || undefined });
      if (!wf.deadline.within && !wf.deadline.escalate_to) delete wf.deadline; };
    return { get within() { return get("within"); }, set within(v) { set("within", v); },
      get escalate_to() { return get("escalate_to"); }, set escalate_to(v) { set("escalate_to", v); } };
  }
  function checkPick(label, from, k, help) {  // an action that may check a start: one that reads a record only where the workflow is about one of its types
    const offered = (cat.checks || []).filter((a) => a.types === null || a.types.includes(wf.record)).map((a) => [a.id, a.title]);
    const now = from[k];
    if (now && !offered.some(([v]) => v === now)) offered.push([now, now]);  // what it names is kept and shown
    return offered.length ? select(label, from, k, offered, { blank: "no action", help }) : null;
  }
  function workflowPanel() {
    const roles = cat.roles.map((r) => [r.id, r.name, r.from]), within = duration("Done within", deadlineOf(), "within");
    put(F.name("Title", wf, "title", { placeholder: "Name the workflow" }),
      text("What it is for", wf, "summary", { area: true, rows: 3 }),
      select("What it is about", wf, "record", aboutOptions(), { blank: "nothing in particular", after: followType, rebuild: true }), fromItsStates(),
      F.section("Deadline", null, within.box, select("Then tell", deadlineOf(), "escalate_to", roles, { blank: "the organization's escalation group" })),
      F.more(within.open, text("Done within, as written", deadlineOf(), "within", { help: "A run still open after this is flagged, once." }),
        text("Id", wf, "id", { help: boot.locked_id ? "Changing the id makes a new workflow." : "Lower-case letters, digits and dashes." })));
    return { title: "Workflow settings", where: el("span", {}, "Workflow settings") };
  }

  // ---- tabs, toolbar, keys, submit
  addB.addEventListener("click", () => { if (wf) addState(); });
  settingsB.addEventListener("click", () => { if (wf) openAt([{ type: "workflow" }]); });
  undoB.addEventListener("click", () => step(-1));
  redoB.addEventListener("click", () => step(1));
  root.addEventListener("focusout", () => { typing = null; });  // typing in one box is one step; coming back is another
  document.addEventListener("keydown", (ev) => {  // Delete, Backspace and undo: never while typing, where they are the box's own
    const on = ev.target;
    if (ev.defaultPrevented || tab !== "visual" || !wf || ev.altKey || isTyping(on) || document.querySelector("dialog[open]")) return;
    const mod = ev.ctrlKey || ev.metaKey;
    if (mod && ev.key.toLowerCase() === "z") { ev.preventDefault(); step(ev.shiftKey ? 1 : -1); }
    else if (!mod && (ev.key === "Delete" || ev.key === "Backspace") && !on.matches("select, input")
      && (on === document.body || root.contains(on))) { ev.preventDefault(); removeSelected(); }
  });
  const tabs = [...root.querySelectorAll(".ed-tabs button[data-tab]")];
  const panels = { visual: root.querySelector("#wf-visual"), toml: root.querySelector("#wf-text") };
  const tabList = root.querySelector(".ed-tabs");
  if (tabList) tabList.setAttribute("role", "tablist");
  tabs.forEach((b) => {
    const p = panels[b.dataset.tab];
    b.setAttribute("role", "tab");
    if (!b.id) b.id = "wf-tab-" + b.dataset.tab;
    if (p) { b.setAttribute("aria-controls", p.id); p.setAttribute("role", "tabpanel"); p.setAttribute("aria-labelledby", b.id); }
  });
  function syncTabs() {
    tabs.forEach((x) => {
      const on = x.dataset.tab === tab;
      x.classList.toggle("on", on);
      x.setAttribute("aria-selected", on ? "true" : "false");
      x.tabIndex = on ? 0 : -1;
    });
    panels.visual.hidden = tab !== "visual";
    panels.toml.hidden = tab !== "toml";
  }
  let written = null;  // the text as the diagram was last written out
  tabs.forEach((b) => b.addEventListener("click", async () => {
    if (b.dataset.tab === tab) return;
    if (b.dataset.tab === "toml") {  // the hub writes the text from the diagram
      const res = await check(true);
      if (!res || typeof res.source !== "string") { say("The text could not be written."); return; }
      tomlBox.value = res.source; written = tomlBox.value; tab = "toml"; say("");
    } else if (wf && tomlBox.value === written) {  // nothing was changed there: the diagram is as it was left
      tab = "visual"; say(""); schedule();
    } else {
      const res = await check(true);
      if (!res || !res.data) { say("Fix the text before going back to the diagram."); syncTabs(); return; }
      if (res.old) {
        say("This is written in the old form, as a list of steps. The diagram edits states and ways out only, "
          + "and does not convert it: keep editing it as text.");
        syncTabs(); return;
      }
      const had = !!wf;
      wf = norm(res.data); sel = null; tab = "visual"; toast.hide();
      const old = document.getElementById("wf-old"); if (old) old.hidden = true;
      say(""); syncTabs();
      if (graph) { graph.destroy(); graph = null; }  // the text may say something else altogether: a fresh view of it
      showGraph();
      if (had) record(); else restart();  // a changed text is one step, like any other
    }
    syncTabs();
    if (lastShown) showProblems(...lastShown);  // buttons in the diagram, plain words beside the text
  }));
  if (tabList) tabList.addEventListener("keydown", (ev) => {
    const i = tabs.indexOf(document.activeElement);
    if (i < 0) return;
    const n = { ArrowRight: (i + 1) % tabs.length, ArrowLeft: (i - 1 + tabs.length) % tabs.length, Home: 0, End: tabs.length - 1 }[ev.key];
    if (n === undefined) return;
    ev.preventDefault();
    tabs.forEach((x, j) => (x.tabIndex = j === n ? 0 : -1));
    tabs[n].focus();
    tabs[n].click();  // tabs activate when they get focus
  });
  syncTabs();
  tomlBox.addEventListener("input", () => { dirty = true; say(""); schedule(); });
  form.addEventListener("submit", () => {  // the text tab sends its text; the diagram sends its model, which the hub writes out
    if (tab === "toml" || !wf) { sourceIn.value = tomlBox.value; modelIn.value = ""; }
    else { sourceIn.value = ""; modelIn.value = JSON.stringify(wf); }
    if (form.elements.made) {
      let id = wf && wf.id;
      if (sourceIn.value) { try { id = JSON.parse(sourceIn.value).id; } catch (e) { id = null; } }
      form.elements.made.value = madeIds.get(id) || "";
    }
    dirty = false;
  });
  if (wf && !(boot.problems || []).length) followType();  // the organization's main record type may have states
  showGraph(); restart();
  if (boot.problems && boot.problems.length) {
    showProblems(boot.problems, null, boot.places, boot.unnamed, boot.warnings);
    lastSent = JSON.stringify(tab === "toml" || !wf ? { source: tomlBox.value } : { model: wf });
  } else check();
}

// Where the page goes once something posted from it was done (``go``: the server's X-Redirect). The page the person is
// on already is drawn again as they left it, how far down it they are included; after a move, on the tab they had open too.
// Another page opens at its top, unless it is one of its tabs that was made: that is what they want to see.
const MOVES = /[/](?:move|complete|decide)$/;
function onward(go, moved) {
  const to = new URL(NovaPfx.url(go), location.href);
  if (to.pathname === location.pathname && (to.search === location.search || (moved && !to.search))) { location.reload(); return; }
  if (to.hash !== "#tabs") to.hash = "";
  NovaPfx.go(to.href);
}
// A move that asks for nothing (a form marked data-quick, a button of a record's workflow strip) is made on the press, from
// where the person is. Why the server refused it comes in the dialog over the page, with what it asks for when it asks for
// something after all. Without the script the form posts as any other.
function quickMoves(modal) {
  document.addEventListener("submit", async (ev) => {
    const f = ev.target;
    if (!(f instanceof HTMLFormElement) || !f.hasAttribute("data-quick") || ev.defaultPrevented) return;
    ev.preventDefault();
    f.dataset.posted = "1";  // busy until the answer is here
    let res, text;
    try {
      res = await fetch(f.action, { method: "POST", body: new URLSearchParams(new FormData(f)), credentials: "same-origin",
        headers: { "X-Modal": "1" } });
      text = await res.text();
    } catch (e) { f.submit(); return; }  // no answer from here: the plain form says what happened
    const go = res.headers.get("X-Redirect");
    if (go) { onward(go, true); return; }
    freeForm(f);
    const got = modal.extract(text);
    modal.show(got.html || "<p>That did not work.</p>", got.title, true, true);
  });
}

// A record's "…" menu closes on Escape (back on its button), on a press outside it, and when what it opens is a dialog: the
// button then has the focus, so that closing the dialog comes back to it.
function recordMenu() {
  document.querySelectorAll("details.rec-menu").forEach((menu) => {
    const button = menu.querySelector("summary");
    const shut = () => { menu.open = false; button.focus(); };
    menu.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && menu.open) { ev.preventDefault(); shut(); } });
    document.addEventListener("click", (ev) => {
      if (!menu.open) return;
      if (!menu.contains(ev.target)) menu.open = false;
      else if (ev.target.closest("a[data-modal]")) shut();
    }, true);
  });
}

// A form in a dialog over the page, like Create in an issue tracker: a link marked data-modal loads its page and
// shows that page's [data-modal-body] (or its main form) in a <dialog>. Sending stays in the dialog: a refusal is
// shown there with what was typed kept; success goes where the server sends it. Without the script, links are pages.
// A form in parts (a screen with tabs): one part at a time, its tabs on top, Next to move on. Without the script every
// part shows, one under the other, and the tabs are links to them.
function formTabs(root) {
  root.querySelectorAll("nav.form-tabs").forEach((nav) => {
    if (nav.dataset.ready) return;
    nav.dataset.ready = "1";
    const links = [...nav.querySelectorAll("a[href^='#']")];
    const panels = links.map((a) => root.querySelector(a.getAttribute("href")));
    if (panels.some((p) => !p)) return;
    nav.setAttribute("role", "tablist");
    const form = nav.closest("form");
    form?.classList.add("tabbed");
    // the form's own button shows once its last part has been seen (Next leads there); a refused form shows it at once
    const submit = form ? [...form.querySelectorAll("button")].find((b) => b.type === "submit" && !b.closest("fieldset.tabpanel")) : null;
    const bar = submit && submit.parentElement !== form ? submit.parentElement : null, nexts = [];
    const refused = !!(form && (form.parentElement || form).querySelector("[role=alert]"));
    const seen = new Set();
    function pick(i, focus) {
      seen.add(i);
      links.forEach((a, j) => {
        const on = i === j;
        a.setAttribute("aria-selected", on ? "true" : "false");
        a.tabIndex = on ? 0 : -1;
        panels[j].hidden = !on;
      });
      nexts.forEach((b, j) => { b.hidden = j !== i; });
      if (submit) submit.hidden = !(refused || seen.has(links.length - 1) || seen.size === links.length);
      if (focus) links[i].focus();
    }
    links.forEach((a, i) => {
      a.setAttribute("role", "tab");
      a.removeAttribute("aria-current");
      a.id = a.id || panels[i].id + "-tab";
      a.setAttribute("aria-controls", panels[i].id);
      panels[i].setAttribute("role", "tabpanel");
      panels[i].setAttribute("aria-labelledby", a.id);
      panels[i].tabIndex = -1;
      a.addEventListener("click", (ev) => { ev.preventDefault(); pick(i); });
      if (i < links.length - 1) {
        const next = document.createElement("button");
        next.type = "button";
        next.className = "secondary tab-next";
        next.textContent = "Next: " + links[i + 1].textContent;
        next.addEventListener("click", () => { pick(i + 1); const f = panels[i + 1].querySelector("input:not([type=hidden]), select, textarea"); if (f) f.focus(); });
        if (bar) { next.hidden = true; nexts[i] = next; bar.insertBefore(next, bar.firstChild); }  // on the form's own row, with Save and Cancel
        else panels[i].appendChild(next);
      }
    });
    nav.addEventListener("keydown", (ev) => {
      const i = links.indexOf(document.activeElement);
      if (i < 0) return;
      if (ev.key === " " || ev.key === "Spacebar") { ev.preventDefault(); pick(i, true); return; }
      const n = { ArrowRight: (i + 1) % links.length, ArrowLeft: (i - 1 + links.length) % links.length, Home: 0, End: links.length - 1 }[ev.key];
      if (n === undefined) return;
      ev.preventDefault(); pick(n, true);
    });
    // a required field left empty on a hidden part: show the part of the first such field (once per submit), so the
    // browser can point at it
    let handled = false;
    if (form) form.addEventListener("invalid", (ev) => {
      if (handled) return;
      handled = true;
      setTimeout(() => { handled = false; }, 0);
      const i = panels.findIndex((p) => p.contains(ev.target));
      if (i >= 0 && panels[i].hidden) pick(i);
    }, true);
    // after a refusal: the part holding the field the server marked, or the first field that is not right
    const marked = panels.findIndex((p) => p.querySelector("[aria-invalid=true]"));
    const invalid = refused ? panels.findIndex((p) => [...p.querySelectorAll("input, select, textarea")].some((c) => c.willValidate && !c.checkValidity())) : -1;
    const hashed = panels.findIndex((p) => "#" + p.id === location.hash);
    pick(marked >= 0 ? marked : invalid >= 0 ? invalid : hashed >= 0 ? hashed : 0);
  });
}

// A field only some kinds need (a member's sponsor: agents and services): shown, and asked for, only for those kinds.
// Without the script it is always shown, with its hint.
function slotPickers(root) {  // a day and a person narrow the times offered; the slot is the only value sent
  root.querySelectorAll("[data-slots]").forEach((box) => {
    if (box.dataset.ready) return;
    box.dataset.ready = "1";
    const day = box.querySelector("[data-slot-day]"), who = box.querySelector("[data-slot-with]");
    const time = box.querySelector("[data-slot-time]");
    const sync = () => {
      time.querySelectorAll("optgroup").forEach((g) => {
        let any = false;
        g.querySelectorAll("option").forEach((o) => {
          const on = (!day.value || o.dataset.day === day.value) && (!who.value || o.dataset.with === who.value);
          o.hidden = o.disabled = !on;
          if (on) any = true;
        });
        g.hidden = !any;
      });
      const cur = time.selectedOptions[0];
      if (cur && cur.disabled) time.value = "";
    };
    day.addEventListener("change", sync);
    who.addEventListener("change", sync);
    sync();
  });
}
// A form's rows ([data-grid]; its rows are what [data-grid-rows] holds): the ones there are and no more. The one the page drew to be
// filled in without this script (data-grid-new: the place it is named for) is taken out and is what "Add a row" adds, its cells named
// for a place no other row has. Each row is taken out with its own button. data-max: the most it holds.
function grids(root) {
  root.querySelectorAll("[data-grid]").forEach((box) => {
    if (box.dataset.ready) return;
    const add = box.querySelector("[data-grid-add]"), body = box.querySelector("[data-grid-rows]");
    const kept = body && body.querySelector(":scope > template");   // one that is full has it out of the form
    const made = kept ? kept.content.querySelector("[data-grid-new]") : body && body.querySelector(":scope > [data-grid-new]");
    if (!add || !made) return;
    box.dataset.ready = "1";
    (kept || made).remove();
    const table = body.closest("table"), head = table && table.querySelector("thead tr"), first = Number(made.dataset.gridNew), most = Number(box.dataset.max || 1000);
    const at = new RegExp("^(.*[.-])" + first + "(?=[.-]|$)");   // the last number in a name is the row's
    let next = first;
    delete made.dataset.gridNew;
    const full = el("small", { class: "help" }, "At most " + most + (most === 1 ? " row." : " rows."));
    add.after(full);
    add.hidden = false;
    if (head) head.append(el("th", { scope: "col" }, el("span", { class: "visually-hidden" }, "Remove")));
    const off = () => el("button", { type: "button", class: "btn subtle", "data-grid-remove": "", "aria-label": "Remove row 1" }, "Remove");
    const out = (row) => row.append(table ? el("td", {}, off()) : off());
    const say = () => {   // the rows are counted as they are seen, whatever place their cells are named for
      [...body.children].forEach((r, i) => r.querySelectorAll("[aria-label]").forEach((c) =>
        c.setAttribute("aria-label", c.getAttribute("aria-label").replace(/row \d+$/, "row " + (i + 1)))));
      box.classList.toggle("none", !body.children.length);
      add.disabled = body.children.length >= most;
      full.hidden = !add.disabled;
    };
    [...body.children].forEach(out);
    say();
    body.addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-grid-remove]");
      if (!b) return;
      const row = b.closest("[data-grid-rows] > *"), near = row.nextElementSibling || row.previousElementSibling;
      row.remove();
      say();
      (near ? near.querySelector("[data-grid-remove]") : add).focus();
      const sent = box.querySelector("input[type=hidden]");   // a row taken out is a change to the form as a word typed is
      if (sent) sent.dispatchEvent(new Event("change", { bubbles: true }));
    });
    add.addEventListener("click", () => {
      if (body.children.length >= most) return;
      const row = made.cloneNode(true), n = next++;
      row.querySelectorAll("[name]").forEach((c) => { c.name = c.name.replace(at, "$1" + n); });
      out(row);
      body.append(row);
      say();
      pickers(row);
      const cell = row.querySelector("input:not([type=hidden]), select, textarea");
      if (cell) cell.focus();
    });
  });
}
function kindFields(root) {
  root.querySelectorAll("[data-kinds]").forEach((box) => {
    const form = box.closest("form");
    const kinds_ = form && form.querySelectorAll("[name=kind]");
    const kind = kinds_ && kinds_.length ? { get value() {
      const on = [...kinds_].find((k) => k.type !== "radio" || k.checked); return on ? on.value : ""; } } : null;
    if (!kind || box.dataset.ready) return;
    box.dataset.ready = "1";
    const kinds = box.dataset.kinds.split(/\s+/);
    const ctl = box.querySelector("select, input, textarea");
    const hint = box.querySelector(".kind-hint"), mark = box.querySelector(".req");
    const sync = () => {
      const on = kinds.includes(kind.value);
      box.hidden = !on;
      if (ctl) { ctl.required = on && !!mark; ctl.disabled = !on; }   // asked for only where the page marks it so
      if (hint) hint.hidden = true;
      if (mark) mark.hidden = !on;
    };
    kinds_.forEach((k) => k.addEventListener("change", sync));
    sync();
  });
  // a group for agents only is not offered while the member being added is a person, nor one for people only to an agent
  root.querySelectorAll("form").forEach((form) => {
    const only = form.querySelectorAll("[data-agents-only], [data-people-only]");
    const kinds_ = form.querySelectorAll("[name=kind]");
    if (!only.length || !kinds_.length || form.dataset.agentsOnlyReady) return;
    form.dataset.agentsOnlyReady = "1";
    const sync = () => {
      const on = [...kinds_].find((k) => k.type !== "radio" || k.checked);
      const person = !on || on.value === "person";
      only.forEach((l) => {
        const off = l.hasAttribute("data-agents-only") ? person : !person;
        l.hidden = off; const c = l.querySelector("input"); if (c) { c.disabled = off; if (off) c.checked = false; }
      });
    };
    kinds_.forEach((k) => k.addEventListener("change", sync));
    sync();
  });
}

function formModal() {
  let dlg = null, dirty = false, busy = false, downOnBackdrop = false;
  const DISCARD = "Discard what you typed?";
  let base = null;  // the form's values as first shown, to tell typing from a refusal's re-render
  function snapshot(root) {  // every field as FormData would send it, in document order, across the dialog's forms
    const out = [];
    root.querySelectorAll("form").forEach((f, i) => new FormData(f).forEach((v, k) => { if (typeof v === "string") out.push([i, k, v]); }));
    return JSON.stringify(out);
  }
  let stayed = false;  // the dialog shows a reply that stays (advice for the caller): the page reloads after it
  function close() {
    if (dlg) { dropGraphs(dlg); dlg.close(); dlg.remove(); dlg = null; } dirty = false; base = null; back = "";
    if (stayed) { stayed = false; location.reload(); }
  }
  // A dialog closed natively (Esc, the backdrop, dialog.close()) stays in `dlg` until its asynchronous "close" event.
  // Put it away now when something needs the slot first (a link clicked in that gap), so it is never reused while
  // closed. Returns true when it reloaded the page (a reply that stayed), which is what the late event would have done.
  function putAwayIfClosed() {
    if (!dlg || dlg.open) return false;
    dropGraphs(dlg); dlg.remove(); dlg = null; dirty = false; base = null; back = "";
    if (stayed) { stayed = false; location.reload(); return true; }
    return false;
  }
  function keep() {  // a screen that was asked for (data-keep) keeps what was typed as it closes: nothing to confirm, nothing lost
    const f = dlg && dlg.querySelector("form[data-keep]");
    if (!f) return false;
    f.dispatchEvent(new Event("modal-submit"));
    fetch(f.dataset.keep, { method: "POST", body: new URLSearchParams(new FormData(f)), credentials: "same-origin", keepalive: true, headers: { "X-Modal": "1" } })
      .catch(() => {});
    dirty = false;
    return true;
  }
  function mayLeave() { return !dirty || keep() || confirm(DISCARD); }
  function tryClose() { if (mayLeave()) close(); }
  function frame(title) {
    putAwayIfClosed();
    if (dlg) return;
    const mine = dlg = document.createElement("dialog");
    dlg.className = "form-modal";
    dlg.setAttribute("aria-labelledby", "fm-title");
    dlg.innerHTML = '<div class="fm-head"><h2 id="fm-title"></h2><button type="button" class="fm-close" aria-label="Close" title="Close (Esc)">×</button></div><div class="fm-body"></div>';
    dlg.querySelector(".fm-close").addEventListener("click", tryClose);
    dlg.addEventListener("cancel", (ev) => { if (!mayLeave()) ev.preventDefault(); else dirty = false; });
    dlg.addEventListener("close", () => {  // Esc or the backdrop: a reply that stayed still reloads the page
      // the event is asynchronous: close() or putAwayIfClosed() has already put this dialog away, and another may be
      // open by now (opened right after this one was closed): it is not that one's to close
      if (dlg !== mine) return;
      putAwayIfClosed();
    });
    // the backdrop closes it only when the press began there too (not a text selection that ended outside)
    dlg.addEventListener("mousedown", (ev) => { downOnBackdrop = ev.target === dlg; });
    dlg.addEventListener("click", (ev) => { if (ev.target === dlg && downOnBackdrop) tryClose(); downOnBackdrop = false; });
    const body = dlg.querySelector(".fm-body");
    body.addEventListener("input", () => { dirty = true; });
    body.addEventListener("change", () => { dirty = true; });
    document.body.appendChild(dlg);
    dlg.querySelector("#fm-title").textContent = title || "";
    dlg.showModal();
  }
  function show(html, title, refused, clean) {
    frame(title);
    dlg.querySelector("#fm-title").textContent = title;
    const body = dlg.querySelector(".fm-body");
    dropGraphs(body);
    body.innerHTML = html;
    dlg.classList.toggle("wide", !!body.querySelector("[data-wide]"));  // a broad map or a table's grid: room for it
    graphs(body);  // after the width is set: the graph measures the box it is drawn in
    // The base is what the form held when the dialog was first shown. A refusal re-renders the form holding what was
    // typed, so it is dirty only when its values now differ from that base (a refusal alone is not a change).
    const now = snapshot(body);
    if (!refused || clean || base === null) { base = now; dirty = false; }
    else dirty = now !== "[]" && now !== base;
    body.querySelectorAll("textarea.markdown[id]").forEach(mdEditor);
    formTabs(body);
    kindFields(body);
    slotPickers(body);
    pickLists(body);
    grids(body);
    drawn.forEach((f) => f(body));
    pickers(body);
    body.querySelectorAll("[data-modal-close]").forEach((a) => a.addEventListener("click", (ev) => { ev.preventDefault(); close(); }));
    body.querySelectorAll("[data-modal-keep]").forEach((b) => b.addEventListener("click", (ev) => { ev.preventDefault(); tryClose(); }));
    if (back) body.querySelectorAll("form[method=post]").forEach((f) => {  // opened from a board: back to it after
      if (!f.querySelector("input[name=_back]")) f.appendChild(el("input", { type: "hidden", name: "_back", value: back }));
    });
    body.querySelectorAll("form").forEach((f) => f.addEventListener("submit", (ev) => send(ev, f)));
    const alert = refused && body.querySelector("[role=alert]");
    if (alert) { alert.tabIndex = -1; alert.focus(); return; }
    const answer = body.querySelector("[data-read-first]");  // an answer to what was just asked: read before the form under it
    if (answer) { answer.focus(); return; }
    let first = body.querySelector("input:not([type=hidden]):not([disabled]), select, textarea, [contenteditable=true], a[data-modal]");
    // a form that asks for nothing: its own button, not the way back beside it
    if (first && first.matches("a[data-modal]")) first = (first.closest("form") && first.closest("form").querySelector("button.primary")) || first;
    if (first) first.focus();
  }
  function extract(text) {
    const doc = new DOMParser().parseFromString(text, "text/html");
    const part = doc.querySelector("main [data-modal-body]") || doc.querySelector("main form") || doc.querySelector("main");
    const h1 = doc.querySelector("main h1");
    return { html: part ? part.innerHTML : "", title: h1 ? h1.textContent.trim() : document.title };
  }
  let back = "";
  async function open(href, words, from) {
    if (busy) return;  // a second click while the first loads does nothing
    if (putAwayIfClosed()) return;  // the page is reloading
    busy = true;
    if (!dlg) back = from || "";
    try {
      show('<p role="status">Loading…</p>', dlg ? dlg.querySelector("#fm-title").textContent : words);
      const res = await fetch(href, { credentials: "same-origin", headers: { "X-Modal": "1" } });
      if (res.redirected && !res.url.includes(new URL(NovaPfx.url(href), location.href).pathname)) { NovaPfx.go(res.url); return; }
      const got = extract(await res.text());
      if (dlg && dlg.open) show(got.html, got.title);  // closed while it loaded (Esc): not shown again
    } catch (e) { NovaPfx.go(href); }
    finally { busy = false; }
  }
  async function send(ev, f) {
    if (ev.defaultPrevented) return;  // another check (the text editor's required field) stopped it
    if (f.method.toLowerCase() === "get") {  // a step that asks first (which owner?): the next step, in the dialog
      ev.preventDefault();
      const u = new URL(f.action, location.href);
      new FormData(f).forEach((v, k) => u.searchParams.append(k, v));
      dirty = false; open(u.pathname + u.search, ""); return;
    }
    if (f.method.toLowerCase() !== "post" || f.querySelector("input[type=file]")) return;  // files: an ordinary post
    ev.preventDefault();
    f.dataset.posted = "1";  // sent from here: the form stays busy until its answer replaces it
    f.dispatchEvent(new Event("modal-submit"));
    const btn = f.querySelector("button:not([type=button])");
    if (btn) btn.disabled = true;
    try {
      const data = new URLSearchParams(new FormData(f, ev.submitter || undefined));
      const res = await fetch(f.action, { method: "POST", body: data, credentials: "same-origin", headers: { "X-Modal": "1" } });
      const go = res.headers && res.headers.get("X-Redirect");  // done: where to go next, not sent there (the page is drawn once, by the browser)
      if (res.ok && go) { dirty = false; onward(go, MOVES.test(new URL(f.action, location.href).pathname)); return; }
      if (res.ok && res.redirected) { dirty = false; NovaPfx.go(res.url); return; }
      const text = await res.text();
      if (res.ok && ev.submitter && ev.submitter.name === "_redraw") {  // the form again, for what was just chosen in it
        const again = extract(text);
        show(again.html, again.title, true);
        const chosen = dlg && dlg.querySelector("select[data-redraws]");
        if (chosen) chosen.focus();
        return;
      }
      if (res.ok && text.indexOf("data-modal-stay") >= 0) {  // what to tell the caller now: shown, not reloaded away
        const said = extract(text);
        show(said.html, said.title, false, true); stayed = true;
        const advice = dlg && dlg.querySelector(".fm-body [role=alert]");  // read first by a screen reader
        if (advice) { advice.tabIndex = -1; advice.focus(); }
        return;
      }
      if (res.ok) { dirty = false; location.reload(); return; }
      const got = extract(text);
      show(got.html || "<p>That did not work.</p>", dlg ? dlg.querySelector("#fm-title").textContent : got.title, true);
    } catch (e) {
      if (btn) btn.disabled = false;
      freeForm(f);
      f.submit();
    }
  }
  document.addEventListener("click", (ev) => {
    const a = ev.target.closest && ev.target.closest("a[data-modal]");
    if (!a || ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.button !== 0) return;
    if (!window.HTMLDialogElement) return;
    ev.preventDefault();
    if (busy) return;
    if (dlg && dlg.contains(a) && !mayLeave()) return;  // Back, from a form with something typed
    open(a.getAttribute("href"), a.textContent.trim());
  });
  // what an automation showed whoever is looking (data-open-now, a line the server put at the top of the page) opens by itself
  function openNow(root) {
    const a = root.querySelector("main a[data-open-now]");
    if (a && window.HTMLDialogElement && !(dlg && dlg.open)) open(a.getAttribute("href"), a.textContent.trim(), NovaPfx.here());
  }
  return { open, show, extract, openNow };
}

// A board whose cards move between columns. Each movable card says where it may go (data-moves: a column, and
// whether the move is made at once or asks first on its screen). While a card is dragged, the columns it may go to
// are outlined and the others fade. A drop posts the card's own Move to… form (the same form that works without the
// script, and from the keyboard); the card waits in the new column, marked as moving, until the server accepts the
// move, and the board is then redrawn from the server. A refusal puts the card back and says why in the dialog. A
// move that asks for fields or a comment opens its screen in the dialog instead. Mouse: native drag and drop; touch
// and pen: press and hold, then drag.
const ASKS = /[/](?:move|answer|decide|delete)$/;  // the dialogs a move opens when it asks for something
function boards(modal) {
  const live = el("div", { class: "visually-hidden", role: "status", "aria-live": "polite" });
  document.body.appendChild(live);
  let drag = null;  // the card being dragged
  const movesOf = (card) => { try { return JSON.parse(card.dataset.moves || "{}"); } catch (e) { return {}; } };
  const colsOf = (card) => [...card.closest(".board").querySelectorAll(".col[data-col]")];
  // a column holds one state (data-col) or several (data-states); a card dropped on it goes to the first of them it may
  // (on a board of several types a column's states are the card's own: data-cols, on the card)
  const statesOf = (c, card) => {
    try {
      if (card.dataset.cols) return JSON.parse(card.dataset.cols)[c.dataset.col] || [];
      return c.dataset.states ? JSON.parse(c.dataset.states) : [c.dataset.col];
    } catch (e) { return [c.dataset.col]; }
  };
  const mayGo = (card, c) => statesOf(c, card).find((s) => Object.prototype.hasOwnProperty.call(movesOf(card), s));
  const colOf = (card, to) => colsOf(card).find((c) => statesOf(c, card).includes(to));
  function mark(card, on) {
    const m = movesOf(card);
    colsOf(card).forEach((c) => {
      const home = c.contains(card), ok = !home && mayGo(card, c) !== undefined;
      c.classList.toggle("drop-ok", on && ok);
      c.classList.toggle("drop-no", on && !ok && !home);
      c.classList.remove("drop-over");
    });
    card.classList.toggle("dragging", on);
  }
  function redraw(text) {  // the boards as the server now has them
    const doc = new DOMParser().parseFromString(text, "text/html");
    const fresh = doc.querySelectorAll("main .board"), mine = document.querySelectorAll("main .board");
    if (fresh.length !== mine.length) return false;
    const typed = window.PH.keepTyped();
    mine.forEach((b, i) => {
      const at = b.scrollLeft, now = document.adoptNode(fresh[i]);
      b.replaceWith(now);
      now.scrollLeft = at;  // a wide board stays where it was scrolled to
    });
    typed();
    modal.openNow(doc);
    return true;
  }
  const restOf = (col) => col.querySelector(":scope > .col-rest");  // "25 of 102 shown.", under a cut column's last card
  const endOf = (col) => restOf(col) || col.querySelector(":scope > .aip");  // what stays below the cards
  function count(col, by, inHead) {  // a column with a limit says "4 of 3" and that it is over, as the server does; a card still goes in
    const key = col && col.dataset.col, lanes = col && col.closest(".lanes");
    if (!inHead && key && lanes) {  // with lanes the limit is the head's, over every lane
      const top = lanes.querySelector('.lane-head .col[data-col="' + CSS.escape(key) + '"]');
      if (top) count(top, by, true);
    }
    const rest = col && restOf(col), said = rest && rest.querySelector(".col-rest-n");
    if (said) said.textContent = said.textContent.replace(/\d+/g, (x) => Number(x) + by);  // a card more, or less, of both
    const n = col && col.querySelector("header .n");
    if (!n) return;
    const k = (parseInt(n.dataset.n || n.textContent, 10) || 0) + by, wip = parseInt(col.dataset.wip, 10) || 0;
    n.textContent = wip ? k + " of " + wip : String(k);
    if (wip) {
      n.dataset.n = String(k);
      const over = k > wip, note = col.querySelector("header .over-note");
      col.classList.toggle("over", over); n.classList.toggle("over", over);
      if (note) note.hidden = !over;
    }
  }
  async function move(card, to, viaKeys) {
    const m = movesOf(card)[to], form = card.querySelector("form.move-to");
    if (!m || !form) return;
    const here = NovaPfx.here();
    if (m.how === "screen") { modal.open(m.href, m.label, here); return; }
    const from = card.parentNode, next = card.nextSibling, target = colOf(card, to);
    const cols = colsOf(card), home = cols.find((c) => c.contains(card));
    if (target) { target.insertBefore(card, endOf(target)); count(target, 1); count(home, -1); }
    card.classList.add("pending"); card.setAttribute("aria-busy", "true");
    live.textContent = "Moving…";
    const stay = () => {
      if (target) { count(target, -1); count(home, 1); }
      from.insertBefore(card, next);
      card.classList.remove("pending"); card.removeAttribute("aria-busy");
      live.textContent = "Not moved.";
    };
    const data = new URLSearchParams(new FormData(form));
    data.set("to", to);
    let res = null, text = "";
    try {
      res = await fetch(form.action, { method: "POST", body: data, credentials: "same-origin" });
      text = await res.text();
    } catch (e) { res = null; }
    if (res && res.ok) {
      const at = new URL(res.url, location.href);
      if (ASKS.test(at.pathname)) {  // it asks for something since the board was drawn: its dialog, the card where it was
        stay();
        modal.open(at.pathname + at.search, m.label, here);
        return;
      }
      if (at.pathname !== location.pathname) { NovaPfx.go(res.url); return; }
      if (!redraw(text)) { location.reload(); return; }
      live.textContent = "Moved to " + (m.label || to).replace(/…$/, "") + ".";
      const again = document.querySelector('[data-card="' + CSS.escape(card.dataset.card) + '"]');
      if (again && viaKeys) (again.querySelector("select") || again.querySelector("a") || again).focus();
      return;
    }
    stay();  // refused, or no answer: back where it was, and why
    if (!res) { form.submit(); return; }  // no answer from here: the plain form says what happened
    const got = modal.extract(text);
    modal.show(got.html || "<p>That did not work.</p>", "Not moved", true, true);
    try {  // what changed meanwhile (the reason it was refused) shows on the board behind the dialog
      const now = await fetch(location.href, { credentials: "same-origin" });
      if (now.ok) redraw(await now.text());
    } catch (e) { /* the board stays as it was drawn */ }
  }
  document.addEventListener("submit", (ev) => {  // Move to…, from the keyboard or a click
    const f = ev.target.closest && ev.target.closest("form.move-to");
    const card = f && f.closest("[data-moves]");
    if (!card || !card.closest(".board")) return;
    ev.preventDefault();
    const to = f.elements.to.value;
    if (to) move(card, to, true);
  });
  // ---- mouse: native drag and drop
  document.addEventListener("dragstart", (ev) => {
    const card = ev.target.closest && ev.target.closest(".board [data-moves][draggable=true]");
    if (!card) return;
    drag = card;
    ev.dataTransfer.effectAllowed = "move";
    ev.dataTransfer.setData("text/plain", card.dataset.card);
    requestAnimationFrame(() => mark(card, true));
  });
  document.addEventListener("dragend", () => { if (drag) mark(drag, false); drag = null; });
  const dropCol = (node) => {
    const c = drag && node && node.closest && node.closest(".col.drop-ok");
    return c && c.closest(".board") === drag.closest(".board") ? c : null;
  };
  document.addEventListener("dragover", (ev) => {
    const c = dropCol(ev.target);
    if (!c) return;
    ev.preventDefault();
    ev.dataTransfer.dropEffect = "move";
    colsOf(drag).forEach((x) => x.classList.toggle("drop-over", x === c));
  });
  document.addEventListener("dragleave", (ev) => {
    const c = dropCol(ev.target);
    if (c && !c.contains(ev.relatedTarget)) c.classList.remove("drop-over");
  });
  document.addEventListener("drop", (ev) => {
    const c = dropCol(ev.target);
    if (!c) return;
    ev.preventDefault();
    const card = drag;
    mark(card, false); drag = null;
    move(card, mayGo(card, c), false);
  });
  // ---- touch and pen: press and hold, then drag a copy of the card; lifting over a column it may go to moves it
  let press = null;
  function endPress() {
    if (!press) return;
    clearTimeout(press.timer);
    if (press.ghost) press.ghost.remove();
    if (press.on) { mark(press.card, false); document.documentElement.classList.remove("touch-dragging"); }
    press = null;
  }
  const under = (x, y) => {
    const n = document.elementFromPoint(x, y);
    const c = n && n.closest(".col.drop-ok");
    return c && press && c.closest(".board") === press.card.closest(".board") ? c : null;
  };
  document.addEventListener("pointerdown", (ev) => {
    if (ev.pointerType === "mouse" || press) return;
    const card = ev.target.closest && ev.target.closest(".board [data-moves]");
    if (!card || ev.target.closest("form.move-to")) return;
    press = { card, x: ev.clientX, y: ev.clientY, on: false, ghost: null, id: ev.pointerId };
    press.timer = setTimeout(() => {
      if (!press) return;
      press.on = true;
      const r = card.getBoundingClientRect();
      press.dx = press.x - r.left; press.dy = press.y - r.top;
      press.ghost = card.cloneNode(true);
      press.ghost.classList.add("drag-ghost");
      press.ghost.removeAttribute("data-card");
      press.ghost.setAttribute("aria-hidden", "true");
      Object.assign(press.ghost.style, { width: r.width + "px", left: r.left + "px", top: r.top + "px" });
      document.body.appendChild(press.ghost);
      document.documentElement.classList.add("touch-dragging");
      mark(card, true);
      if (navigator.vibrate) navigator.vibrate(10);
    }, 350);
  });
  document.addEventListener("pointermove", (ev) => {
    if (!press || ev.pointerId !== press.id) return;
    if (!press.on) {  // moving before the hold: a scroll, not a drag
      if (Math.abs(ev.clientX - press.x) > 8 || Math.abs(ev.clientY - press.y) > 8) endPress();
      return;
    }
    press.ghost.style.left = ev.clientX - press.dx + "px";
    press.ghost.style.top = ev.clientY - press.dy + "px";
    const c = under(ev.clientX, ev.clientY);
    colsOf(press.card).forEach((x) => x.classList.toggle("drop-over", x === c));
  });
  document.addEventListener("touchmove", (ev) => { if (press && press.on) ev.preventDefault(); }, { passive: false });
  document.addEventListener("pointerup", (ev) => {
    if (!press || ev.pointerId !== press.id) return;
    const was = press.on, card = press.card, c = was ? under(ev.clientX, ev.clientY) : null;
    endPress();
    if (was) {
      const stop = (e) => { e.preventDefault(); e.stopPropagation(); };  // the lift is not also a click on the card
      document.addEventListener("click", stop, { capture: true, once: true });
      setTimeout(() => document.removeEventListener("click", stop, { capture: true }), 400);
    }
    if (c) move(card, mayGo(card, c), false);
  });
  document.addEventListener("pointercancel", endPress);
  document.addEventListener("contextmenu", (ev) => { if (press && press.on) ev.preventDefault(); });
  document.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && press) endPress(); });
}

// A list or board in manual order (``order = "rank"``): a row or card is dragged to a place, and the server writes
// its place beside the two it was dropped between (POST /records/<Type>/<id>/place: only the dragged record
// changes; a list split into sections also sets the section's field in the same write). The row waits in its new
// place, marked as moving, until the server accepts it, and the area is then redrawn from the server. A refusal
// puts it back and says why in the dialog. A board's card is placed only within its own column (to another column
// it is moved, which ``boards`` does). Mouse: native drag and drop; touch and pen: press and hold, then drag a
// list's row; keyboard: Alt with the up or down arrow on a row.
// The records under one parent (``in``, on a record's page) are placed there by the same drag, whatever their types: that
// is answered in JSON, and the page is asked for again.
function ranked(modal) {
  const live = el("div", { class: "visually-hidden", role: "status", "aria-live": "polite" });
  document.body.appendChild(live);
  let drag = null;
  const area = (n) => n && n.closest && n.closest("[data-ranked]");
  const cfgOf = (a) => { try { return JSON.parse(a.dataset.ranked || "{}"); } catch (e) { return {}; } };
  const itemsOf = (slot, but) => [...slot.querySelectorAll("[data-place]")].filter((x) => x !== but);
  function where(card, y, node) {  // the slot and the row it would go before (null: last), under a point
    const a = area(card), slot = node && node.closest && node.closest("[data-slot]");
    if (!a || !slot || area(slot) !== a) return null;
    if (cfgOf(a).kind === "board" && !slot.contains(card)) return null;
    const items = itemsOf(slot, card);
    const next = items.find((it) => { const r = it.getBoundingClientRect(); return y < r.top + r.height / 2; }) || null;
    return { slot, next, items };
  }
  function clear(a) {
    a.querySelectorAll(".place-before,.place-after,.drop-over").forEach((x) => x.classList.remove("place-before", "place-after", "drop-over"));
  }
  function show(card, w) {
    const a = area(card);
    clear(a);
    if (!w) return;
    w.slot.classList.add("drop-over");
    if (w.next) w.next.classList.add("place-before");
    else if (w.items.length) w.items[w.items.length - 1].classList.add("place-after");
  }
  function redraw(text) {
    const doc = new DOMParser().parseFromString(text, "text/html");
    const fresh = doc.querySelectorAll("main [data-ranked]"), mine = document.querySelectorAll("main [data-ranked]");
    if (fresh.length !== mine.length) return false;
    const typed = window.PH.keepTyped();
    mine.forEach((b, i) => b.replaceWith(document.adoptNode(fresh[i])));
    typed();
    modal.openNow(doc);
    return true;
  }
  const why = (text) => { try { return JSON.parse(text).error; } catch (e) { return "That did not work."; } };
  async function place(card, w, viaKeys) {
    const a = area(card), cfg = cfgOf(a);
    const at = w.next ? w.items.indexOf(w.next) : w.items.length;
    const prev = w.items[at - 1], all = itemsOf(w.slot);
    if (w.slot.contains(card) && all[all.indexOf(card) + 1] === (w.next || undefined)) return;  // where it is
    const from = card.parentNode, next = card.nextSibling;
    const host = w.slot.querySelector("[data-items]") || w.slot;
    host.insertBefore(card, w.next || host.querySelector(":scope > .col-rest, :scope > .aip"));
    card.classList.add("pending"); card.setAttribute("aria-busy", "true");
    live.textContent = "Placing…";
    const data = new URLSearchParams();
    if (prev) data.set("after", prev.dataset.place);
    if (w.next) data.set("before", w.next.dataset.place);
    data.set("rank", cfg.rank || "");
    if (cfg.sections) { data.set("sections", cfg.sections); data.set("section", w.slot.dataset.section || ""); }
    if (cfg.sections && cfg.offers) { data.set("view", cfg.offers.view); data.set("widget", cfg.offers.widget); data.set("of", cfg.offers.of); }
    if (cfg.in) data.set("to", cfg.in);   // the records under one parent: their order is part of their place there (Hub.place)
    data.set("_version", card.dataset.version || "");
    data.set("_back", NovaPfx.here());
    let res = null, text = "";
    try {
      res = await fetch("/records/" + card.dataset.place + "/place", { method: "POST", body: data, credentials: "same-origin" });
      text = await res.text();
      if (cfg.in && res.ok) { res = await fetch(location.href, { credentials: "same-origin" }); text = await res.text(); }   // (that answered in JSON)
    } catch (e) { res = null; }
    if (res && res.ok) {
      const url = new URL(res.url, location.href);
      if (url.pathname !== location.pathname) { NovaPfx.go(res.url); return; }
      if (!redraw(text)) { location.reload(); return; }
      live.textContent = "Placed.";
      const again = document.querySelector('[data-place="' + CSS.escape(card.dataset.place) + '"]');
      if (again && viaKeys) (again.querySelector("a[aria-keyshortcuts]") || again.querySelector("a") || again).focus();
      return;
    }
    from.insertBefore(card, next);  // refused, or no answer: back where it was, and why
    card.classList.remove("pending"); card.removeAttribute("aria-busy");
    live.textContent = "Not placed.";
    if (!res) { location.reload(); return; }
    const got = cfg.in ? { html: el("div", { class: "flash error", role: "alert" }, why(text)).outerHTML } : modal.extract(text);
    modal.show(got.html || "<p>That did not work.</p>", "Not placed", true, true);
    try {
      const now = await fetch(location.href, { credentials: "same-origin" });
      if (now.ok) redraw(await now.text());
    } catch (e) { /* the page stays as it was drawn */ }
  }
  // ---- mouse
  document.addEventListener("dragstart", (ev) => {
    const card = ev.target.closest && ev.target.closest("[data-ranked] [data-place][draggable=true]");
    if (!card) return;
    drag = card;
    ev.dataTransfer.effectAllowed = "move";
    ev.dataTransfer.setData("text/plain", card.dataset.place);
    requestAnimationFrame(() => card.classList.add("dragging"));
  });
  const card_off = (c) => c.classList.remove("dragging");
  document.addEventListener("dragend", () => { if (drag) { card_off(drag); show(drag, null); } drag = null; });
  document.addEventListener("dragover", (ev) => {
    const w = drag && where(drag, ev.clientY, ev.target);
    if (!w) { if (drag) show(drag, null); return; }
    ev.preventDefault();
    ev.dataTransfer.dropEffect = "move";
    show(drag, w);
  });
  document.addEventListener("drop", (ev) => {
    const w = drag && where(drag, ev.clientY, ev.target);
    if (!w) return;
    ev.preventDefault();
    const card = drag;
    card_off(card); show(card, null); drag = null;
    place(card, w, false);
  });
  // ---- touch and pen: press and hold a list's row, then drag a copy of it
  let press = null;
  function endPress() {
    if (!press) return;
    clearTimeout(press.timer);
    if (press.ghost) press.ghost.remove();
    if (press.on) { press.card.classList.remove("dragging"); show(press.card, null); document.documentElement.classList.remove("touch-dragging"); }
    press = null;
  }
  document.addEventListener("pointerdown", (ev) => {
    if (ev.pointerType === "mouse" || press) return;
    const card = ev.target.closest && ev.target.closest("[data-ranked] [data-place]");
    if (!card || card.dataset.moves || ev.target.closest("a,button,select,input,textarea,.ip-open")) return;
    press = { card, x: ev.clientX, y: ev.clientY, on: false, ghost: null, id: ev.pointerId };
    press.timer = setTimeout(() => {
      if (!press) return;
      press.on = true;
      const r = card.getBoundingClientRect();
      press.dx = press.x - r.left; press.dy = press.y - r.top;
      press.ghost = card.cloneNode(true);
      press.ghost.classList.add("drag-ghost");
      press.ghost.removeAttribute("data-place");
      press.ghost.setAttribute("aria-hidden", "true");
      Object.assign(press.ghost.style, { width: r.width + "px", left: r.left + "px", top: r.top + "px" });
      document.body.appendChild(press.ghost);
      document.documentElement.classList.add("touch-dragging");
      card.classList.add("dragging");
      if (navigator.vibrate) navigator.vibrate(10);
    }, 350);
  });
  const under = (x, y) => where(press.card, y, document.elementFromPoint(x, y));
  document.addEventListener("pointermove", (ev) => {
    if (!press || ev.pointerId !== press.id) return;
    if (!press.on) {
      if (Math.abs(ev.clientX - press.x) > 8 || Math.abs(ev.clientY - press.y) > 8) endPress();
      return;
    }
    press.ghost.style.left = ev.clientX - press.dx + "px";
    press.ghost.style.top = ev.clientY - press.dy + "px";
    show(press.card, under(ev.clientX, ev.clientY));
  });
  document.addEventListener("touchmove", (ev) => { if (press && press.on) ev.preventDefault(); }, { passive: false });
  document.addEventListener("pointerup", (ev) => {
    if (!press || ev.pointerId !== press.id) return;
    const was = press.on, card = press.card, w = was ? under(ev.clientX, ev.clientY) : null;
    endPress();
    if (was) {
      const stop = (e) => { e.preventDefault(); e.stopPropagation(); };
      document.addEventListener("click", stop, { capture: true, once: true });
      setTimeout(() => document.removeEventListener("click", stop, { capture: true }), 400);
    }
    if (w) place(card, w, false);
  });
  document.addEventListener("pointercancel", endPress);
  document.addEventListener("contextmenu", (ev) => { if (press && press.on) ev.preventDefault(); });
  // ---- keyboard: Alt and the up or down arrow on a row puts it one place up or down in its section
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape" && press) { endPress(); return; }
    if (!ev.altKey || (ev.key !== "ArrowUp" && ev.key !== "ArrowDown")) return;
    const card = ev.target.closest && ev.target.closest("[data-ranked] [data-place][draggable=true]");
    if (!card) return;
    const slot = card.closest("[data-slot]");
    if (!slot) return;  // a section the list does not offer takes no drop, nor a row moved within it
    const all = itemsOf(slot), i = all.indexOf(card);
    const next = ev.key === "ArrowUp" ? all[i - 1] : all[i + 2];
    if ((ev.key === "ArrowUp" && i === 0) || (ev.key === "ArrowDown" && i === all.length - 1)) return;
    ev.preventDefault();
    place(card, { slot, next: next || null, items: itemsOf(slot, card) }, true);
  });
}

// Whether something is typed or chosen in a part of the page that was not so when it came.
const typed = (n) => [...n.querySelectorAll("input, textarea, select")].some((x) => {
  if (x.type === "hidden") return false;
  if (x.type === "checkbox" || x.type === "radio") return x.checked !== x.defaultChecked;
  if (x.tagName === "SELECT") return [...x.options].some((o, i) => o.selected !== o.defaultSelected && !(i === 0 && o.selected));
  return x.value !== x.defaultValue;
});

// The parts of a page that keep themselves current while something is going on that no one here is doing: what a record's
// latest move set going (#activity, RecordWork._activity_html), its History (#journey, by stage, JourneyPages._journey_html;
// #changes, the list, HistoryPages._history_changes), and wherever a mark of an agent's work turns (nova/web/part_pages.py:
// its strip, open work, Work tab and threads, the board, All work, Your work). Each says where it alone is fetched from (data-live). It is fetched
// again every 4 s (every 1.5 s while a job is in the queue or under way: data-busy; every 15 s after two minutes; only while the
// tab is shown) and swapped when its ETag changes, saying what changed in a polite live region; what the reader opened or
// closed stays so, and so does the focus. While the reader is writing in it, or has a card in hand, it is left as it is and asked
// for again later. It stops when the section comes back without data-live, or after ten minutes with nothing new.
// When the record itself has moved on, the page's forms are left as they are and a status line offers the page as it
// is now, so nothing typed is lost. Without the script: the section's Refresh link.
function liveSections(root) {
  const live = "section[data-live][id], div[data-live][id]";
  const first = [...(root.matches && root.matches(live) ? [root] : []), ...root.querySelectorAll(live)].filter((s) => !s.dataset.wired);
  first.forEach((s) => { s.dataset.wired = "1"; });
  if (!first.length) return;
  const say = el("div", { class: "visually-hidden", role: "status", "aria-live": "polite" });
  document.body.appendChild(say);
  const words = (n) => (n.textContent || "").replace(/\s+/g, " ").trim();
  // a line's words (a row of the list of changes is one), without an agent's thinking or a long difference under it: that is
  // followed or opened, not read out
  const lines = (n) => (n.id === "item-now" ? [n] : [...n.querySelectorAll("li, :is(.history-table, .held-rows, .runs-list) tbody tr, .tile, .work-row > summary, .wfs-waits, .wfs-did, .wfs-package, .rs-item")]).filter((x) => !x.closest(".hist-ran")).map((li) => {
    if (!li.querySelector(".jr-think, .hist-diff")) return words(li);
    const c = li.cloneNode(true);
    c.querySelectorAll(".jr-think, .hist-diff").forEach((x) => x.remove());
    return words(c);
  });
  const thought = (n) => [...n.querySelectorAll(".jr-think-text")].map((x) => x.textContent.length).join(",");
  // thinking opened while it is still coming shows its latest
  document.addEventListener("toggle", (ev) => {
    const d = ev.target;
    if (d.matches && d.matches("details.jr-think.going") && d.open) {
      const x = d.querySelector(".jr-think-text");
      if (x) x.scrollTop = x.scrollHeight;
    }
  }, true);
  // a fold is the same fold after a swap when it sits in the same stage and says the same thing
  const key = (d) => d.dataset.key || (((d.parentElement && d.parentElement.closest("details[data-key]")) || { dataset: {} }).dataset.key || "")
    + "|" + words(d.querySelector("summary") || d).replace(/\d+/g, "#");
  const mark = (n) => (n.dataset.version !== undefined ? n.dataset.version : n.dataset.at);
  const at = () => document.activeElement;
  const inHand = (n) => typed(n) || (n.contains(at()) && at().matches("input:not([type=checkbox]):not([type=radio]), textarea, select, [contenteditable]"))
    || !!n.querySelector(".dragging, .pending, dialog[open]") || !!(n.querySelector(".tile") && document.querySelector("dialog[open]"));
  const sameAs = (n, x) => [...n.querySelectorAll(x.tagName)].find((y) => (x.id ? y.id === x.id
    : y.getAttribute("href") === x.getAttribute("href") && y.getAttribute("name") === x.getAttribute("name") && words(y) === words(x)));
  let told = false;
  first.forEach((start) => {
    let sec = start;
    const id = sec.id, mark0 = mark(sec), t0 = Date.now();
    let tag = null, paused = false, news = Date.now();
    const later = () => setTimeout(poll, sec.hasAttribute("data-busy") ? 1500 : Date.now() - t0 > 120000 ? 15000 : 4000);
    async function poll() {
      if (!sec || !sec.dataset.live) return;
      if (document.hidden) { paused = true; return; }
      if (Date.now() - news > 600000) return;  // nothing new for ten minutes: the Refresh link is still there
      let res = null;
      try {
        res = await fetch(sec.dataset.live, { credentials: "same-origin", headers: tag ? { "If-None-Match": tag } : {} });
      } catch (e) { res = null; }
      if (res && res.status === 304) tag = res.headers.get("ETag") || tag;
      if (!res || res.status === 304) { later(); return; }
      if (!res.ok) { if (res.status >= 500) later(); return; }  // refused or gone: stop asking
      const next = await res.text();
      if (inHand(sec)) { later(); return; }  // asked for again with the tag of what is shown
      tag = res.headers.get("ETag");
      const held = sec.contains(at()) ? at() : null;
      const fresh = new DOMParser().parseFromString(next, "text/html").getElementById(id);
      if (!fresh) return;
      const before = new Set(lines(sec)), thought0 = thought(sec);
      const open = new Map([...sec.querySelectorAll("details")].map((d) => [key(d), d.open]));
      // where a reader had scrolled a long text (an agent's thinking) stays; one read to its end follows it on
      const scrolled = new Map([...sec.querySelectorAll("[data-scroll-key]")].map((x) =>
        [x.dataset.scrollKey, x.scrollHeight - x.scrollTop - x.clientHeight < 8 ? -1 : x.scrollTop]));
      fresh.querySelectorAll("details").forEach((d) => {
        const k = key(d);
        if (!open.has(k)) return;
        d.open = d.dataset.key || id !== "activity" ? open.get(k) : open.get(k) || !!fresh.dataset.live;
      });
      const node = document.adoptNode(fresh);
      node.dataset.wired = "1";
      sec.replaceWith(node);
      sec = node;
      wire(sec);
      if (window.PH.said) window.PH.said(sec);
      const again = held && sameAs(sec, held);
      if (again) again.focus({ preventScroll: true });
      sec.querySelectorAll("[data-scroll-key]").forEach((x) => {
        const was = scrolled.get(x.dataset.scrollKey);
        if (was !== undefined) x.scrollTop = was < 0 ? x.scrollHeight : was;
      });
      const changed = lines(sec).filter((t) => !before.has(t));
      if (thought(sec) !== thought0) news = Date.now();  // a model still thinking is something going on
      if (changed.length) { news = Date.now(); say.textContent = "Updated: " + changed.slice(0, 3).join("; "); }
      else if (!sec.dataset.live) say.textContent = id === "activity" ? "Everything this move set going has settled." : "Nothing more is going on here.";
      if (!told && !sec.querySelector("[data-as-now]") && mark(sec) !== undefined && mark0 !== undefined && mark(sec) !== mark0) {
        told = true;
        const work = document.getElementById("work");
        const note = el("p", { class: "flash info moved-on", role: "status" },
          "This has moved on since you opened it. ", el("a", { href: location.pathname + location.search }, "Show it as it is now"));
        if (work) work.prepend(note);
      }
      if (sec.dataset.live) later();
    }
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden && paused) { paused = false; poll(); }
    });
    later();
  });
}

// A record page that frames an office file (#content[data-files-watch]) redraws itself when a save changes the file,
// whether the save is this person's or another's: it asks for the files' stamp every 4 s while the tab is shown (304
// while nothing changed; every 15 s after ten quiet minutes), and on a new one fetches the page and swaps the parts that
// say something of the file: the module cards, the tabs and the open tab, the comment threads (a question asked in the file, and the
// mark of the agent it is for), and each file's head line. The frame itself is
// never touched. A part the person is in (focus, something typed or chosen) or one keeping itself current (data-live)
// is left and tried again, but for threads that do, which say the news themselves; what was opened stays open.
function redrawOnSave() {
  const box = document.querySelector("[data-files-watch]");
  if (!box) return;
  const say = el("div", { class: "visually-hidden", role: "status", "aria-live": "polite" });
  document.body.appendChild(say);
  const parts = (root) => [root.querySelector("[data-redraw-cards]"), root.querySelector("#tabs"), root.querySelector(".rec-tab"), root.querySelector("#threads"),
    ...root.querySelectorAll("figure[data-doc] > .rec-file-head")];
  const words = (d) => ((d.querySelector("summary") || d).textContent || "").replace(/\d+/g, "#").trim();
  let tag = box.dataset.filesStamp, fresh = null, left = new Set(), news = Date.now(), timer = 0, asking = false;
  function apply() {
    const now = parts(document), next = parts(fresh);
    left.forEach((i) => {
      const a = now[i], b = next[i];
      // (a part that holds a frame of a file itself, as a screen's viewer widget puts one in a tab, would load it anew)
      if (!a || !b || a.dataset.live || a.querySelector("iframe.doc-office")) { left.delete(i); return; }
      if (a.contains(document.activeElement) || typed(a) || a.querySelector("[data-live]")) return;
      const open = new Map([...a.querySelectorAll("details")].map((d) => [words(d), d.open]));
      b.querySelectorAll("details").forEach((d) => { if (open.has(words(d))) d.open = open.get(words(d)); });
      const node = document.importNode(b, true);
      a.replaceWith(node);
      wire(node);  // its forms work as they did at load
      if (window.PH.said) window.PH.said(node);
      left.delete(i);
    });
    if (!left.size) fresh = null;
  }
  async function poll() {
    clearTimeout(timer);
    if (document.hidden || asking) return;
    asking = true;
    let again = true;
    try {
      const res = await fetch(box.dataset.filesWatch, { credentials: "same-origin", headers: { "If-None-Match": tag } });
      if (res.ok) {
        const page = await fetch(location.pathname + location.search, { credentials: "same-origin" });
        if (page.ok) {
          fresh = new DOMParser().parseFromString(await page.text(), "text/html");
          left = new Set(parts(fresh).keys());
          tag = res.headers.get("ETag");
          news = Date.now();
          say.textContent = "The file was saved: this page is brought up to date.";
        }
      } else if (res.status !== 304 && res.status < 500) again = false;  // refused or gone: stop asking
      if (fresh) apply();
    } catch (e) { /* offline for a moment: asked again */ }
    asking = false;
    if (again) timer = setTimeout(poll, Date.now() - news > 600000 ? 15000 : 4000);
  }
  document.addEventListener("visibilitychange", () => { if (!document.hidden) poll(); });
  timer = setTimeout(poll, 4000);
}

// A page's tables. One wider than the page's column takes the whole width of the window's content, so a table of many
// columns shows them all; one still wider than the room scrolls, and says so.
function wideTables() {
  const art = document.querySelector("article.page-body");
  if (!art) return;
  const wraps = () => [...art.querySelectorAll(".tablewrap")];
  const more = (w) => w.scrollWidth > w.clientWidth + 1;
  let queued = false;
  function fit() {
    queued = false;
    const all = wraps();
    if (!all.length) return;
    art.classList.remove("wide");
    if (all.some(more)) art.classList.add("wide");
    for (const w of all) {
      const n = w.nextElementSibling, has = n && n.classList.contains("table-hint");
      if (more(w) && !has) w.insertAdjacentHTML("afterend", '<p class="table-hint" role="note">This table is wider than the page: scroll it sideways to see the rest.</p>');
      else if (!more(w) && has) n.remove();
    }
  }
  const later = () => { if (!queued) { queued = true; requestAnimationFrame(fit); } };
  fit();
  window.addEventListener("resize", later);
  if (document.fonts) document.fonts.ready.then(later);
  new MutationObserver(later).observe(art, { childList: true, subtree: true });
}

// A record page that embeds an office viewer (iframe.doc-office) stays where the person put it. An editor takes
// keyboard focus about a second after it loads, and the browser then scrolls the page to show the frame, which cuts the
// record's title and workflow strip off the top. Until the person first touches the page (pointer, key, wheel, or the
// pointer over a viewer), a scroll that comes while a viewer holds focus is undone, back to where the page was last
// scrolled by the person or by the browser (an anchor, or the back button's restore), not to the top. A person who
// clicks into a viewer is not hindered: the pointer over it counts as touching.
function holdOfficeScroll() {
  const frames = [...document.querySelectorAll("iframe.doc-office")];
  if (!frames.length) return;
  let held = window.scrollY, touched = false;
  const touch = () => { touched = true; };
  ["pointerdown", "keydown", "wheel", "touchstart"].forEach((t) => window.addEventListener(t, touch, { passive: true, capture: true }));
  frames.forEach((f) => f.addEventListener("pointerover", touch, { once: true }));
  window.addEventListener("hashchange", touch);  // a jump to an anchor is the person's own
  window.addEventListener("scroll", () => {
    const inFrame = frames.includes(document.activeElement);
    if (touched || !inFrame) held = window.scrollY;
    else if (window.scrollY !== held) window.scrollTo(window.scrollX, held);
  }, { passive: true });
}

// A frame of an office file in a record's page takes focus only on a click, or on Enter on "Work in the document":
// until then it is inert (no focus, no keys, no pointer), so the editor cannot take focus as the page loads and the
// first Tab goes to the page's skip link. A click on it (it lands on the box round it while it is inert) or the
// button wakes it and, for the button, puts focus in it. A browser that has no inert leaves the frame as it was (the
// scroll hold above keeps the page where it is).
function docFocus() {
  const inert = "inert" in HTMLElement.prototype;
  document.querySelectorAll("figure[data-doc]").forEach((fig) => {
    const frame = fig.querySelector("iframe.doc-office"), wrap = fig.querySelector(".doc-wrap");
    const btn = fig.querySelector("[data-doc-work]");
    if (!frame || !wrap || !btn || !inert) return;
    frame.inert = true;
    btn.hidden = false;
    const wake = (focus) => {
      if (frame.inert) {
        frame.inert = false;
        wrap.classList.add("active");
        btn.textContent = "Working in the document";
        btn.setAttribute("aria-pressed", "true");
      }
      if (focus) frame.focus();
    };
    btn.addEventListener("click", () => wake(true));
    wrap.addEventListener("pointerdown", () => wake(true));
  });
}

// A move (or an answer, a decision, a hand-over: SAVES_FIRST) made from a record page that holds an editable office frame saves the document first: the frame is asked to save
// (a message to the editor page inside the frame) and the move goes on only when Nova
// holds the save. An editor answers "saved" as soon as it has saved on its side, before its save reaches Nova (seen:
// 40 ms; the save a second later, and refused or kept after the move had run), so that answer is not enough: the page
// reads how many saves of the file Nova has answered (the editor page's /saves) before it asks, and goes on when the count
// has moved and the last save was kept. Nothing to save ("unmodified") needs no wait. An answer that it did not, a save Nova
// refused, or none within SAVE_WAIT_MS, stops the move and says so in words: the text typed last is not saved yet, and the
// person can try again (a save still owed from an earlier try is waited for then too).
// Every form on a record's page that moves the record, answers or decides its work, hands it on, or signs what is
// written (a move, a task's answer, a decision, taking or giving up work, a run's cancel or retry, a signature) saves
// first: each of them can lock the record, or change who may write it, before the editor's own exit save arrives.
const SAVES_FIRST = /[/](?:move|sign|(?:items|runs)[/][\w-]+[/](?:complete|decide|claim|release|take-over|ask-again|cancel|move-to-version-in-force)|runs[/][\w-]+[/]steps[/][\w-]+[/]retry)$/;
const SAVE_WAIT_MS = 15000;
function saveBeforeMove() {
  const frames = () => [...document.querySelectorAll("iframe.doc-office")].filter((f) => !/[?&]view=1/.test(f.src));
  // the editors that have a document open (they say so): one still loading holds nothing typed, so nothing to wait for
  const loaded = new Set();
  window.addEventListener("message", (m) => {
    if (m.origin === location.origin && m.source && m.data && m.data.nova === "office-loaded") loaded.add(m.source);
  });
  // how many saves of the file's frame Nova has answered, and how the last went ({saves, ok, why})
  const saves = async (f) => {
    const r = await fetch(f.getAttribute("src").split("?")[0] + "/saves", { credentials: "same-origin", headers: { Accept: "application/json" } });
    if (!r.ok) throw new Error(String(r.status));
    return r.json();
  };
  const owed = new Map();   // frame window -> the count a save asked for and not seen arrive is owed from (an earlier try that timed out)
  let passing = false, busy = false;
  document.addEventListener("submit", (ev) => {
    const form = ev.target;
    if (passing || !form.action || !SAVES_FIRST.test(form.action.split("?")[0])) return;
    const open = frames().filter((f) => f.contentWindow && loaded.has(f.contentWindow));
    if (!open.length) return;
    ev.preventDefault();
    if (busy) return;   // a second click while the save is asked for
    busy = true;
    const submitter = ev.submitter;
    const waiting = new Set(open.map((f) => f.contentWindow));
    const before = new Map();   // frame window -> Nova's count before the save was asked for
    const byWindow = new Map(open.map((f) => [f.contentWindow, f]));
    let timer = 0, polling = 0, over = false, watching = false;
    // while the save is asked for: the pressed button is off and says so in words next to it; both go back at the end
    const saying = el("span", { class: "muted", role: "status", "data-saving-first": "" }, " Saving the document first\u2026");
    if (submitter) { submitter.disabled = true; submitter.setAttribute("aria-busy", "true"); submitter.after(saying); } else form.append(saying);
    document.documentElement.setAttribute("data-saving-first", "");   // the page's other moves look off too
    const end = () => {
      busy = false; over = true; clearTimeout(timer); clearTimeout(polling); window.removeEventListener("message", heard);
      form.removeAttribute("aria-busy");
      if (submitter) { submitter.disabled = false; submitter.removeAttribute("aria-busy"); }
      document.documentElement.removeAttribute("data-saving-first");
      saying.remove();
    };
    const stop = (why) => {
      waiting.forEach((w) => { if (before.has(w)) owed.set(w, owed.get(w) ?? before.get(w)); });   // not seen arrive: waited for next time
      end();
      form.parentNode.querySelectorAll("[data-save-first]").forEach((n) => n.remove());
      const note = el("p", { class: "flash error", role: "alert", "data-save-first": "" },
        "The document could not be saved yet, so nothing was sent" + (why ? " (" + why + ")" : "") +
        ". What you typed is still in the document: wait a moment and try again.");
      form.before(note);
      if (note.scrollIntoView) note.scrollIntoView({ block: "nearest" });
    };
    const go = () => {
      end();
      passing = true;
      try { form.requestSubmit ? form.requestSubmit(submitter || undefined) : form.submit(); } finally { passing = false; }
    };
    const held = (w) => { owed.delete(w); waiting.delete(w); if (!waiting.size) go(); };
    // Nova has the save when its count has passed the one before the ask; a save it refused is said, not waited for
    const watch = () => {
      if (over) return;
      watching = true;
      Promise.all([...waiting].map((w) => saves(byWindow.get(w)).then((s) => [w, s], () => [w, null]))).then((all) => {
        if (over) return;
        for (const [w, s] of all) {
          if (s && s.saves > before.get(w)) { if (s.ok) held(w); else { stop(String(s.why || "Nova did not keep it")); return; } }
        }
        if (waiting.size) polling = setTimeout(watch, 250);
      });
    };
    const heard = (m) => {
      if (m.origin !== location.origin || !m.data || !waiting.has(m.source)) return;
      if (m.data.nova === "saved") {
        if (m.data.unmodified && !owed.has(m.source)) held(m.source);   // nothing to save: nothing on its way
        else if (!watching) watch();
      } else if (m.data.nova === "save-failed") stop(String(m.data.error || m.data.result || ""));
    };
    window.addEventListener("message", heard);
    form.setAttribute("aria-busy", "true");
    timer = setTimeout(() => stop("it did not answer"), SAVE_WAIT_MS);
    // the count first, then the ask: a save that lands after this is the one waited for
    Promise.all(open.map((f) => saves(f).then((s) => before.set(f.contentWindow, owed.get(f.contentWindow) ?? s.saves)))).then(() => {
      if (over) return;
      open.forEach((f) => { try { f.contentWindow.postMessage({ nova: "save" }, location.origin); } catch (_) { /* a frame not ready */ } });
    }, () => { if (!over) stop("Nova did not answer"); });
  }, true);
}

// A form marked data-leave-guard (a record's Edit page, the box to comment in) asks before it is left with changes not saved: the
// browser's own question, once something in the form was typed or chosen; sending the form is not leaving it, and an empty comment is nothing.
function leaveGuard() {
  document.querySelectorAll("form[data-leave-guard]").forEach((form) => {
    const said = () => !!form.elements.body?.value.trim(), comment = form.matches(".c-new");
    let dirty = comment && said();
    const mark = () => { dirty = !comment || said(); };
    form.addEventListener("input", mark);
    form.addEventListener("change", mark);
    form.addEventListener("submit", () => { dirty = false; });
    window.addEventListener("beforeunload", (ev) => { if (dirty) { ev.preventDefault(); ev.returnValue = ""; } });
  });
}

// The top bar's search: as words are typed, the server's own list of people, records and work (/search/suggest, a
// fragment of links it draws) is put under the box. Arrow keys go through it, Escape closes it, Enter without a pick
// searches as the form says. Without the script the box is the plain form.
function searchSuggest(form) {
  const input = form.querySelector("input[name=q]");
  if (!input) return;
  const menu = el("div", { class: "search-suggest", role: "listbox", id: "search-suggest", "aria-label": "Suggestions", hidden: true });
  form.append(menu);
  input.setAttribute("role", "combobox"); input.setAttribute("aria-autocomplete", "list");
  input.setAttribute("aria-expanded", "false"); input.setAttribute("aria-controls", "search-suggest");
  let timer = 0, asked = 0;
  const close = () => { menu.hidden = true; menu.replaceChildren(); input.setAttribute("aria-expanded", "false"); };
  async function look() {
    const q = input.value.trim(), n = ++asked;
    if (q.length < 2) { close(); return; }
    let text = "";
    try {
      const r = await fetch("/search/suggest?q=" + encodeURIComponent(q), { credentials: "same-origin" });
      if (r.ok) text = await r.text();
    } catch (_) { /* the plain form still searches */ }
    if (n !== asked) return;
    if (!text.trim()) { close(); return; }
    menu.innerHTML = text;  // the server's own markup: links it escaped
    menu.hidden = false; input.setAttribute("aria-expanded", "true");
  }
  input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(look, 150); });
  const links = () => [...menu.querySelectorAll("a")];
  input.addEventListener("keydown", (ev) => {
    if (ev.key === "ArrowDown" && !menu.hidden && links().length) { ev.preventDefault(); links()[0].focus(); }
    else if (ev.key === "Escape") close();
  });
  menu.addEventListener("keydown", (ev) => {
    const all = links(), i = all.indexOf(document.activeElement);
    if (ev.key === "ArrowDown") { ev.preventDefault(); all[Math.min(i + 1, all.length - 1)].focus(); }
    else if (ev.key === "ArrowUp") { ev.preventDefault(); if (i <= 0) input.focus(); else all[i - 1].focus(); }
    else if (ev.key === "Escape") { close(); input.focus(); }
  });
  form.addEventListener("focusout", () => setTimeout(() => { if (!form.contains(document.activeElement)) close(); }, 100));
}

// The box of an advanced search: as a query is typed, what may come next at the cursor (/search/advanced/suggest, the
// server's own list) is put under it. The arrow keys go through the list and Enter or Tab takes the one picked; Escape
// closes it. Enter with none picked searches. Without the script the box is the plain form.
function queryBox(root) {
  root.querySelectorAll("textarea[data-q-suggest]").forEach((box) => {
    if (box.dataset.ready) return;
    box.dataset.ready = "1";
    const menu = el("div", { class: "search-suggest q-suggest", role: "listbox", id: "q-suggest", "aria-label": "What may come next", hidden: true });
    const told = el("span", { class: "visually-hidden", role: "status" });
    box.after(menu, told);
    box.setAttribute("aria-autocomplete", "list"); box.setAttribute("aria-haspopup", "listbox"); box.setAttribute("aria-controls", "q-suggest");
    let timer = 0, asked = 0, on = -1;
    const items = () => [...menu.children];
    const close = () => {
      clearTimeout(timer); asked++; on = -1; menu.hidden = true; menu.replaceChildren(); told.textContent = "";
      box.removeAttribute("aria-activedescendant");
    };
    async function look() {
      const n = ++asked, q = box.value;
      let text = "";
      try {
        const r = await fetch("/search/advanced/suggest?q=" + encodeURIComponent(q) + "&pos=" + box.selectionStart, { credentials: "same-origin" });
        if (r.ok) text = await r.text();
      } catch (_) { /* the box still searches */ }
      if (n !== asked || box.value !== q) return;
      if (!text.trim()) { close(); return; }
      menu.innerHTML = text;  // the server's own markup: the text in it escaped
      on = -1; box.removeAttribute("aria-activedescendant");
      menu.hidden = false; menu.scrollTop = 0;
      const many = items().length;
      told.textContent = many === 1 ? "1 suggestion" : many + " suggestions";
    }
    const later = () => { clearTimeout(timer); timer = setTimeout(look, 150); };
    const go = (i) => {
      const all = items();
      if (all[on]) all[on].setAttribute("aria-selected", "false");
      on = (i + all.length) % all.length;
      all[on].setAttribute("aria-selected", "true"); all[on].scrollIntoView({ block: "nearest" });
      box.setAttribute("aria-activedescendant", all[on].id);
    };
    const take = (item) => {
      const put = item.dataset.put, from = +item.dataset.from, to = +item.dataset.to;
      close();
      box.focus();
      box.setRangeText(put, from, to, "end");
      if (/[ (]$/.test(put)) look();
    };
    box.addEventListener("input", later);
    box.addEventListener("keydown", (ev) => {
      if (ev.isComposing) return;
      const open = !menu.hidden;
      if (open && ev.key === "ArrowDown") { ev.preventDefault(); go(on + 1); }
      else if (open && ev.key === "ArrowUp") { ev.preventDefault(); go(on < 0 ? -1 : on - 1); }
      else if (open && on >= 0 && (ev.key === "Enter" || ev.key === "Tab") && !ev.shiftKey) { ev.preventDefault(); take(items()[on]); }
      else if (open && ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); close(); }
      else if (ev.ctrlKey && (ev.key === " " || ev.code === "Space")) { ev.preventDefault(); look(); }
      else if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); close(); box.form.requestSubmit(); }
      else if (["ArrowLeft", "ArrowRight", "Home", "End"].includes(ev.key)) close();
    });
    menu.addEventListener("mousedown", (ev) => ev.preventDefault());  // the box keeps the cursor
    menu.addEventListener("click", (ev) => { const item = ev.target.closest("[role=option]"); if (item) take(item); });
    box.addEventListener("blur", close);
    if (box.dataset.at !== undefined) {  // a query that could not be read: the cursor is put where it went wrong
      const at = [...box.value].slice(0, +box.dataset.at).join("").length;
      box.focus(); box.setSelectionRange(at, at);
    }
  });
  root.querySelectorAll(".q-build").forEach((panel) => {
    if (panel.dataset.ready) return;
    panel.dataset.ready = "1";
    const text = document.getElementById("q-text");
    let asked = 0;
    // the form as the server draws it for what is chosen, with the controls that fit; the query it says goes in the box
    async function draw(query) {
      const n = ++asked;
      let html = "";
      try {
        const r = await fetch("/search/advanced/build?draw=1&" + query, { credentials: "same-origin" });
        if (r.ok) html = await r.text();
      } catch (_) { /* the form still searches */ }
      if (!html || n !== asked) return null;
      const at = document.activeElement, had = panel.contains(at) ? (at.closest(".picker")?.querySelector("[name]") || at).name : "";
      panel.replaceChildren(panel.querySelector("summary"));
      panel.insertAdjacentHTML("beforeend", html);  // the server's own markup: the text in it escaped
      pickers(panel);
      const again = had && panel.querySelector('[name="' + had + '"]');
      if (again) again.focus();
      return panel.querySelector("[data-q-build]");
    }
    panel.addEventListener("change", async (ev) => {
      if (!ev.target.form) return;
      const form = await draw(new URLSearchParams(new FormData(ev.target.form)).toString());
      if (form && text) text.value = form.dataset.q;
    });
    panel.addEventListener("toggle", () => { if (panel.open && text) draw("q=" + encodeURIComponent(text.value)); });
  });
}

// A graph the server described (.ng-host: its JSON, and where the node graph's script is): drawn once by
// window.NovaNodeGraph, whose script is loaded when the first one is met, not before
let graphScript = null;
function graphLib(src) {
  if (window.NovaNodeGraph) return Promise.resolve();
  if (!graphScript) graphScript = new Promise((ok, no) => {
    const s = el("script", { src: NovaPfx.url(src) });
    s.onload = ok;
    s.onerror = () => { graphScript = null; s.remove(); no(new Error("the node graph's script did not arrive")); };
    document.head.appendChild(s);
  });
  return graphScript;
}
function graphs(root) {
  root.querySelectorAll(".ng-host[data-graph-src]").forEach((host) => {
    if (host.dataset.ready) return;
    host.dataset.ready = "1";
    const data = JSON.parse(host.querySelector('script[type="application/json"]').textContent);
    data.nodes.forEach((n) => { if (n.href) n.href = NovaPfx.url(n.href); });
    graphLib(host.dataset.graphSrc).then(() => {
      if (!host.isConnected) return;  // its dialog was closed while the script loaded
      host.graph = window.NovaNodeGraph.create(host, data);
      host.dataset.drawn = "1";
    }).catch((err) => {
      console.error(err);
      host.textContent = "";
      host.appendChild(el("p", { class: "muted" }, "The drawing could not be loaded. Reload the page to try again."));
    });
  });
}
// A text field that holds code (``language``): the code editor in place of its box, which still carries the text to the server.
// The editor's script is loaded when the first one is met; until then, and without it, the box is edited as it is.
let codeScript = null;
function codeEditors(root) {
  root.querySelectorAll("textarea[data-code]").forEach((box) => {
    if (box.dataset.ready) return;
    box.dataset.ready = "1";
    if (!codeScript) codeScript = new Promise((ok, no) => {
      const s = el("script", { src: NovaPfx.url(box.dataset.codeSrc) });
      s.onload = ok;
      s.onerror = () => { codeScript = null; s.remove(); no(new Error("the code editor's script did not arrive")); };
      document.head.appendChild(s);
    });
    codeScript.then(() => {
      if (!box.isConnected) return;  // its dialog was closed while the script loaded
      const label = box.closest("label"), host = el("div", { class: "code-host" });
      (label || box).after(host);
      box.editor = window.NovaCodeMirror.create(host, { doc: box.value, language: box.dataset.code, label: label ? label.textContent.trim() : "Code",
        onChange: (text) => { box.value = text; box.dispatchEvent(new Event("input", { bubbles: true })); } });
      box.hidden = true;
    }).catch((err) => console.error(err));
  });
}
function dropGraphs(root) {
  root.querySelectorAll(".ng-host").forEach((host) => { if (host.graph) { host.graph.destroy(); host.graph = null; } });
}

// What a part of the page needs once it is there: run on the whole page at load, and on each part ``redrawOnSave`` puts
// in. Each takes a root and leaves alone what it has already done, so running it again binds nothing twice.
// ``drawn``: what the scripts that follow this one do with such a part (``PH.onDrawn``), a dialog's form too, before its drop-downs are searched.
const drawn = [];
let modal = null, boardsOn = false, rankedOn = false;
function wire(root) {
  window.PH.stack(root);
  if (!boardsOn && root.querySelector(".board [data-moves]")) { boardsOn = true; boards(modal); }  // they listen on the document
  if (!rankedOn && root.querySelector("[data-ranked] [data-place]")) { rankedOn = true; ranked(modal); }
  liveSections(root);
  filterFields(root);
  queryBox(root);
  root.querySelectorAll("textarea.markdown[id]").forEach(mdEditor);
  formTabs(root);
  kindFields(root);
  slotPickers(root);
  pickLists(root);
  grids(root);
  drawn.forEach((f) => f(root));
  pickers(root);
  graphs(root);
  codeEditors(root);
  // a workflow's page and its proposed versions: the graph read only, each part opening its details
  root.querySelectorAll("[data-wf-view]").forEach((v) => {
    const src = document.getElementById(v.dataset.wfView);
    if (src && !v.dataset.ready) { v.dataset.ready = "1"; editor(v, JSON.parse(src.textContent)); }
  });
}

window.PH = { MD, el, settingsPopup, settingsFields, settingsToast, linkPicker, LINK_ASK, mentionHtml, freezeMentions, clampTripleClick, wire, typed, freeForm, dialog: () => modal, pickers, onDrawn: (f) => drawn.push(f) };  // for the scripts that follow
document.addEventListener("DOMContentLoaded", () => {
  wideTables();
  document.querySelectorAll(".avatar-menu").forEach(avatarMenu);
  document.querySelectorAll(".top form.search").forEach(searchSuggest);
  modal = formModal();
  quickMoves(modal);
  recordMenu();
  modal.openNow(document);
  wire(document);
  redrawOnSave();
  docFocus();
  holdOfficeScroll();
  saveBeforeMove();
  leaveGuard();
  const ed = document.getElementById("wf-editor");
  if (ed) editor(ed);
});
})();
"""

# ---------------------------------------------------------------------------------------------- writing together
# The live editor: a page's text edited by several people at once (see nova/live.py). Its operations are those
# of nova/ot.py, part for part; lengths are UTF-16 units, as JavaScript strings count them. Nothing typed is
# ever evaluated: the text is markdown, shown through MD.toHtml, which escapes everything it does not know.
LIVE_JS = r"""
(function () {
"use strict";
const { MD, el, linkPicker, LINK_ASK, mentionHtml, freezeMentions, clampTripleClick } = window.PH || {};
if (!MD) return;
window.PH.atPicker = atPicker; window.PH.atPickerCE = atPickerCE;  // the page editor's text box uses the same @ list
window.PH.said = (root) => {  // what a part with text boxes and comments needs once it is there again (liveSections)
  for (const t of root.querySelectorAll("textarea[data-at]")) atPicker(t, t.dataset.at);
  if (quotesOn) quotesOn(root);
};

// ---- operations (nova/ot.py)
const OT = (() => {
  const isIns = (p) => typeof p === "string", isRet = (p) => typeof p === "number" && p > 0;
  function normalize(op) {
    const out = [];
    for (const p of op) {
      if (p === 0 || p === "") continue;
      const last = out[out.length - 1];
      if (isIns(p)) {
        if (typeof last === "number" && last < 0) {
          if (out.length >= 2 && isIns(out[out.length - 2])) out[out.length - 2] += p;
          else out.splice(out.length - 1, 0, p);
        } else if (isIns(last)) out[out.length - 1] += p;
        else out.push(p);
      } else if (typeof last === "number" && (last > 0) === (p > 0)) out[out.length - 1] += p;
      else out.push(p);
    }
    return out;
  }
  const baseLen = (op) => op.reduce((n, p) => n + (typeof p === "number" ? Math.abs(p) : 0), 0);
  const targetLen = (op) => op.reduce((n, p) => n + (isIns(p) ? p.length : p > 0 ? p : 0), 0);
  function apply(op, text) {
    if (baseLen(op) !== text.length) throw new Error("operation does not fit the text");
    let out = "", pos = 0;
    for (const p of op) {
      if (isIns(p)) out += p;
      else if (p > 0) { out += text.slice(pos, pos + p); pos += p; }
      else pos -= p;
    }
    return out;
  }
  const plen = (p) => (isIns(p) ? p.length : Math.abs(p));
  function split(p, n) {
    if (isIns(p)) return [p.slice(0, n), p.slice(n) || null];
    if (p > 0) return [n, p - n || null];
    return [-n, p + n || null];
  }
  function walker(a) { let i = 0; return { cur: a[0] === undefined ? null : a[0], next() { i++; this.cur = i < a.length ? a[i] : null; } }; }
  function transform(a, b) {
    a = normalize(a); b = normalize(b);
    if (baseLen(a) !== baseLen(b)) throw new Error("not made on the same text");
    const oa = [], ob = [], A = walker(a), B = walker(b);
    while (A.cur !== null || B.cur !== null) {
      if (A.cur !== null && isIns(A.cur)) { oa.push(A.cur); ob.push(A.cur.length); A.next(); continue; }
      if (B.cur !== null && isIns(B.cur)) { oa.push(B.cur.length); ob.push(B.cur); B.next(); continue; }
      if (A.cur === null || B.cur === null) throw new Error("not made on the same text");
      const n = Math.min(Math.abs(A.cur), Math.abs(B.cur));
      const [xh, xr] = split(A.cur, n), [yh, yr] = split(B.cur, n);
      if (xh > 0 && yh > 0) { oa.push(n); ob.push(n); }
      else if (xh < 0 && yh > 0) oa.push(xh);
      else if (xh > 0 && yh < 0) ob.push(yh);
      if (xr !== null) A.cur = xr; else A.next();
      if (yr !== null) B.cur = yr; else B.next();
    }
    return [normalize(oa), normalize(ob)];
  }
  function compose(a, b) {
    a = normalize(a); b = normalize(b);
    if (targetLen(a) !== baseLen(b)) throw new Error("does not follow");
    const out = [], A = walker(a), B = walker(b);
    while (A.cur !== null || B.cur !== null) {
      if (A.cur !== null && typeof A.cur === "number" && A.cur < 0) { out.push(A.cur); A.next(); continue; }
      if (B.cur !== null && isIns(B.cur)) { out.push(B.cur); B.next(); continue; }
      if (A.cur === null || B.cur === null) throw new Error("does not follow");
      const n = Math.min(plen(A.cur), Math.abs(B.cur));
      const [xh, xr] = split(A.cur, n), [yh, yr] = split(B.cur, n);
      if (yh > 0) out.push(xh);
      else if (typeof xh === "number") out.push(yh);
      if (xr !== null) A.cur = xr; else A.next();
      if (yr !== null) B.cur = yr; else B.next();
    }
    return normalize(out);
  }
  function diff(old, now, caret) {
    let p = 0, s = 0;
    const lim = Math.min(old.length, now.length);
    // the change is where the caret is: the common start stops there
    const pmax = typeof caret === "number" ? Math.min(lim, Math.max(0, caret - Math.max(0, now.length - old.length))) : lim;
    while (p < pmax && old[p] === now[p]) p++;
    while (s < old.length - p && s < now.length - p && old[old.length - 1 - s] === now[now.length - 1 - s]) s++;
    const hi = (c) => c >= 0xD800 && c <= 0xDBFF, lo = (c) => c >= 0xDC00 && c <= 0xDFFF;
    while (p && hi(old.charCodeAt(p - 1))) p--;
    while (s && lo(old.charCodeAt(old.length - s))) s--;
    return normalize([p, now.slice(p, now.length - s), -(old.length - p - s), s]);
  }
  function transformIndex(op, index, beforeInsert) {
    let pos = 0, out = index;
    for (const p of normalize(op)) {
      if (pos > index || (pos === index && beforeInsert && isIns(p))) break;
      if (isIns(p)) out += p.length;
      else if (p > 0) pos += p;
      else { out -= Math.min(-p, index - pos); pos -= p; }
    }
    return Math.max(out, 0);
  }
  const noop = (op) => normalize(op).every(isRet);
  return { normalize, apply, transform, compose, diff, transformIndex, noop };
})();
window.PH.OT = OT;

// ---- talking to the server
async function call(method, url, body) {
  const r = await fetch(url, { method, credentials: "same-origin", headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined });
  let data = {};
  try { data = await r.json(); } catch (_) { /* not JSON */ }
  if (!r.ok) { const e = new Error(data.error || ("HTTP " + r.status)); e.status = r.status; throw e; }
  return data;
}
const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms));
const initials = (n) => n.split(/\s+/).slice(0, 2).map((w) => w[0] || "").join("").toUpperCase();

// ---- blocks: a page is re-rendered one block at a time, so the rest stays as it was (and selection with it)
function blocks(text, titles) {
  const t = document.createElement("template");
  t.innerHTML = MD.toHtml(text, titles);
  return [...t.content.childNodes];
}
function patch(host, oldText, newText, titles, prev) {
  const before = prev || blocks(oldText, titles).map((n) => n.outerHTML || n.textContent);
  const nodes = blocks(newText, titles), after = nodes.map((n) => n.outerHTML || n.textContent);
  const kids = [...host.children];
  if (kids.length !== before.length) { host.replaceChildren(...nodes); return after; }
  let a = 0;
  while (a < before.length && a < after.length && before[a] === after[a]) a++;
  let z = 0;
  while (z < before.length - a && z < after.length - a && before[before.length - 1 - z] === after[after.length - 1 - z]) z++;
  const anchor = kids[before.length - z] || null;
  for (let i = a; i < before.length - z; i++) kids[i].remove();
  for (let i = a; i < after.length - z; i++) host.insertBefore(nodes[i], anchor);
  return after;
}

// ---- the people in it
function faces(members, cfg, me) {
  return el("span", { class: "live-faces" }, ...members.map((m) => el("span", {
    class: "av" + (m.id === me ? " me" : ""), style: `background:${cfg.colors[m.color % cfg.colors.length]}`,
    title: m.name + (m.id === me ? " (you)" : "") }, initials(m.name))));
}

// ---- a caret's place in a text box: a copy of the box, its text up to the caret, and a marker
function caretBox(area, mirror, index) {
  const cs = getComputedStyle(area);
  for (const k of ["fontFamily", "fontSize", "fontWeight", "lineHeight", "letterSpacing", "paddingTop", "paddingRight",
    "paddingBottom", "paddingLeft", "borderTopWidth", "borderLeftWidth", "boxSizing", "tabSize"]) mirror.style[k] = cs[k];
  mirror.style.width = area.clientWidth + "px";
  mirror.textContent = area.value.slice(0, index);
  const mark = el("span", {}, "​");
  mirror.append(mark);
  const r = { top: mark.offsetTop - area.scrollTop, left: mark.offsetLeft - area.scrollLeft, h: mark.offsetHeight };
  mirror.textContent = "";
  return r;
}

// ---- what can be put in a page: the toolbar's Insert and "/" at the start of a line. ``md``: what the markdown view
// writes; ``act``: what the visual view does; ``back``: how far before the end of ``md`` the caret goes.
const SLASH = [
  { label: "Heading", keys: "heading title h2", md: "## ", act: "h2" },
  { label: "Subheading", keys: "subheading h3", md: "### ", act: "h3" },
  { label: "Bulleted list", keys: "list bullet", md: "- ", act: "ul" },
  { label: "Numbered list", keys: "list number ordered", md: "1. ", act: "ol" },
  { label: "Checklist", keys: "check task todo action", md: "- [ ] ", act: "task" },
  { label: "Table", keys: "table grid", md: "| Column | Column |\n| --- | --- |\n|  |  |", act: "table" },
  { label: "Code block", keys: "code pre snippet", md: "```\n\n```", back: 4, act: "pre" },
  { label: "Info panel", keys: "panel callout note info", md: "> [!note]\n> ", act: "note" },
  { label: "Tip panel", keys: "panel callout tip success", md: "> [!tip]\n> ", act: "tip" },
  { label: "Warning panel", keys: "panel callout warning caution", md: "> [!warning]\n> ", act: "warning" },
  { label: "Quote", keys: "quote blockquote", md: "> ", act: "quote" },
  { label: "Mention a person or agent", keys: "mention @ person agent", md: "@", act: "at" },
  { label: "Link a page or record", keys: "link page record key number", md: "[[]]", back: 2, act: "page" },
  { label: "Link", keys: "link address url web", md: "[words](https://)", back: 1, act: "link" },
  { label: "Divider", keys: "divider rule line", md: "---\n", act: "hr" },
];
const ICON = {  // 24 x 24, drawn with a stroke (as the rest of the hub's icons)
  ul: '<circle cx="5" cy="7" r="1.2"/><circle cx="5" cy="12" r="1.2"/><circle cx="5" cy="17" r="1.2"/><path d="M9 7h11M9 12h11M9 17h11"/>',
  ol: '<path d="M4 5h1.5v4M4 9h3M4 14.5c0-1 2.8-1 2.8.3 0 1-2.8 1.8-2.8 3.2h3M10 7h10M10 12h10M10 17h10"/>',
  task: '<rect x="3.5" y="4.5" width="6" height="6" rx="1"/><path d="M4.8 7.6l1.4 1.4 2.4-2.6M3.5 14.5h6v6h-6zM13 7.5h8M13 17.5h8"/>',
  link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
  page: '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4M9 12h6M9 16h4"/>',
  at: '<circle cx="12" cy="12" r="3.5"/><path d="M15.5 12v1.5a2.5 2.5 0 0 0 5 0V12a8.5 8.5 0 1 0-3.4 6.8"/>',
  table: '<rect x="3" y="4" width="18" height="16" rx="1.5"/><path d="M3 9.5h18M3 15h18M9 4v16M15 4v16"/>',
  code: '<path d="M8.5 7L3.5 12l5 5M15.5 7l5 5-5 5"/>',
  pre: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M8 10l-2 2 2 2M12 14h5"/>',
  note: '<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5M12 7.6v.4"/>',
  hr: '<path d="M3 12h18M7 7h10M7 17h10" stroke-dasharray="0"/>',
  slash: '<path d="M15 4L9 20"/>',
};
const icon = (k) => { const s = el("span", { class: "live-ic", "aria-hidden": "true" }); s.innerHTML =
  `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${ICON[k]}</svg>`; return s; };
const KINDS = ["note", "tip", "warning", "important"], KIND_WORD = { note: "Note", tip: "Tip", warning: "Warning", important: "Important" };

// ---- where a caret in the markdown of one block is among the words shown for it, and back. The marks (## , - ,
// **, [[, ](address) and so on) are not shown; everything else is, one for one. Close enough to place someone's
// caret, or to keep yours where it was when someone else's change redraws the paragraph you are in.
function hiddenOf(src) {
  const h = new Uint8Array(src.length + 1);
  const hide = (a, b) => { for (let k = a; k < b && k < src.length; k++) h[k] = 1; };
  const lines = src.split("\n");
  let at = 0, fenced = false;
  lines.forEach((line, n) => {
    const end = at + line.length, isFence = /^\s*```/.test(line);
    if (isFence) { hide(at, end); fenced = !fenced; }
    else if (fenced) { /* code: shown as written */ }
    else if (/^[\s|:-]+$/.test(line) && /-{2,}/.test(line) && /^\s*\|/.test(line)) hide(at, end);  // a table's rule
    else if (/^\s*(>\s?)*\s*\[!\w+\]\s*$/.test(line) || /^\s*(-{3,}|\*{3,}|_{3,})\s*$/.test(line)) hide(at, end);
    else {
      const m = /^\s*(?:>\s?)*\s*(?:#{1,4}\s+|(?:[-*+]|\d{1,3}\.)\s+(?:\[[ xX]\]\s+)?)?/.exec(line);
      hide(at, at + m[0].length);
      if (/^\s*\|/.test(line)) for (let k = 0; k < line.length; k++) if (line[k] === "|") h[at + k] = 1;
      const re = /\[\[[^\]|\n]*\||\[\[|\]\]|\]\([^)\s]*\)|\*\*|~~|`|\*|\[/g;
      let m2;
      while ((m2 = re.exec(line))) hide(at + m2.index, at + m2.index + m2[0].length);
    }
    // a line break shows inside code (not before its closing fence); elsewhere it is a new line or a new item
    const next = lines[n + 1];
    if (n < lines.length - 1 && !(fenced && !isFence && next !== undefined && !/^\s*```/.test(next))) h[end] = 1;
    at = end + 1;
  });
  return h;
}
function shownBefore(src, k) {
  const h = hiddenOf(src);
  let v = 0;
  for (let i = 0; i < k && i < src.length; i++) if (!h[i]) v++;
  return v;
}
function indexOfShown(src, vis) {
  const h = hiddenOf(src);
  let v = 0;
  for (let i = 0; i <= src.length; i++) {
    if (v === vis && (i === src.length || !h[i])) return i;
    if (i < src.length && !h[i]) v++;
  }
  return src.length;
}

function liveEditor(article, cfg) {
  const base = `/api/live/${cfg.ref}/${encodeURIComponent(cfg.field)}`;
  const titles = {};
  article.querySelectorAll("[data-mention]").forEach((m) => {
    const src = m.dataset.mention; if (!src.includes("|")) titles[src] = m.textContent.replace(/\s*\(no page or record found\)\s*$/, "");
  });
  const say = el("div", { class: "visually-hidden", "aria-live": "polite", role: "status" });
  document.body.append(say);
  const announce = (t) => { say.textContent = ""; setTimeout(() => { say.textContent = t; }, 30); };
  let state = null, text = "", seq = 0, pv = -1, editing = false, stopped = false, rendered = null;
  let inflight = null, inflightCid = null, buffer = null, sending = false, cidN = 0, lastMembers = null;
  const sessionId = Math.random().toString(36).slice(2, 10);
  const newCid = () => `${cfg.me.replace(/[^A-Za-z0-9_.:-]/g, "")}-${sessionId}-${++cidN}`.slice(0, 80);
  const nowBar = document.querySelector("[data-live-now]");
  let mode = "visual";  // "visual": the page as it reads, edited in place; "code": its markdown
  try { if (localStorage.getItem("nova-live-mode") === "code") mode = "code"; } catch (_) { /* no storage */ }

  // the editor, made when Edit is pressed: over the whole window, as the page will read
  let wrap, area, mirror, carets, vcarets, status, faceHost, menu, surface, surfWrap, codeWrap, canvas, sheet;
  let titleIn = null, styleSel, modeVis, modeCode, ask, askIn, askLabel, askHint, linking = null;
  function setStatus(t, kind) { if (status) { status.textContent = t; status.className = "live-status " + (kind || ""); } }

  function build() {
    area = el("textarea", { class: "live-text", "aria-label": "Page text, in markdown", spellcheck: "true",
      "aria-describedby": "live-help" });
    mirror = el("div", { class: "live-mirror", "aria-hidden": "true" });
    carets = el("div", { class: "live-carets", "aria-hidden": "true" });
    vcarets = el("div", { class: "live-carets", "aria-hidden": "true" });
    surface = el("div", { class: "prose live-surface", contenteditable: "true", role: "textbox", "aria-multiline": "true",
      "aria-label": "Page text", spellcheck: "true", "aria-describedby": "live-help" });
    status = el("span", { class: "live-status", role: "status" });
    faceHost = el("span", { class: "live-people" });
    const B = (label, key, face, fn, extra) => el("button", { type: "button", class: "md-btn", title: label + (key ? ` (${key})` : ""),
      "aria-label": label, onmousedown: (ev) => ev.preventDefault(), onclick: (ev) => { ev.preventDefault(); fn(); }, ...(extra || {}) }, face);
    styleSel = el("select", { class: "md-style", "aria-label": "Text style", onchange: () => { blockStyle(styleSel.value); } },
      el("option", { value: "p" }, "Normal text"), el("option", { value: "h2" }, "Heading"),
      el("option", { value: "h3" }, "Subheading"), el("option", { value: "h4" }, "Small heading"),
      el("option", { value: "quote" }, "Quote"), el("option", { value: "pre" }, "Code block"));
    const sep = () => el("span", { class: "md-sep", "aria-hidden": "true" });
    const bar = el("div", { class: "live-toolbar", role: "toolbar", "aria-label": "Formatting" },
      styleSel, sep(),
      B("Bold", "Ctrl+B", el("b", {}, "B"), () => inlineMark("**"), { "data-mark": "bold" }),
      B("Italic", "Ctrl+I", el("i", {}, "I"), () => inlineMark("*"), { "data-mark": "italic" }),
      B("Strikethrough", "", el("s", {}, "S"), () => inlineMark("~~"), { "data-mark": "strikeThrough" }),
      B("Code", "", icon("code"), () => inlineMark("`")), sep(),
      B("Bulleted list", "", icon("ul"), () => insert("ul")), B("Numbered list", "", icon("ol"), () => insert("ol")),
      B("Checklist", "[] ", icon("task"), () => insert("task")), sep(),
      B("Link", "Ctrl+K", icon("link"), () => insert("link")), B("Link a page or record", "[[", icon("page"), () => insert("page")),
      B("Mention a person or agent", "@", icon("at"), () => insert("at")), sep(),
      B("Table", "", icon("table"), () => insert("table")), B("Code block", "```", icon("pre"), () => insert("pre")),
      B("Info panel", "", icon("note"), () => insert("note")), B("Divider", "---", icon("hr"), () => insert("hr")),
      B("Insert…", "/", el("span", { class: "live-ins" }, icon("slash"), el("span", { class: "live-ins-w" }, "Insert")), () => openMenu(true)));
    modeVis = el("button", { type: "button", class: "md-mode", "aria-pressed": "true", onclick: () => setMode("visual", true) }, "Visual");
    modeCode = el("button", { type: "button", class: "md-mode", "aria-pressed": "false", onclick: () => setMode("code", true),
      title: "Edit the markdown (Ctrl+Shift+M)" }, "Markdown");
    const where = document.querySelector("main h1");
    const update = cfg.publish
      ? el("button", { type: "button", class: "primary", onclick: () => finish(cfg.publish), title: "Save a version and " + cfg.publish.label.toLowerCase() + " it" }, cfg.publish.label)
      : el("button", { type: "button", class: "primary", onclick: () => finish(), title: "Save a version now and stop editing" }, "Update");
    const head = el("div", { class: "live-head" },
      el("span", { class: "live-where" }, el("span", { class: "lozenge editing-flag" }, "Editing"), " ",
        el("span", { class: "live-where-t" }, where ? where.textContent : "")),
      faceHost, status,
      el("span", { class: "seg live-modes", role: "group", "aria-label": "View" }, modeVis, modeCode),
      el("button", { type: "button", class: "secondary", onclick: () => close(), title: "Stop editing: what you wrote is kept, and saved as a version when everyone has left" }, "Close"),
      update);
    askLabel = el("span", { class: "md-ask-label" });
    askIn = el("input", { type: "text", class: "md-ask-in" });
    askHint = el("span", { class: "md-ask-hint", role: "status" });
    ask = el("div", { class: "md-ask live-ask", hidden: true }, askLabel, askIn,
      el("button", { type: "button", class: "btn primary", onclick: () => finishAsk() }, "Add"),
      el("button", { type: "button", class: "btn subtle", onclick: () => closeAsk() }, "Cancel"), askHint);
    linking = linkPicker(askIn, String(cfg.ref || "").split("/")[0], "live-titles", titles, () => finishAsk(),
      { first: true, settle: true });
    askIn.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") { ev.preventDefault(); finishAsk(); }
      if (ev.key === "Escape") { ev.preventDefault(); closeAsk(); }
    });
    if (cfg.title !== undefined && cfg.title !== null) {
      // a textarea of one row that grows with its words: a long title wraps and is read whole, never cut off at the edge
      titleIn = el("textarea", { class: "live-title", rows: "1", "aria-label": "Title", maxlength: "200",
        placeholder: "Give this page a title" });
      titleIn.value = cfg.title;
      titleIn.addEventListener("input", () => { growTitle(); clearTimeout(saveTitle.t); saveTitle.t = setTimeout(saveTitle, 700); });
      titleIn.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter") { ev.preventDefault(); saveTitle(); (mode === "visual" ? surface : area).focus(); }
      });
    }
    surfWrap = el("div", { class: "live-surf" }, surface, vcarets);
    codeWrap = el("div", { class: "live-code" }, area, carets);
    const help = el("p", { id: "live-help", class: "muted live-help" },
      "Saved as you type, for everyone in the page; a version is kept when you press ", cfg.publish ? cfg.publish.label : "Update",
      " or stop for two minutes. Type / for headings, lists, tables and more, [[ to link a page or any record (by its title, key or number), and @ to mention a person or an agent.");
    sheet = el("div", { class: "live-page" }, titleIn || el("h1", { class: "live-title" }, where ? where.textContent : ""),
      surfWrap, codeWrap, help);
    canvas = el("div", { class: "live-canvas" }, sheet, mirror);
    wrap = el("div", { class: "live-editor", role: "region", "aria-label": "Editing the page with others" }, head, bar, ask, canvas);
    document.body.append(wrap);
    document.body.classList.add("live-editing");
    if (titleIn) { growTitle(); window.addEventListener("resize", growTitle); if (document.fonts) document.fonts.ready.then(growTitle); }
    // markdown view
    atPicker(area, cfg.ref, (m) => {  // registered first: while its list is open, it takes the arrow keys
      const r = caretBox(area, mirror, area.selectionStart);
      m.style.top = (area.offsetTop + r.top + r.h + 4) + "px";
      m.style.left = (area.offsetLeft + Math.max(0, Math.min(r.left, area.clientWidth - 280))) + "px";
    });
    area.addEventListener("input", onInput);
    area.addEventListener("keydown", onKey);
    area.addEventListener("paste", onPaste);
    area.addEventListener("scroll", drawCarets);
    for (const ev of ["keyup", "mouseup", "select"]) area.addEventListener(ev, sendCaretSoon);
    // visual view
    try { document.execCommand("defaultParagraphSeparator", false, "p"); } catch (_) { /* older browsers */ }
    atPickerCE(surface, cfg.ref);
    surface.addEventListener("compositionstart", () => { composing = true; });
    surface.addEventListener("compositionend", () => { composing = false; onVInput(null); });
    surface.addEventListener("input", onVInput);
    surface.addEventListener("keydown", onVKey);
    surface.addEventListener("paste", (ev) => { if (!ev.clipboardData) return; ev.preventDefault(); insertFrom(ev.clipboardData); });
    surface.addEventListener("drop", (ev) => {
      ev.preventDefault();
      if (!ev.dataTransfer) return;
      const at = document.caretRangeFromPoint ? document.caretRangeFromPoint(ev.clientX, ev.clientY) : null;
      if (at) { const s = getSelection(); s.removeAllRanges(); s.addRange(at); }
      insertFrom(ev.dataTransfer);
    });
    surface.addEventListener("click", onVClick);
    clampTripleClick(surface);
    document.addEventListener("selectionchange", () => {
      if (!editing || mode !== "visual" || !surface.contains(getSelection().anchorNode)) return;
      refreshBar(); sendCaretSoon();
    });
    wrap.addEventListener("keydown", (ev) => {
      if ((ev.ctrlKey || ev.metaKey) && ev.shiftKey && ev.key.toLowerCase() === "m") {
        ev.preventDefault(); setMode(mode === "visual" ? "code" : "visual", true);
      }
    });
    canvas.addEventListener("scroll", () => { if (menuAt >= 0 || vMenu) renderMenu(); });
    window.addEventListener("resize", drawCarets);
  }

  function setMode(m, focus) {
    if (mode === "visual" && surface && !surfWrap.hidden) syncSurface();
    mode = m;
    try { localStorage.setItem("nova-live-mode", m); } catch (_) { /* no storage */ }
    closeMenu(); closeAsk(true);
    surfWrap.hidden = m !== "visual"; codeWrap.hidden = m !== "code";
    sheet.classList.toggle("code", m === "code");
    modeVis.setAttribute("aria-pressed", String(m === "visual"));
    modeCode.setAttribute("aria-pressed", String(m === "code"));
    if (m === "visual") { renderSurface(text); if (focus) { surface.focus(); setCaretMd([0, 0]); } }
    else { area.value = text; if (focus) { area.focus(); area.setSelectionRange(0, 0); } }
    drawCarets();
  }

  // ---- local changes
  function local(op) {
    if (OT.noop(op)) return;
    buffer = buffer ? OT.compose(buffer, op) : op;
    text = OT.apply(op, text);
    flush();
  }
  function onInput() {
    if (area.value === text) return;
    const op = OT.diff(text, area.value, area.selectionEnd);
    local(op);
    if (menuAt >= 0) renderMenu();
    shortcut();
  }
  function replace(from, to, words, caretAt) {
    area.setRangeText(words, from, to, "end");
    if (caretAt !== undefined) area.setSelectionRange(caretAt, caretAt);
    onInput();
  }
  function wrapSel(mark) {
    const a = area.selectionStart, b = area.selectionEnd, sel = area.value.slice(a, b);
    replace(a, b, mark + (sel || "words") + mark);
    area.setSelectionRange(a + mark.length, a + mark.length + (sel || "words").length);
  }
  function lineStart(at) { return area.value.lastIndexOf("\n", at - 1) + 1; }
  function linePrefix(p) {
    const s = lineStart(area.selectionStart);
    const line = area.value.slice(s).split("\n")[0];
    const cur = /^(#{1,4} |- \[[ xX]\] |[-*+] |\d+\. |> )/.exec(line);
    replace(s, s + (cur ? cur[0].length : 0), cur && cur[0] === p ? "" : p);
  }
  function link() {
    const a = area.selectionStart, b = area.selectionEnd, sel = area.value.slice(a, b) || "words";
    replace(a, b, `[${sel}](https://)`);
    area.setSelectionRange(a + sel.length + 3, a + sel.length + 11);
  }
  // markdown as it is typed: "[] " is a checklist item, ``` closes itself, Enter carries a list on
  function shortcut() {
    const at = area.selectionStart, s = lineStart(at), line = area.value.slice(s, at);
    if (line === "[] " || line === "[ ] ") replace(s, at, "- [ ] ");
    else if (line === "```" && area.value.slice(at, at + 1) !== "`" && area.value.slice(at).split("\n")[0] === "")
      replace(at, at, "\n\n```", at + 1);
    else if (line === "/" ) openMenu(false);
  }
  function onKey(ev) {
    if (menu && !menu.hidden && menuKey(ev)) return;
    const mod = ev.ctrlKey || ev.metaKey;
    if (mod && ev.key.toLowerCase() === "b") { ev.preventDefault(); wrapSel("**"); }
    else if (mod && ev.key.toLowerCase() === "i") { ev.preventDefault(); wrapSel("*"); }
    else if (mod && ev.key.toLowerCase() === "k") { ev.preventDefault(); link(); }
    else if (ev.key === "Enter" && !ev.shiftKey && !mod && area.selectionStart === area.selectionEnd) {
      const at = area.selectionStart, s = lineStart(at), line = area.value.slice(s, at);
      const m = /^(\s*)(- \[[ xX]\] |[-*+] |(\d+)\. )(.*)$/.exec(line);
      if (!m) return;
      ev.preventDefault();
      if (!m[4].trim()) { replace(s, at, ""); return; }  // Enter on an empty item ends the list
      const next = m[3] ? `${+m[3] + 1}. ` : m[2].startsWith("- [") ? "- [ ] " : m[2];
      replace(at, at, "\n" + m[1] + next);
    }
  }
  function onPaste(ev) {
    const html = ev.clipboardData && ev.clipboardData.getData("text/html");
    if (!html) return;  // plain text goes in as it is
    ev.preventDefault();
    const md = MD.toMd(new DOMParser().parseFromString(html, "text/html").body);
    replace(area.selectionStart, area.selectionEnd, md);
  }

  // ---- the visual view. Each top-level element of the surface was drawn from one block of the markdown and keeps
  // it (``meta``: its markdown, the space before it, where it starts, and how the element looked when drawn). After
  // each change the surface is written back as markdown: an element that is as it was gives back its own markdown,
  // character for character, and only a changed one is written anew (MD.toMd). The difference from the text is
  // one operation, sent as the markdown view's are: so typing in either view is the same stream of text operations,
  // and someone else's change redraws only the blocks it touched.
  const meta = new WeakMap();
  let lead = "", tail = "", composing = false;
  const blank = (g) => /\n[ \t\r]*\n/.test(g);
  const nodeOf = (html) => { const t = document.createElement("template"); t.innerHTML = html; return t.content.firstElementChild; };
  const tagOf = (html) => ((/^<(\w+)/.exec(html) || [])[1] || "").toUpperCase();
  const mdOf = (nodes) => {
    const box = document.createElement("div");
    nodes.forEach((n) => box.append(n.cloneNode(true)));
    const w = document.createTreeWalker(box, NodeFilter.SHOW_TEXT);  // the editor's place-holding spaces are not text
    for (let t; (t = w.nextNode());) if (t.nodeValue.includes("\u200b")) t.nodeValue = t.nodeValue.replace(/\u200b/g, "");
    return MD.toMd(box);
  };
  const same = (c) => { const m = meta.get(c); return !!m && m.snap === c.outerHTML; };
  const hasContent = (c) => (same(c) ? !!meta.get(c).src : mdOf([c]) !== "");
  function decorate(n) {  // what only the editor needs: ticks to click, a panel's kind to change, mentions kept whole
    n.querySelectorAll(".visually-hidden").forEach((x) => x.remove());
    n.querySelectorAll("li.task").forEach((li) => {
      let box = li.querySelector(":scope > .box");
      if (!box) { box = el("span", { class: "box" }); li.prepend(box); li.classList.remove("done"); }
      const done = li.classList.contains("done");
      box.className = "box" + (done ? " done" : ""); box.textContent = done ? "✓" : "";
      box.setAttribute("contenteditable", "false"); box.setAttribute("role", "checkbox");
      box.setAttribute("aria-checked", String(done)); box.removeAttribute("aria-hidden"); box.title = "Tick or untick";
    });
    n.querySelectorAll(".callout-title").forEach((t) => { t.setAttribute("contenteditable", "false"); t.title = "Change the kind of panel"; });
    n.querySelectorAll("[data-mention]").forEach((m) => m.setAttribute("contenteditable", "false"));
  }
  function renderSurface(t) {
    const nodes = MD.blocks(t, titles).map((s) => nodeOf(s.html)).filter(Boolean);
    surface.replaceChildren(...nodes);
    reconcile(t);
  }
  // the markdown the surface says now
  function serialize() {
    const parts = [];
    let run = [], runGap = null, dirty = false;
    const endRun = () => {
      if (!run.length) return;
      const md = mdOf(run);
      if (md) parts.push({ gap: runGap, src: md, changed: true });
      run = []; runGap = null; dirty = true;
    };
    for (const c of surface.childNodes) {
      if (c.nodeType === 1 && same(c)) {
        endRun();
        const m = meta.get(c);
        if (m.src) { parts.push({ gap: m.gap, src: m.src, changed: dirty }); dirty = false; }
      } else {
        if (c.nodeType === 3 && !c.nodeValue.trim()) continue;
        if (c.nodeType !== 1 && c.nodeType !== 3) continue;
        if (!run.length) runGap = (meta.get(c) || {}).gap ?? null;
        run.push(c);
      }
    }
    endRun();
    if (!parts.length) return lead + tail;
    let out = "";
    parts.forEach((p, i) => {
      let g = p.gap;
      if (i === 0) g = lead;
      else if (g === null || g === "" || ((p.changed || parts[i - 1].changed) && !blank(g))) g = "\n\n";
      out += g + p.src;
    });
    return out + (dirty && tail === "" ? "" : tail);
  }
  // after a change: each element of the surface stands for one block of ``t`` again
  function reconcile(t) {
    const segs = MD.blocks(t, titles), kids = [...surface.children];
    const content = kids.filter(hasContent);
    const ok = content.length === segs.length && content.every((c, i) => c.tagName === tagOf(segs[i].html))
      && ![...surface.childNodes].some((n) => n.nodeType === 3 && n.nodeValue.trim());
    if (!ok) {  // the markdown reads differently from what is on the screen: draw it as it reads
      const at = shownOffset();
      surface.replaceChildren(...segs.map((s) => nodeOf(s.html)).filter(Boolean));
      segs.forEach((s, i) => { const c = surface.children[i]; decorate(c);
        meta.set(c, { src: t.slice(s.from, s.to), gap: t.slice(i ? segs[i - 1].to : 0, s.from), from: s.from, snap: c.outerHTML }); });
      placeholder();
      if (at !== null) setShownOffset(at);
    } else {
      for (const c of kids) {
        const i = content.indexOf(c);
        if (!same(c)) decorate(c);
        if (i < 0) { meta.set(c, { src: "", gap: "", from: -1, snap: c.outerHTML }); continue; }
        const s = segs[i];
        meta.set(c, { src: t.slice(s.from, s.to), gap: t.slice(i ? segs[i - 1].to : 0, s.from), from: s.from, snap: c.outerHTML });
      }
      placeholder();
    }
    lead = segs.length ? t.slice(0, segs[0].from) : "";
    tail = segs.length ? t.slice(segs[segs.length - 1].to) : t;
  }
  function placeholder() {  // always a paragraph to type in at the end (after a table, a panel, a list)
    const last = surface.lastElementChild;
    if (!last || last.tagName !== "P" || last.classList.contains("callout-title")) {
      const p = el("p", {}, el("br"));
      surface.append(p);
      meta.set(p, { src: "", gap: "", from: -1, snap: p.outerHTML });
    }
  }
  function syncSurface() {
    if (!surface || mode !== "visual" || composing || stopped) return;
    const now = serialize();
    if (now !== text) local(OT.diff(text, now));
    reconcile(text);
  }
  // someone else's change, already applied to the text: redraw the blocks it touched, and only those
  function patchSurface(op, t) {
    const segs = MD.blocks(t, titles);
    const content = [...surface.children].filter((c) => (meta.get(c) || {}).src);
    const srcOf = (s) => t.slice(s.from, s.to);
    let p = 0, q = 0;
    while (p < content.length && p < segs.length && meta.get(content[p]).src === srcOf(segs[p])) p++;
    while (q < content.length - p && q < segs.length - p
      && meta.get(content[content.length - 1 - q]).src === srcOf(segs[segs.length - 1 - q])) q++;
    const gone = content.slice(p, content.length - q);
    const sel = getSelection();
    let keep = null;
    if (sel.rangeCount && surface.contains(sel.anchorNode) && gone.some((g) => g.contains(sel.anchorNode) || g.contains(sel.focusNode))) {
      const [a, b] = caretMd();
      keep = [OT.transformIndex(op, a, true), OT.transformIndex(op, b, true)];
    }
    const before = gone[0] || (p ? content[p - 1].nextSibling : surface.firstChild);
    for (const s of segs.slice(p, segs.length - q)) { const n = nodeOf(s.html); if (n) surface.insertBefore(n, before); }
    gone.forEach((g) => g.remove());
    reconcile(t);
    if (keep) setCaretMd(keep);
  }
  // where the caret is, in the markdown, and back
  function blockOf(node) { while (node && node.parentNode !== surface) node = node.parentNode; return node; }
  function mdAt(node, off) {
    let blk;
    if (node === surface) { blk = surface.childNodes[off] || null; if (blk) { node = blk; off = 0; } }
    else blk = blockOf(node);
    if (!blk) return text.length - tail.length;
    let m = meta.get(blk);
    if (!m || !m.src) {
      let prev = blk.previousSibling;
      while (prev && !(meta.get(prev) || {}).src) prev = prev.previousSibling;
      if (!prev) return lead.length;
      m = meta.get(prev);
      return m.from + m.src.length;
    }
    const r = document.createRange();
    r.setStart(blk, 0);
    try { r.setEnd(node, off); } catch (_) { return m.from; }
    const f = r.cloneContents();
    f.querySelectorAll(".box,.callout-title").forEach((x) => x.remove());
    return m.from + indexOfShown(m.src, f.textContent.length);
  }
  function caretMd() {
    if (mode === "code") return [area.selectionStart, area.selectionEnd];
    const s = getSelection();
    if (!s.rangeCount || !surface.contains(s.anchorNode)) return [0, 0];
    const r = s.getRangeAt(0);
    const a = mdAt(r.startContainer, r.startOffset);
    return [a, r.collapsed ? a : mdAt(r.endContainer, r.endOffset)];
  }
  function domAt(off) {
    const content = [...surface.children].filter((c) => (meta.get(c) || {}).src);
    let blk = content[0] || null;
    for (const c of content) { if (meta.get(c).from <= off) blk = c; else break; }
    if (!blk) return [surface.firstChild || surface, 0];
    const m = meta.get(blk);
    let vis = shownBefore(m.src, Math.max(0, Math.min(off - m.from, m.src.length)));
    const walk = document.createTreeWalker(blk, NodeFilter.SHOW_TEXT,
      { acceptNode: (n) => (n.parentNode.closest(".box,.callout-title") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT) });
    let last = null;
    for (let n; (n = walk.nextNode());) {
      const len = n.nodeValue.length;
      if (vis <= len) {
        const ce = n.parentNode.closest("[contenteditable=false]");
        if (ce && blk.contains(ce)) return [ce.parentNode, [...ce.parentNode.childNodes].indexOf(ce) + 1];
        return [n, vis];
      }
      vis -= len; last = n;
    }
    return last ? [last, last.nodeValue.length] : [blk, 0];
  }
  function setCaretMd([a, b]) {
    const r = document.createRange();
    try { r.setStart(...domAt(a)); r.setEnd(...domAt(b === undefined ? a : b)); } catch (_) { return; }
    const s = getSelection(); s.removeAllRanges(); s.addRange(r);
  }
  function shownOffset() {  // the caret as a count of the words shown before it, over the whole surface
    const s = getSelection();
    if (!s.rangeCount || !surface.contains(s.anchorNode)) return null;
    const r = document.createRange(); r.setStart(surface, 0);
    try { r.setEnd(s.anchorNode, s.anchorOffset); } catch (_) { return null; }
    const f = r.cloneContents(); f.querySelectorAll(".box,.callout-title").forEach((x) => x.remove());
    return f.textContent.length;
  }
  function setShownOffset(vis) {
    const walk = document.createTreeWalker(surface, NodeFilter.SHOW_TEXT,
      { acceptNode: (n) => (n.parentNode.closest(".box,.callout-title,[contenteditable=false]") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT) });
    let last = null;
    for (let n; (n = walk.nextNode());) {
      if (vis <= n.nodeValue.length) { const r = document.createRange(); r.setStart(n, vis); r.collapse(true);
        const s = getSelection(); s.removeAllRanges(); s.addRange(r); return; }
      vis -= n.nodeValue.length; last = n;
    }
    const r = document.createRange();
    if (last) r.setStart(last, last.nodeValue.length); else r.setStart(surface, 0);
    r.collapse(true);
    const s = getSelection(); s.removeAllRanges(); s.addRange(r);
  }

  // ---- typing in the visual view
  const cmd = (name, arg) => { surface.focus(); document.execCommand(name, false, arg); syncSurface(); refreshBar(); };
  const inTag = (re) => {
    const s = getSelection();
    let n = s.rangeCount ? s.anchorNode : null;
    while (n && n !== surface) { if (n.nodeType === 1 && re.test(n.tagName)) return n; n = n.parentNode; }
    return null;
  };
  const SHORT = { "#": "h2", "##": "h2", "###": "h3", "####": "h4", "-": "ul", "*": "ul", "1.": "ol", ">": "quote",
    "```": "pre", "[]": "task", "[ ]": "task" };
  function onVInput(ev) {
    if (composing || stopped) return;
    {  // a place-holding space goes once something is typed beside it (or Enter would split the block before it)
      const s = getSelection(), n = s.anchorNode;
      if (n && n.nodeType === 3 && n.nodeValue.length > 1 && n.nodeValue.includes("\u200b")) {
        const at = s.anchorOffset - (n.nodeValue.slice(0, s.anchorOffset).match(/\u200b/g) || []).length;
        n.nodeValue = n.nodeValue.replace(/\u200b/g, "");
        if (n.nodeValue) { const r = document.createRange(); r.setStart(n, Math.min(at, n.nodeValue.length)); r.collapse(true); s.removeAllRanges(); s.addRange(r); }
      }
    }
    if (surface.firstChild && surface.firstChild.nodeType === 3 && surface.firstChild.nodeValue.trim())
      document.execCommand("formatBlock", false, "p");  // typed into the empty page: a paragraph
    if (ev && ev.inputType === "insertText" && ev.data === " ") {  // markdown typed at the start of a line formats it
      const s = getSelection(), n = s.anchorNode;
      if (n && n.nodeType === 3 && !inTag(/^(LI|PRE|TD|TH)$/)) {
        const before = n.nodeValue.slice(0, s.anchorOffset).replace(/ /g, " "), key = before.trim();
        const blk = blockOf(n), first = blk && blk.tagName === "P" && blk.firstChild === n;
        if (first && before === key + " " && SHORT[key]) {
          n.nodeValue = n.nodeValue.slice(s.anchorOffset) || "​";
          const r = document.createRange(); r.setStart(n, 0); r.collapse(true); s.removeAllRanges(); s.addRange(r);
          act(SHORT[key]);
          return;
        }
      }
    }
    syncSurface();
    if (ev && ev.inputType === "insertText" && ev.data === "/") vSlash();
    else if (vMenu) renderMenu();
  }
  function onVKey(ev) {
    if (vMenu && menuKey(ev)) return;
    const mod = ev.ctrlKey || ev.metaKey;
    if (mod && ev.key.toLowerCase() === "k") { ev.preventDefault(); openAsk("link"); return; }
    if (ev.key === "[" && !mod) {  // [[ links a page
      const s = getSelection(), n = s.anchorNode;
      if (n && n.nodeType === 3 && n.nodeValue.slice(0, s.anchorOffset).endsWith("[")) {
        ev.preventDefault(); document.execCommand("delete"); openAsk("page"); return;
      }
    }
    if (ev.key === "Tab") {
      const cell = inTag(/^(TD|TH)$/);
      if (cell) { ev.preventDefault(); nextCell(cell, ev.shiftKey); return; }
    }
    if (ev.key === "Enter" && !ev.shiftKey && !mod) {
      const pre = inTag(/^PRE$/);
      if (pre) {
        ev.preventDefault();
        const s = getSelection(), n = s.anchorNode, at = s.anchorOffset;
        const atEnd = n && n.nodeType === 3 && at === n.nodeValue.length && /\n​?$/.test(pre.textContent) && !n.nextSibling;
        if (atEnd) {  // Enter on an empty last line leaves the code block
          n.nodeValue = n.nodeValue.replace(/\n​?$/, "");
          const p = el("p", {}, el("br")); pre.after(p);
          const r = document.createRange(); r.setStart(p, 0); r.collapse(true); s.removeAllRanges(); s.addRange(r);
        } else document.execCommand("insertText", false, "\n");
        syncSurface();
      }
    }
  }
  function onVClick(ev) {
    const box = ev.target.closest(".box");
    if (box && surface.contains(box)) {
      const li = box.closest("li");
      li.classList.toggle("done"); decorate(li.parentNode);
      syncSurface(); return;
    }
    const title = ev.target.closest(".callout-title");
    if (title && surface.contains(title)) {
      const aside = title.closest("aside"), k = KINDS.find((x) => aside.classList.contains(x)) || "note";
      const nk = KINDS[(KINDS.indexOf(k) + 1) % KINDS.length];
      aside.classList.remove(k); aside.classList.add(nk); title.textContent = KIND_WORD[nk];
      syncSurface(); announce("A " + KIND_WORD[nk].toLowerCase() + " panel");
    }
  }
  function nextCell(cell, back) {
    const cells = [...cell.closest("table").querySelectorAll("th,td")];
    let i = cells.indexOf(cell) + (back ? -1 : 1);
    if (i >= cells.length) {  // Tab in the last cell: a new row
      const row = cell.closest("tr"), fresh = el("tr", {}, ...[...row.children].map(() => el("td", {}, el("br"))));
      (row.parentNode.tagName === "THEAD" ? cell.closest("table").tBodies[0] || cell.closest("table").createTBody() : row.parentNode).append(fresh);
      syncSurface();
      i = cells.length;
      cells.push(...fresh.children);
    }
    const t = cells[Math.max(0, i)];
    const r = document.createRange(); r.selectNodeContents(t); r.collapse(false);
    const s = getSelection(); s.removeAllRanges(); s.addRange(r);
  }
  // a block after the one the caret is in (or instead of it, when it is empty), with the caret in ``focus``
  function putBlock(node, focus) {
    const s = getSelection();
    let blk = s.rangeCount && surface.contains(s.anchorNode) ? blockOf(s.anchorNode) : surface.lastElementChild;
    if (blk && blk.nodeType !== 1) blk = null;
    if (blk && blk.tagName === "P" && !blk.textContent.replace(/​/g, "").trim() && !blk.querySelector("[data-mention]")) blk.replaceWith(node);
    else if (blk) blk.after(node);
    else surface.append(node);
    decorate(node);
    const r = document.createRange();
    const at = focus || node;
    r.selectNodeContents(at); r.collapse(true);
    s.removeAllRanges(); s.addRange(r);
    syncSurface();
  }
  function makeTask() {
    let li = inTag(/^LI$/);
    if (!li) { document.execCommand("insertUnorderedList"); li = inTag(/^LI$/); }
    if (!li) return;
    if (li.classList.contains("task")) { li.classList.remove("task", "done"); li.querySelector(":scope > .box")?.remove(); }
    else { li.classList.add("task"); decorate(li.parentNode); }
    syncSurface();
  }
  const PRE_EMPTY = "​";
  function act(what) {  // the visual view's insertions and block styles
    surface.focus();
    if (what === "h2" || what === "h3" || what === "h4") cmd("formatBlock", `<${what}>`);
    else if (what === "p") {
      if (inTag(/^(UL|OL)$/)) cmd(inTag(/^OL$/) ? "insertOrderedList" : "insertUnorderedList");
      cmd("formatBlock", "<p>");
    } else if (what === "quote") cmd("formatBlock", "<blockquote>");
    else if (what === "pre") {
      const blk = blockOf(getSelection().anchorNode);
      if (blk && blk.tagName === "P" && blk.textContent.replace(/​/g, "").trim()) cmd("formatBlock", "<pre>");
      else { const code = el("code", {}, PRE_EMPTY); putBlock(el("pre", {}, code), code); }
    }
    else if (what === "ul") cmd("insertUnorderedList");
    else if (what === "ol") cmd("insertOrderedList");
    else if (what === "task") makeTask();
    else if (what === "hr") {  // a rule, and a paragraph after it to go on in
      const hr = el("hr"), p = el("p", {}, el("br"));
      putBlock(hr); hr.after(p);
      const r = document.createRange(); r.setStart(p, 0); r.collapse(true);
      const s = getSelection(); s.removeAllRanges(); s.addRange(r);
      syncSurface();
    }
    else if (what === "table") {
      const first = el("td", {}, el("br"));
      putBlock(el("table", {}, el("thead", {}, el("tr", {}, el("th", {}, "Column"), el("th", {}, "Column"))),
        el("tbody", {}, el("tr", {}, first, el("td", {}, el("br"))))), first);
    } else if (KINDS.includes(what)) {
      const p = el("p", {}, el("br"));
      putBlock(el("aside", { class: "callout " + what, role: "note" }, el("p", { class: "callout-title" }, KIND_WORD[what]), p), p);
    } else if (what === "at") { cmd("insertText", (/\S$/.test(textBefore()) ? " " : "") + "@"); }
    else if (what === "page" || what === "link") openAsk(what);
  }
  const textBefore = () => { const s = getSelection(), n = s.anchorNode; return n && n.nodeType === 3 ? n.nodeValue.slice(0, s.anchorOffset) : ""; };
  function insert(what) {  // a toolbar button, in either view
    if (mode === "visual") { act(what); return; }
    const it = SLASH.find((x) => x.act === what);
    area.focus();
    if (what === "ul" || what === "ol" || what === "task") { linePrefix(it.md); return; }
    if (what === "link") { link(); return; }
    const a = area.selectionStart, s = lineStart(a), blockish = !["at", "page"].includes(what);
    const words = (blockish && a > s ? "\n\n" : "") + it.md;
    replace(a, area.selectionEnd, words);
    if (it.back) { const c = a + words.length - it.back; area.setSelectionRange(c, c); }
    if (what === "at") area.dispatchEvent(new Event("input", { bubbles: true }));
  }
  function inlineMark(mark) {
    if (mode === "code") { area.focus(); wrapSel(mark); return; }
    if (mark === "**") cmd("bold");
    else if (mark === "*") cmd("italic");
    else if (mark === "~~") cmd("strikeThrough");
    else {
      const t = getSelection().toString().replace(/[`\n]/g, "");
      cmd("insertHTML", "<code>" + MD.esc(t || "code") + "</code>​");
    }
  }
  function blockStyle(v) {
    if (mode === "code") {
      area.focus();
      if (v === "pre") { insert("pre"); return; }
      linePrefix({ p: "", h2: "## ", h3: "### ", h4: "#### ", quote: "> " }[v]);
      return;
    }
    act(v);
  }
  function refreshBar() {
    if (mode !== "visual") return;
    for (const b of wrap.querySelectorAll("[data-mark]")) {
      let on = false;
      try { on = document.queryCommandState(b.dataset.mark); } catch (_) { on = false; }
      b.setAttribute("aria-pressed", String(on));
    }
    const t = inTag(/^(H2|H3|H4|BLOCKQUOTE|PRE)$/);
    styleSel.value = t ? ({ BLOCKQUOTE: "quote" }[t.tagName] || t.tagName.toLowerCase()) : "p";
  }
  // a paste or a drop goes through markdown: what can't be said in it keeps only its words
  function insertFrom(dt) {
    const html = dt.getData("text/html"), plain = dt.getData("text/plain");
    let md = plain;
    if (html) md = MD.toMd(new DOMParser().parseFromString(html, "text/html").body);
    if (!md) return;
    if (!html && !/\n/.test(md)) document.execCommand("insertText", false, md);
    else document.execCommand("insertHTML", false, MD.toHtml(md, titles));
    syncSurface();
  }

  // ---- asking for an address or a page: a small bar under the toolbar, never a browser dialog
  let saved = null, askKind = "";
  function openAsk(kind) {
    const s = getSelection();
    saved = s.rangeCount && surface.contains(s.anchorNode) ? s.getRangeAt(0).cloneRange() : null;
    askKind = kind;
    askLabel.textContent = kind === "link" ? "Link to (https://…, mailto: or a page in Nova)" : LINK_ASK;
    askIn.setAttribute("aria-label", askLabel.textContent);
    if (linking) linking.open(kind === "page");
    askIn.value = kind === "link" ? "https://" : "";
    ask.hidden = false; askIn.focus(); askIn.select();
  }
  function closeAsk(quiet) {
    if (!ask || ask.hidden) return;
    ask.hidden = true; askHint.textContent = "";
    if (quiet) return;
    surface.focus();
    if (saved) { const s = getSelection(); s.removeAllRanges(); s.addRange(saved); }
  }
  function finishAsk() {
    const v = askIn.value.trim();
    if (!v) { closeAsk(); return; }
    if (askKind === "link") {
      if (!/^(https?:\/\/[^\s"'<>\\]+|mailto:[^\s"'<>\\]+|\/(?![\/\\])[^\s"'<>\\]*)$/i.test(v)) {
        askHint.textContent = "Use an address starting https://, mailto: or / (a page in Nova)."; return;
      }
      closeAsk();
      if (saved && !saved.collapsed) cmd("createLink", v);
      else cmd("insertHTML", `<a href="${MD.esc(v)}">${MD.esc(v)}</a>​`);
    } else {
      const src = v.replace(/[\[\]\n|]/g, "").slice(0, 200);
      closeAsk();
      cmd("insertHTML", mentionHtml(src, titles[src]));
    }
  }

  // ---- the slash menu, in either view
  let menuAt = -1, menuIdx = 0, menuItems = SLASH, vMenu = null;  // vMenu: the "/" typed in the visual view
  function ensureMenu() {
    if (!menu) {
      menu = el("ul", { class: "live-menu slash-menu", role: "listbox", id: "live-menu", "aria-label": "Insert", hidden: true });
      document.body.append(menu);
    }
  }
  function openMenu(fromButton) {
    ensureMenu();
    if (mode === "visual") {
      if (fromButton) { surface.focus(); const s = getSelection();
        if (!s.rangeCount || !surface.contains(s.anchorNode)) setCaretMd([text.length, text.length]);
        document.execCommand("insertText", false, (/\S$/.test(textBefore()) ? " " : "") + "/"); }
      return;  // the input it makes opens the menu
    }
    if (fromButton) {  // the toolbar's "Insert…": as if / were typed on a new line
      area.focus();
      const at = area.selectionStart, s = lineStart(at);
      replace(at, at, (at > s ? "\n" : "") + "/");
    }
    menuAt = area.selectionStart - 1;
    menuIdx = 0;
    renderMenu();
  }
  function vSlash() {  // "/" at the start of a block, or after a space
    const s = getSelection(), n = s.anchorNode;
    if (!n || n.nodeType !== 3) return;
    const before = n.nodeValue.slice(0, s.anchorOffset - 1).replace(/[ ​]/g, " ");
    if (before && !/\s$/.test(before)) return;
    ensureMenu();
    vMenu = { node: n, at: s.anchorOffset - 1 };
    menuIdx = 0;
    renderMenu();
  }
  function menuQuery() {
    if (vMenu) {
      const s = getSelection();
      if (s.anchorNode !== vMenu.node || vMenu.node.nodeValue[vMenu.at] !== "/" || s.anchorOffset <= vMenu.at) return null;
      return vMenu.node.nodeValue.slice(vMenu.at + 1, s.anchorOffset);
    }
    if (area.value[menuAt] !== "/" || area.selectionStart <= menuAt) return null;
    return area.value.slice(menuAt + 1, area.selectionStart);
  }
  function renderMenu() {
    const q0 = menuQuery();
    if (q0 === null || /\s/.test(q0) || q0.length > 24) { closeMenu(); return; }
    const q = q0.toLowerCase();
    menuItems = SLASH.filter((x) => (x.label + " " + x.keys).toLowerCase().includes(q));
    if (!menuItems.length) { closeMenu(); return; }
    menuIdx = Math.min(menuIdx, menuItems.length - 1);
    menu.replaceChildren(...menuItems.map((x, i) => el("li", { role: "option", id: "live-opt-" + i,
      "aria-selected": i === menuIdx ? "true" : "false", onmousedown: (ev) => { ev.preventDefault(); menuIdx = i; choose(); } },
      icon(x.act === "h2" || x.act === "h3" ? "page" : ICON[x.act] ? x.act : KINDS.includes(x.act) ? "note" : x.act === "quote" ? "note" : "slash"),
      el("span", {}, x.label))));
    let top, left;
    if (vMenu) {
      const r = document.createRange(); r.setStart(vMenu.node, vMenu.at); r.collapse(true);
      const b = r.getClientRects()[0] || vMenu.node.parentNode.getBoundingClientRect();
      top = b.bottom + 6; left = b.left;
    } else {
      const r = caretBox(area, mirror, area.selectionStart), b = area.getBoundingClientRect();
      top = b.top + r.top + r.h + 4; left = b.left + r.left;
    }
    menu.hidden = false;
    const h = menu.offsetHeight, w = menu.offsetWidth;
    if (top + h > innerHeight - 8) top = Math.max(8, top - h - 30);
    menu.style.top = top + "px";
    menu.style.left = Math.max(8, Math.min(left, innerWidth - w - 8)) + "px";
    const host = vMenu ? surface : area;
    host.setAttribute("aria-controls", "live-menu");
    host.setAttribute("aria-activedescendant", "live-opt-" + menuIdx);
    announce(menuItems.length + " choices: " + menuItems[menuIdx].label);
  }
  function closeMenu() {
    if (menu) menu.hidden = true;
    menuAt = -1; vMenu = null;
    area && area.removeAttribute("aria-activedescendant");
    surface && surface.removeAttribute("aria-activedescendant");
  }
  function choose() {
    const it = menuItems[menuIdx];
    if (vMenu) {
      const { node, at } = vMenu, s = getSelection(), end = s.anchorOffset;
      closeMenu();
      const r = document.createRange(); r.setStart(node, at); r.setEnd(node, end);
      s.removeAllRanges(); s.addRange(r);
      document.execCommand("delete");
      act(it.act);
      return;
    }
    const from = menuAt, to = area.selectionStart;
    closeMenu();
    replace(from, to, it.md);
    if (it.back) { const c = from + it.md.length - it.back; area.setSelectionRange(c, c); }
    area.focus();
    if (it.act === "at") area.dispatchEvent(new Event("input", { bubbles: true }));
  }
  function menuKey(ev) {
    if (!menu || menu.hidden) return false;
    if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
      ev.preventDefault();
      menuIdx = (menuIdx + (ev.key === "ArrowDown" ? 1 : menuItems.length - 1)) % menuItems.length;
      renderMenu(); return true;
    }
    if (ev.key === "Enter" || ev.key === "Tab") { ev.preventDefault(); choose(); return true; }
    if (ev.key === "Escape") { ev.preventDefault(); closeMenu(); return true; }
    return false;
  }

  // ---- sending: one operation in flight, the rest gathered until it is acknowledged
  async function flush() {
    if (sending || inflight || !buffer || stopped) return;
    inflight = buffer; buffer = null; inflightCid = newCid();
    sending = true;
    setStatus("Saving…");
    for (let tries = 0; !stopped; tries++) {
      try {
        await call("POST", base + "/ops", { cid: inflightCid, base: seq, op: inflight,
          caret: buffer ? undefined : caretMd() });
        break;
      } catch (err) {
        if (err.status === 403 || err.status === 404 || err.status === 422) { stop(err.message); break; }
        setStatus("Not connected: trying again", "warn");  // the same id again: the server keeps it once
        await sleep(Math.min(8000, 500 * 2 ** tries));
      }
    }
    sending = false;
  }
  function receive(o) {
    if (o.seq <= seq) return;
    if (editing && mode === "visual") syncSurface();  // what was typed here first, so it is transformed with the rest
    if (inflight && o.cid === inflightCid) {  // ours, numbered
      seq = o.seq; inflight = null; inflightCid = null;
      if (buffer) flush(); else setStatus("Saved");
      return;
    }
    let op = o.op;
    if (inflight) [inflight, op] = OT.transform(inflight, op);
    if (buffer) [buffer, op] = OT.transform(buffer, op);
    const old = text;
    text = OT.apply(op, text);
    seq = o.seq;
    if (editing && mode === "code") {
      const a = OT.transformIndex(op, area.selectionStart, true), b = OT.transformIndex(op, area.selectionEnd, true);
      const top = area.scrollTop;
      area.value = text;
      area.setSelectionRange(a, b);
      area.scrollTop = top;
      drawCarets();
    } else if (editing) {
      patchSurface(op, text);
      drawCarets();
    } else {
      rendered = patch(article, old, text, titles, rendered);
    }
  }

  // ---- presence
  let caretTimer = null, lastCaret = "";
  function sendCaretSoon() {
    if (menuAt >= 0) renderMenu();
    clearTimeout(caretTimer);
    caretTimer = setTimeout(() => {
      if (!editing || inflight || buffer) return;
      const [a, b] = caretMd(), k = a + ":" + b;
      if (k === lastCaret) return;
      lastCaret = k;
      call("POST", base + "/caret", { at: a, end: b, seq }).catch(() => {});
    }, 250);
  }
  function drawCarets() {
    if (!editing || !lastMembers) return;
    carets.replaceChildren(); vcarets.replaceChildren();
    const box = surfWrap.getBoundingClientRect();
    for (const m of lastMembers) {
      if (m.id === cfg.me || typeof m.caret !== "number") continue;
      let at = m.caret;
      if (inflight) at = OT.transformIndex(inflight, at);
      if (buffer) at = OT.transformIndex(buffer, at);
      at = Math.min(at, text.length);
      const c = cfg.colors[m.color % cfg.colors.length];
      let pos;
      if (mode === "code") {
        const r = caretBox(area, mirror, at);
        if (r.top < -r.h || r.top > area.clientHeight) continue;
        pos = { top: r.top, left: r.left, h: r.h, host: carets };
      } else {
        const r = document.createRange();
        try { r.setStart(...domAt(at)); r.collapse(true); } catch (_) { continue; }
        let b = r.getClientRects()[0];
        if (!b) { const n = r.startContainer.nodeType === 1 ? r.startContainer : r.startContainer.parentNode; b = n.getBoundingClientRect(); }
        pos = { top: b.top - box.top, left: b.left - box.left, h: b.height || 22, host: vcarets };
      }
      pos.host.append(el("span", { class: "live-caret", style: `top:${pos.top}px;left:${pos.left}px;height:${pos.h}px;--c:${c}` },
        el("span", { class: "live-caret-name" }, m.name)));
    }
  }
  function people(members) {
    const before = new Map((lastMembers || []).map((m) => [m.id, m.name]));
    const after = new Map(members.map((m) => [m.id, m.name]));
    if (lastMembers) {
      for (const [id, n] of after) if (!before.has(id) && id !== cfg.me) announce(n + " started editing");
      for (const [id, n] of before) if (!after.has(id) && id !== cfg.me) announce(n + " stopped editing");
    }
    lastMembers = members;
    if (faceHost) faceHost.replaceChildren(faces(members, cfg, cfg.me));
    const others = members.filter((m) => m.id !== cfg.me);
    if (nowBar) {
      nowBar.hidden = !others.length;
      if (others.length) {
        const names = others.map((m) => m.name);
        const words = names.length === 1 ? names[0] : names.slice(0, -1).join(", ") + " and " + names[names.length - 1];
        nowBar.replaceChildren(faces(others, cfg, cfg.me), " ", el("b", {}, words),
          (others.length === 1 ? " is" : " are") + (editing ? " editing with you." : " editing this page now."));
      }
    }
    drawCarets();
  }

  // ---- the stream of news
  async function loop() {
    let fails = 0;
    while (!stopped) {
      try {
        const r = await call("GET", `${base}/poll?since=${seq}&pv=${pv}`);
        fails = 0;
        if (r.ended) { ended(r); return; }
        if (r.reset) { start(r); continue; }
        for (const o of r.ops) receive(o);
        pv = r.pv;
        people(r.members || []);
        if (editing && !inflight && !buffer) setStatus(r.dirty ? "Saved for everyone" : "Saved");
      } catch (err) {
        if (err.status === 403) { stop(err.message); return; }
        fails++;
        if (editing) setStatus("Not connected: trying again", "warn");
        if (fails === 2) announce("Connection lost; trying again");
        await sleep(Math.min(10000, 1000 * fails));
      }
    }
  }
  function start(st) {
    state = st; text = st.text; seq = st.seq; pv = st.pv;
    inflight = buffer = null; inflightCid = null;
    rendered = null;
    if (editing) { if (mode === "code") area.value = text; else renderSurface(text); }
    people(st.members || []);
  }
  function readOnly() { area.readOnly = true; surface.setAttribute("contenteditable", "false"); }
  function ended(r) {
    stopped = true;
    if (editing) {
      setStatus("Editing ended", "warn");
      canvas.prepend(el("div", { class: "flash warning live-flash", role: "alert" }, el("p", {}, "Editing ended: " + r.ended + ". "),
        el("p", {}, "What you see here is kept below; copy anything you need, then reload.")));
      readOnly();
      return;
    }
    if (!editing) location.reload();
  }
  function stop(why) {
    stopped = true;
    setStatus("Not saved", "error");
    if (wrap) {
      canvas.prepend(el("div", { class: "flash error live-flash", role: "alert" }, el("p", {}, why),
        el("p", {}, "Your last change was not kept. Copy what you need, then reload the page.")));
      readOnly();
    }
    announce(why);
  }

  // ---- the title, saved as it is typed (a version of the record of its own)
  function growTitle() {
    if (!titleIn) return;
    titleIn.style.height = "auto";
    titleIn.style.height = titleIn.scrollHeight + "px";
  }
  let savedTitle = cfg.title;
  async function saveTitle() {
    clearTimeout(saveTitle.t);
    if (!titleIn) return;
    const v = titleIn.value.trim();
    if (!v || v === savedTitle) return;
    setStatus("Saving…");
    try {
      const r = await call("POST", `/api/records/${cfg.ref}/title`, { title: v });
      savedTitle = v;
      const w = wrap.querySelector(".live-where-t"); if (w) w.textContent = r.title || v;
      setStatus("Saved");
    } catch (err) { setStatus("Title not saved: " + err.message, "error"); }
  }

  async function edit() {
    if (editing) return;
    let st;
    try { st = await call("POST", base + "/join"); } catch (err) { announce(err.message); return; }
    if (st.mode !== "edit") { announce(st.why || "You may not edit this page."); return; }
    editing = true;
    build();
    start(st);
    setMode(mode, false);
    if (mode === "visual") { surface.focus(); setCaretMd([0, 0]); } else { area.focus(); area.setSelectionRange(0, 0); }
    setStatus("Saved");
    announce((st.members.length > 1 ? "Editing with " + st.members.filter((m) => m.id !== cfg.me).map((m) => m.name).join(", ")
      : "Editing") + ". Press " + (cfg.publish ? cfg.publish.label : "Update") + " when finished.");
    document.querySelectorAll("[data-live-edit]").forEach((b) => { b.hidden = true; });
    if (!polling) { polling = true; loop(); }
  }
  async function settle() {
    if (mode === "visual") syncSurface();
    await saveTitle();
    for (let i = 0; i < 40 && (inflight || buffer) && !stopped; i++) await sleep(150);
  }
  async function finish(move) {
    await settle();
    stopped = true;
    try { await call("POST", base + "/done"); } catch (_) { /* the server saves when the session goes quiet */ }
    if (move) {  // and then the move (Publish): the same form the page's own button sends
      const f = el("form", { method: "post", action: cfg.url + "/move", hidden: true }, el("input", { type: "hidden", name: "to", value: move.to }));
      document.body.append(f); f.submit(); return;
    }
    NovaPfx.go(cfg.url);
  }
  async function close() {
    await settle();
    stopped = true;
    try { await call("POST", base + "/leave"); } catch (_) { /* it times out */ }
    NovaPfx.go(cfg.url);
  }
  window.addEventListener("pagehide", () => {
    if (editing && !stopped) navigator.sendBeacon(base + "/leave", new Blob(["{}"], { type: "text/plain" }));
  });

  let polling = false;
  document.querySelectorAll("[data-live-edit]").forEach((b) => b.addEventListener("click", (ev) => {
    ev.preventDefault(); edit();
  }));
  if (cfg.may && /[?&]edit=1/.test(location.search) === false && location.hash === "#live") edit();
  if (cfg.active) {  // someone is in it now: follow along as they type
    call("GET", base + "/state").then((st) => {
      if (editing || !st.active) return;
      const old = text;
      start(st);
      rendered = patch(article, old, text, titles, null);
      polling = true; loop();
    }).catch(() => {});
  }
}

// ---- comments on words of the page
let quotesOn = null;
function comments(article) {
  const form = document.getElementById("c-new");
  if (!form) return;
  const plainOf = () => article.textContent.replace(/\s+/g, " ");
  const flash = (el) => { el.classList.add("active"); setTimeout(() => el.classList.remove("active"), 2000); };
  // mark what each open comment is about, where it still is (again for the threads that came since, ``PH.said``)
  quotesOn = (root) => {
    for (const q of root.querySelectorAll(".thread:not(.resolved) .c-quote[data-quote]:not(.gone)")) {
      const id = q.closest("[data-comment]").dataset.comment;
      const words = () => article.querySelector('mark.c-mark[data-for="' + id + '"]');
      if (!words()) highlight(article, q.dataset.quote, q.dataset.before, id);
      // the words a comment is on link up to where they stand in the text
      const up = () => { const m = words(); if (m) { m.scrollIntoView({ block: "center", behavior: "smooth" }); flash(m); } };
      if (words()) {
        q.classList.add("up"); q.tabIndex = 0; q.setAttribute("role", "link"); q.title = "Show these words in the text";
        q.addEventListener("click", up);
        q.addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); up(); } });
      }
    }
  };
  quotesOn(document);
  // a marked passage, clicked, takes you to its comment below the text
  article.addEventListener("click", (ev) => {
    const m = ev.target.closest("mark.c-mark");
    if (!m) return;
    const t = document.getElementById(m.dataset.for);
    if (t) { t.scrollIntoView({ block: "center", behavior: "smooth" }); flash(t); t.querySelector("summary, button")?.focus({ preventScroll: true }); }
  });
  const pop = el("button", { type: "button", class: "c-pop primary", hidden: true }, "Comment");
  document.body.append(pop);
  let pending = null;
  function check() {
    const s = getSelection();
    if (!s.rangeCount || s.isCollapsed || !article.contains(s.anchorNode) || !article.contains(s.focusNode) || article.hidden) {
      pop.hidden = true; return;
    }
    const quote = s.toString().replace(/\s+/g, " ").trim();
    if (!quote || quote.length > 500) { pop.hidden = true; return; }
    const r = s.getRangeAt(0), pre = document.createRange();
    pre.selectNodeContents(article); pre.setEnd(r.startContainer, r.startOffset);
    const all = plainOf(), at = pre.toString().replace(/\s+/g, " ").length;
    pending = { quote, before: all.slice(Math.max(0, at - 40), at), after: all.slice(at + quote.length, at + quote.length + 40) };
    const box = r.getBoundingClientRect();
    pop.style.top = (window.scrollY + box.bottom + 6) + "px";
    pop.style.left = (window.scrollX + Math.max(8, Math.min(box.left, innerWidth - 120))) + "px";
    pop.hidden = false;
  }
  document.addEventListener("selectionchange", () => { clearTimeout(check.t); check.t = setTimeout(check, 200); });
  pop.addEventListener("mousedown", (ev) => ev.preventDefault());
  pop.addEventListener("click", () => {
    if (!pending) return;
    for (const k of ["quote", "before", "after"]) form.elements[k].value = pending[k];
    const on = form.querySelector(".c-on");
    on.textContent = "On: “" + pending.quote + "”"; on.hidden = false;
    form.querySelector("label").firstElementChild.textContent = "Your comment";
    form.querySelector("[data-c-cancel]").hidden = false;
    pop.hidden = true;
    form.scrollIntoView({ block: "center" });
    form.elements.body.focus();
  });
  form.querySelector("[data-c-cancel]").addEventListener("click", (ev) => {
    for (const k of ["quote", "before", "after"]) form.elements[k].value = "";
    form.querySelector(".c-on").hidden = true; ev.target.hidden = true;
    form.querySelector("label").firstElementChild.textContent = "Comment on the page";
  });
}
// ---- @ to mention a person or an agent: a list of members, agents marked, and who may not read the record said
let atN = 0;
function atPicker(area, ref, place) {  // place(menu): where the list goes, if not under the box
  if (!area || area.dataset.atReady) return;
  area.dataset.atReady = "1";
  const id = "at-menu-" + (++atN);
  const menu = el("ul", { class: "live-menu at-menu", role: "listbox", id, "aria-label": "Mention", hidden: true });
  const say = el("p", { class: "visually-hidden", "aria-live": "polite" });
  area.after(menu, say);
  // the box stays a text box (a textarea is not a combobox): it names the list it controls, whether it is open, and the option it is on
  area.setAttribute("aria-autocomplete", "list"); area.setAttribute("aria-haspopup", "listbox");
  area.setAttribute("aria-expanded", "false"); area.setAttribute("aria-controls", id);
  if (getComputedStyle(area.parentNode).position === "static") area.parentNode.style.position = "relative";
  let at = -1, idx = 0, rows = [], asked = 0;
  const query = () => area.value.slice(at + 1, area.selectionStart);
  function close() { menu.hidden = true; at = -1; area.removeAttribute("aria-activedescendant"); area.setAttribute("aria-expanded", "false"); }
  async function look() {
    const v = area.value, c = area.selectionStart, m = /(^|[\s(])@([a-z0-9_.-]{0,40})$/i.exec(v.slice(0, c));
    if (!m) { close(); return; }
    at = c - m[2].length - 1;
    const n = ++asked;
    let got;
    try { got = await call("GET", "/api/mentions/candidates?ref=" + encodeURIComponent(ref) + "&q=" + encodeURIComponent(m[2])); }
    catch (_) { close(); return; }
    if (n !== asked || at < 0) return;
    rows = got.members || [];
    if (!rows.length) { close(); return; }
    idx = Math.max(0, rows.findIndex((r) => r.may_read));
    draw();
  }
  function draw() {
    menu.replaceChildren(...rows.map((r, i) => el("li", { role: "option", id: id + "-" + i,
      "aria-selected": i === idx ? "true" : "false", "aria-disabled": r.may_read ? "false" : "true",
      class: r.may_read ? "" : "off", onmousedown: (ev) => { ev.preventDefault(); idx = i; pick(); } },
      el("b", {}, r.name), " ", el("span", { class: "muted" }, "@" + r.id),
      r.kind === "agent" ? el("span", { class: "badge agent" }, "agent") : "",
      r.may_read ? "" : el("small", { class: "muted at-why" }, " " + r.why))));
    menu.hidden = false;
    if (place) place(menu);
    else { menu.style.top = (area.offsetTop + area.offsetHeight + 2) + "px"; menu.style.left = area.offsetLeft + "px"; }
    area.setAttribute("aria-expanded", "true");
    area.setAttribute("aria-activedescendant", id + "-" + idx);
    const r = rows[idx];
    say.textContent = rows.length + " members. " + r.name + (r.kind === "agent" ? ", agent" : "") + (r.may_read ? "" : ", " + r.why);
  }
  function pick() {
    const r = rows[idx];
    if (!r) return;
    if (!r.may_read) { say.textContent = r.why + ": not mentioned."; return; }
    const from = at, to = area.selectionStart;
    close();
    area.setRangeText("@" + r.id + " ", from, to, "end");
    area.dispatchEvent(new Event("input", { bubbles: true }));
    area.focus();
  }
  area.addEventListener("input", () => { clearTimeout(look.t); look.t = setTimeout(look, 120); });
  area.addEventListener("blur", () => setTimeout(close, 150));
  area.addEventListener("keydown", (ev) => {
    if (menu.hidden) return;
    if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
      idx = (idx + (ev.key === "ArrowDown" ? 1 : rows.length - 1)) % rows.length; draw();
    } else if (ev.key === "Enter" || ev.key === "Tab") { pick(); }
    else if (ev.key === "Escape") { close(); }
    else return;
    ev.preventDefault(); ev.stopImmediatePropagation();
  }, true);
}
// the same in the visual editor: "@" and a few letters in the text, the list at the caret, "@id " put in its place
function atPickerCE(host, ref) {
  const id = "at-menu-" + (++atN);
  const menu = el("ul", { class: "live-menu at-menu at-float", role: "listbox", id, "aria-label": "Mention", hidden: true });
  const say = el("p", { class: "visually-hidden", "aria-live": "polite" });
  (host.closest("dialog") || document.body).append(menu, say);  // (in a dialog, outside it the list could not be reached)
  host.setAttribute("aria-autocomplete", "list"); host.setAttribute("aria-haspopup", "listbox"); host.setAttribute("aria-controls", id);
  let spot = null, idx = 0, rows = [], asked = 0;
  function close() { menu.hidden = true; spot = null; host.removeAttribute("aria-activedescendant"); }
  async function look() {
    const s = getSelection(), n = s.anchorNode;
    if (!s.isCollapsed || !n || n.nodeType !== 3 || !host.contains(n) || n.parentNode.closest("pre,code")) { close(); return; }
    const m = /(^|[\s(\u00a0\u200b])@([a-z0-9_.-]{0,40})$/i.exec(n.nodeValue.slice(0, s.anchorOffset));
    if (!m) { close(); return; }
    spot = { node: n, from: s.anchorOffset - m[2].length - 1 };
    const k = ++asked;
    let got;
    try { got = await call("GET", "/api/mentions/candidates?ref=" + encodeURIComponent(ref) + "&q=" + encodeURIComponent(m[2])); }
    catch (_) { close(); return; }
    if (k !== asked || !spot) return;
    rows = got.members || [];
    if (!rows.length) { close(); return; }
    idx = Math.max(0, rows.findIndex((r) => r.may_read));
    draw();
  }
  function draw() {
    menu.replaceChildren(...rows.map((r, i) => el("li", { role: "option", id: id + "-" + i,
      "aria-selected": i === idx ? "true" : "false", "aria-disabled": r.may_read ? "false" : "true",
      class: r.may_read ? "" : "off", onmousedown: (ev) => { ev.preventDefault(); idx = i; pick(); } },
      el("b", {}, r.name), " ", el("span", { class: "muted" }, "@" + r.id),
      r.kind === "agent" ? el("span", { class: "badge agent" }, "agent") : "",
      r.may_read ? "" : el("small", { class: "muted at-why" }, " " + r.why))));
    menu.hidden = false;
    const rg = document.createRange();
    try { rg.setStart(spot.node, spot.from); rg.collapse(true); } catch (_) { close(); return; }
    const b = rg.getClientRects()[0] || spot.node.parentNode.getBoundingClientRect();
    let top = b.bottom + 6;
    if (top + menu.offsetHeight > innerHeight - 8) top = Math.max(8, b.top - menu.offsetHeight - 6);
    menu.style.top = top + "px";
    menu.style.left = Math.max(8, Math.min(b.left, innerWidth - menu.offsetWidth - 8)) + "px";
    host.setAttribute("aria-activedescendant", id + "-" + idx);
    const r = rows[idx];
    say.textContent = rows.length + " members. " + r.name + (r.kind === "agent" ? ", agent" : "") + (r.may_read ? "" : ", " + r.why);
  }
  function pick() {
    const r = rows[idx];
    if (!r || !spot) return;
    if (!r.may_read) { say.textContent = r.why + ": not mentioned."; return; }
    const s = getSelection(), rg = document.createRange();
    rg.setStart(spot.node, spot.from); rg.setEnd(s.anchorNode, s.anchorOffset);
    close();
    s.removeAllRanges(); s.addRange(rg);
    document.execCommand("insertText", false, "@" + r.id + " ");
  }
  host.addEventListener("input", () => { clearTimeout(look.t); look.t = setTimeout(look, 120); });
  host.addEventListener("blur", () => setTimeout(close, 150));
  host.addEventListener("keydown", (ev) => {
    if (menu.hidden) return;
    if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
      idx = (idx + (ev.key === "ArrowDown" ? 1 : rows.length - 1)) % rows.length; draw();
    } else if (ev.key === "Enter" || ev.key === "Tab") { pick(); }
    else if (ev.key === "Escape") { close(); }
    else return;
    ev.preventDefault(); ev.stopImmediatePropagation();
  }, true);
}
function highlight(root, quote, before, cid) {
  if (!quote) return;
  const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), nodes = [];
  let all = "";
  for (let n; (n = walk.nextNode());) { nodes.push([n, all.length]); all += n.nodeValue; }
  const norm = (s) => s.replace(/\s+/g, " ");
  // find the quote, preferring the place whose words before it match
  let best = -1, bestScore = -1;
  for (let i = all.indexOf(quote); i >= 0; i = all.indexOf(quote, i + 1)) {
    const pre = norm(all.slice(Math.max(0, i - 60), i)), want = norm(before || "").trim();
    let sc = 0;
    while (sc < want.length && pre.trimEnd().endsWith(want.slice(want.length - sc - 1))) sc++;
    if (sc > bestScore) { best = i; bestScore = sc; }
  }
  if (best < 0) return;
  const end = best + quote.length;
  for (const [n, off] of nodes) {
    const s = Math.max(best, off), e = Math.min(end, off + n.nodeValue.length);
    if (s >= e) continue;
    const r = document.createRange();
    r.setStart(n, s - off); r.setEnd(n, e - off);
    const m = el("mark", { class: "c-mark", "data-for": cid, title: "Commented: open the comment" });
    r.surroundContents(m);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  const article = document.querySelector("article.page-body[data-live]");
  if (article) {
    let cfg = null;
    try { cfg = JSON.parse(article.dataset.live); } catch (_) { cfg = null; }
    if (cfg) liveEditor(article, cfg);
  }
  const page = document.querySelector("article.page-body");
  if (page) comments(page);
  for (const t of document.querySelectorAll("textarea[data-at]")) atPicker(t, t.dataset.at);
});
})();
"""

JS = JS + LIVE_JS

LIVE_CSS = r"""
/* ---- writing together: the live editor, people in it, comments beside the page, versions compared */
.prose li.task{list-style:none;margin-left:-20px}
.prose li.task>.box{margin-right:8px;vertical-align:baseline}
.prose li.task .box{flex:none;display:inline-grid;place-items:center;width:16px;height:16px;border:2px solid var(--border-bold);
border-radius:var(--radius-sm);font-size:11px;line-height:1;position:relative;top:2px}
.prose li>ul,.prose li>ol{margin:4px 0 0}
.prose li>p,.prose li>pre{margin:8px 0 0}
.prose li.task .box.done{background:var(--brand);border-color:var(--brand);color:var(--brand-fg)}
.prose li.task.done{color:var(--subtle)}
.prose aside.callout{font-size:inherit;color:var(--fg);border-radius:var(--radius);padding:8px 12px;margin:0 0 12px;background:var(--info-bg);border-left:3px solid var(--info-icon)}
.prose aside.callout>:last-child{margin-bottom:0}
.prose aside.callout .callout-title{font-weight:600;margin:0 0 4px;color:var(--info-fg)}
.prose aside.callout.tip{background:var(--success-bg);border-color:var(--success-icon)}.prose aside.callout.tip .callout-title{color:var(--success-fg)}
.prose aside.callout.warning{background:var(--warning-bg);border-color:var(--warning-icon)}.prose aside.callout.warning .callout-title{color:var(--warning-fg)}
.prose aside.callout.important{background:var(--discovery-bg);border-color:var(--discovery)}.prose aside.callout.important .callout-title{color:var(--discovery-fg)}
.kind-badge{display:inline-block;margin-left:6px;padding:0 4px;border-radius:var(--radius-sm);font-size:11px;line-height:16px;font-weight:600;
text-transform:uppercase;background:var(--discovery-bg);color:var(--discovery-fg);vertical-align:1px}
.page-banner{max-width:780px;margin:0 0 16px;padding:8px 12px;border-radius:var(--radius);background:var(--sunken);border:1px solid var(--border);
display:flex;flex-direction:column;gap:6px}
.page-banner p{margin:0}.page-banner .seg{align-self:flex-start}
.seg{display:inline-flex;border:1px solid var(--border-bold);border-radius:var(--radius-md);overflow:hidden}
.seg a{padding:2px 10px;color:var(--fg);text-decoration:none;font-size:13px}.seg a+a{border-left:1px solid var(--border-bold)}
.seg a[aria-current]{background:var(--selected-bg);color:var(--selected-fg);font-weight:600}
.page-banner form.read-sign{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:0}
.page-banner form.read-sign p{flex:1 1 260px}
.live-now{max-width:780px;margin:0 0 12px;display:flex;align-items:center;gap:6px;font-size:13px}
.live-now[hidden]{display:none}
.live-now .av{width:20px;height:20px;font-size:10px;margin-right:-4px;box-shadow:0 0 0 2px var(--sunken)}
.page-comments h2{font-size:14px;margin:0 0 8px}
.page-comments .c-on{margin:0;padding-left:8px;border-left:3px solid var(--warning-icon);font-style:italic}
ul.threads{display:flex;flex-direction:column;gap:8px;margin:0 0 12px}
.thread{padding:8px 10px;border:1px solid var(--border);border-radius:var(--radius);background:var(--raised)}
.thread.active{outline:2px solid var(--brand)}.thread.resolved{background:var(--sunken)}
.thread p{margin:0 0 4px}.thread .c-by{display:flex;gap:6px;align-items:center;flex-wrap:wrap;font-size:12px}
.thread .c-by .av{width:20px;height:20px;font-size:10px}
.c-quote{margin:0 0 6px;padding:0 0 0 8px;border-left:3px solid var(--warning-icon);color:var(--subtle);font-style:italic}
.c-quote.up{cursor:pointer}.c-quote.up:hover{color:var(--fg)}
.c-quote.gone{text-decoration:line-through;border-color:var(--border-bold)}
.c-gone{font-size:12px}
.thread .replies{margin:6px 0 0 12px;padding-left:8px;border-left:1px solid var(--border)}
.thread details.c-reply summary,.thread details.c-history summary{cursor:pointer;color:var(--link);font-size:12px}
.c-history li{display:flex;gap:4px;align-items:center;flex-wrap:wrap;font-size:12px}
.thread form.inline{display:inline}
.at{font-weight:600;gap:4px}.at .av{width:24px;height:24px;font-size:12px}.at .badge{font-size:10px}
mark.c-mark{background:var(--warning-bg);color:inherit;border-bottom:2px solid var(--warning-icon);cursor:pointer}
mark.c-mark.active{outline:2px solid var(--brand);outline-offset:1px}
.page-comments{max-width:780px;margin-top:32px;padding-top:16px;border-top:1px solid var(--border)}
.c-pop{position:absolute;z-index:30;box-shadow:var(--shadow-overlay)}
.live-people{display:inline-flex;margin-right:4px}.live-people .av{margin-left:-4px;box-shadow:0 0 0 2px var(--raised)}
.live-people .av.me{outline:2px solid var(--brand);outline-offset:1px}
.live-status{font-size:12px;color:var(--subtle);white-space:nowrap;min-width:0;overflow:hidden;text-overflow:ellipsis}.live-status.warn{color:var(--warning-fg)}
.live-status.error{color:var(--danger-fg)}
/* the editor: the whole window, the page as it reads in the middle of it; a bar of formatting that stays put */
body.live-editing{overflow:hidden}
.live-editor{position:fixed;inset:0;z-index:40;display:flex;flex-direction:column;background:var(--bg)}
.live-head{display:flex;align-items:center;gap:8px;height:56px;flex:none;padding:0 16px;border-bottom:1px solid var(--border);background:var(--raised)}
.live-where{flex:1;min-width:0;display:flex;align-items:center;gap:6px;white-space:nowrap;overflow:hidden;font-size:14px}
.live-where-t{overflow:hidden;text-overflow:ellipsis;color:var(--subtle)}
.live-modes button{height:30px;border-radius:0;padding:0 12px;font-size:13px;background:transparent;color:var(--fg)}
.live-modes button+button{border-left:1px solid var(--border-bold)}
.live-modes button[aria-pressed=true]{background:var(--selected-bg);color:var(--selected-fg);font-weight:600}
.live-toolbar{flex:none;display:flex;align-items:center;gap:2px;padding:4px 16px;min-height:44px;overflow-x:auto;
scrollbar-width:thin;background:var(--raised);border-bottom:1px solid var(--border);box-shadow:var(--shadow-bar)}
.live-toolbar>*{flex:none}
.live-toolbar .md-style{width:auto;height:32px;margin:0 4px 0 0;min-width:9.5em;font-size:13px}
.live-toolbar select:disabled{opacity:.4}
.live-ic{display:inline-grid;place-items:center}.live-ins{display:inline-flex;align-items:center;gap:4px}
.live-ins-w{font-size:13px}
.live-ask{flex:none;padding:8px 16px;background:var(--raised)}
.live-canvas{flex:1;min-height:0;overflow:auto;position:relative}
.live-page{max-width:880px;margin:0 auto;padding:32px 40px 96px;min-height:100%;display:flex;flex-direction:column}
.live-page.code{max-width:none;padding:16px 24px 24px}
.live-flash{max-width:880px;margin:16px auto 0}
input.live-title,textarea.live-title,h1.live-title{display:block;width:100%;margin:0 0 16px;padding:4px 0;border:0;border-radius:0;background:transparent;
color:var(--fg);font-size:32px;line-height:1.25;font-weight:600;box-shadow:none;overflow-wrap:break-word}
textarea.live-title{box-sizing:border-box;resize:none;overflow:hidden;font-family:inherit;white-space:pre-wrap;min-height:calc(1.25em + 8px)}
input.live-title:focus,textarea.live-title:focus{outline:0;box-shadow:inset 0 -2px 0 var(--brand)}
input.live-title::placeholder,textarea.live-title::placeholder{color:var(--subtlest,var(--subtle))}
.live-page.code .live-title{font-size:20px;margin-bottom:8px}
.live-surf{position:relative;flex:1}
.live-surf[hidden],.live-code[hidden]{display:none}
.prose.live-surface{max-width:none;margin:0;min-height:60vh;outline:0;padding:0 0 48px;caret-color:var(--brand)}
.live-surface .callout-title{cursor:pointer;user-select:none}
.live-surface li.task .box{cursor:pointer}
.live-surface table td,.live-surface table th{border:1px solid var(--border);min-width:4em}
.live-surface pre{white-space:pre-wrap}
.live-surface p:only-child:empty::before{content:"Type here, or / to insert";color:var(--subtle)}
.live-code{position:relative;flex:1;display:flex;min-height:0}
textarea.live-text{display:block;flex:1;width:100%;min-height:calc(100vh - 200px);border:1px solid var(--border);border-radius:var(--radius);
margin:0;resize:none;padding:16px 20px;font-family:var(--font-mono);font-size:14px;line-height:22px;
background:var(--input-bg);color:var(--fg);white-space:pre-wrap;overflow-wrap:break-word;tab-size:4}
textarea.live-text:focus{outline:2px solid var(--brand);outline-offset:-2px}
.live-mirror{position:absolute;visibility:hidden;top:0;left:0;white-space:pre-wrap;overflow-wrap:break-word}
.live-carets{position:absolute;inset:0;pointer-events:none;overflow:hidden}
.live-caret{position:absolute;width:2px;background:var(--c)}
.live-caret-name{position:absolute;bottom:100%;left:-1px;padding:0 4px;font:600 10px/14px var(--font-sans);color:#fff;
background:var(--c);border-radius:var(--radius-sm) var(--radius-sm) var(--radius-sm) 0;white-space:nowrap}
.live-help{font-size:12px;margin:12px 0 0}
.live-page.code .live-help{display:none}
.live-menu.slash-menu,.live-menu.at-float{position:fixed;z-index:50}
.live-surface .mention{color:var(--link);cursor:default}
.slash-menu{min-width:240px;max-height:min(360px,60vh);overflow:auto}
.slash-menu li{display:flex;align-items:center;gap:10px}
.slash-menu .live-ic{width:28px;height:28px;border:1px solid var(--border);border-radius:var(--radius);background:var(--raised)}
@media (max-width:700px){
  .live-head{padding:0 8px;gap:6px}
  .live-where{display:none}   /* the status (role=status: Saved, or a warning) stays at every width */
  .live-head .live-modes{margin-right:auto}
  .live-toolbar{padding:4px 8px}
  .live-ins-w{display:none}
  .live-page{padding:16px 16px 64px}
  .live-page.code{padding:8px}
  input.live-title,textarea.live-title,h1.live-title{font-size:24px}
  textarea.live-text{padding:12px;font-size:13px}
}
.live-menu{position:absolute;z-index:30;margin:0;padding:4px 0;min-width:200px;list-style:none;background:var(--overlay);
border-radius:var(--radius);box-shadow:var(--shadow-overlay)}
.at-menu{min-width:260px;max-width:min(420px,90vw);max-height:260px;overflow:auto}
.at-menu li.off{opacity:.65;cursor:not-allowed}.at-menu .badge{margin-left:6px}.at-menu .at-why{display:block}
.c-sug{margin:6px 0;padding:8px;border:1px dashed var(--border-bold);border-radius:var(--radius-md)}
.c-sug .c-change{margin:4px 0}
/* a thread stored on a file reads as a comment on the record, with a muted line naming the file */
ul.threads li.thread{padding:8px 10px}.c-on-file{margin:0 0 4px;font-size:12px}
/* a search and a dropdown over a long list (pickBox): the chips chosen, then the box, its list under it */
.pick{flex:1 1 100%;min-width:0;max-width:640px;margin:12px 0 0}.pick-from+.pick{margin-top:0}
.pick>label,fieldset.choices .pick>label{display:block;margin:0;font-weight:600;font-size:12px;line-height:16px;color:var(--subtle)}
.pick>small.help{display:block;font-size:12px;line-height:16px;color:var(--subtlest);margin-top:4px}
.pick-chips{display:flex;flex-wrap:wrap;gap:4px;list-style:none;margin:4px 0 0;padding:0}.pick-chips[hidden],.pick-from[hidden]{display:none}
.pick-chips .chip{height:auto;min-height:28px;max-width:100%;padding:0 0 0 8px;font-size:14px;line-height:20px;overflow-wrap:anywhere}
.pick-chips .chip small{margin-left:6px;font-weight:400;font-size:12px}
/* the module a choice came with (``Hub.origin``): muted, at the end of its row, under the name where the window is narrow */
.from{color:var(--subtlest);font-size:12px;line-height:16px;font-weight:400}
:is(.chip,h3,a,.spec-said) .from,a+.from,b+.from,.from-after{margin-left:8px}
.spec-what b:has(+.from){display:inline}
.live-menu li.has-from{display:flex;flex-wrap:wrap;align-items:baseline;column-gap:12px}
.live-menu li.has-from>b{flex:1 1 auto;min-width:0}.live-menu li.has-from>.from{margin-left:auto}.live-menu li.has-from>.at-why{flex:0 0 100%}
.live-menu.over li.has-from[aria-selected=true] .from{color:inherit}
.picker>.picker-from{position:absolute;right:28px;top:50%;margin-top:-8px;pointer-events:none}.picker>.picker-from[hidden]{display:none}
.picker.has-from>input[type=text],form.inline .picker.has-from>input[type=text]{padding-right:calc(var(--from,0px) + 36px)}
.picker.from-under>.picker-from{position:static;display:block;margin:4px 0 0}.picker.from-under::after{top:16px}
.picker.from-under>input[type=text],form.inline .picker.from-under>input[type=text]{padding-right:28px}
ul.pick a:has(>.from){display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:baseline;column-gap:12px}
ul.pick a:has(>.from)>:not(b,.from){grid-column:1/-1}ul.pick a>b+.from,.ot-menu a>.from{margin-left:auto}
.pick-chips .chip button{flex:none;width:28px;height:28px;min-height:0;padding:0;color:inherit;font-size:16px;line-height:1}
.pick-in{position:relative}.pick-in .live-menu{width:100%;max-width:none}.pick-in>input{padding-right:28px}
.pick-in::after{content:"\25BE";position:absolute;right:10px;top:6px;line-height:20px;color:var(--subtle);pointer-events:none}
/* a form's drop-down as a box that searches (pickers): the control itself lies under the box, and the list is over the page */
.picker{display:block;position:relative;min-width:0;margin-top:4px}
.picker>input[type=text],form.inline .picker>input[type=text]{width:100%;min-width:0;margin:0;padding-right:28px;text-overflow:ellipsis}
.picker>[data-picked]{position:absolute;inset:0;width:100%;height:100%;min-width:0;min-height:0;margin:0;opacity:0;pointer-events:none}
.picker::after{content:"\25BE";content:"\25BE" / "";position:absolute;right:10px;top:50%;line-height:20px;margin-top:-10px;color:var(--subtle);pointer-events:none}
:is(.filters,form.inline)>.picker{margin:0;flex:0 1 240px}form.inline>.picker{flex:1;min-width:140px}
.picker+.pick-chips,label+.pick-chips{margin-top:4px}
.live-menu.over{position:fixed;inset:auto;margin:0;border:0;max-width:none;overflow:auto;box-sizing:border-box;color:var(--fg);font-size:14px;line-height:20px;font-weight:400;text-align:left;white-space:normal;z-index:60}
.live-menu.over li{padding-right:32px;position:relative;overflow-wrap:anywhere}.live-menu.over b{font-weight:500}
.live-menu.over li.now::after{content:"\2713";content:"\2713" / "chosen";position:absolute;right:12px;top:6px}
.live-menu.over li.off{opacity:1;color:var(--subtlest)}.live-menu.over li[aria-selected=true] .at-why{color:inherit}
@media (max-width:640px){.live-menu li.has-from>.from{flex:0 0 100%;margin:0}
ul.pick a>b+.from{grid-column:1/-1;justify-self:start;margin:0}
.picker>.picker-from{position:static;display:block;margin:4px 0 0}.picker.has-from::after{top:22px}
.picker.has-from>input[type=text],form.inline .picker.has-from>input[type=text]{padding-right:28px}
.live-menu.over li{padding-top:10px;padding-bottom:10px}.live-menu.over li.now::after{top:10px}.picker>input[type=text]{min-height:44px;font-size:16px}}
.live-menu li{padding:6px 12px;cursor:pointer}.live-menu li[aria-selected=true]{background:var(--selected-bg);color:var(--selected-fg)}
.diff+form.card{margin-top:16px}
.diff-text{white-space:pre-wrap;font-size:14px;line-height:22px;padding:12px;border:1px solid var(--border);border-radius:var(--radius);background:var(--raised)}
.diff ins,.diff-key ins{background:var(--success-bg);color:var(--success-fg);text-decoration:none;border-bottom:1px solid var(--success-icon)}
.diff del,.diff-key del{background:var(--danger-bg);color:var(--danger-fg)}
"""

CSS = CSS + LIVE_CSS

# A view on the canvas (web/dashboard_pages.py): runs after the canvas, which leaves PH.canvas for it.
from .canvas_assets import CANVAS_JS  # noqa: E402
from .screen_assets import SCREEN_JS  # noqa: E402

DASH_JS = r"""
(function () {
"use strict";
// ------------------------------------------------------------------ a view on the canvas (web/dashboard_pages.py)
// The view is a document (views.doc_of): widgets with a grid place, set up with pickers. The canvas (PH.canvas,
// canvas_assets.py) is every kind of document's; this says what is about views. The script never builds the condition
// text itself: a filter goes as pickers and the server writes it.
const { el, linkPicker, canvas } = window.PH || {};
if (!canvas) return;

function viewKind(c) {
  const { boot, root, fields: F, bound, title, field, input, choose: select_, chips, set, changed, drawCanvas, drawPanel, draft } = c;
  const spec = boot.spec, cat = boot.catalog, COLS = spec.columns;
  const asText = new WeakSet();
  const $ = (id) => document.getElementById(id);
  const kindOf = (w) => spec.kinds[w.kind] || spec.kinds.table;
  const has = (w, opt) => (kindOf(w).options || []).includes(opt);
  const typeOf = (w) => cat.types.find((t) => t.id === w.type);
  // the types a widget may be of: "any type of record" only for the kinds of widget it is for (its kinds)
  const typesFor = (w) => cat.types.filter((t) => !t.kinds || t.kinds.includes(w.kind));
  const src = (w) => (["links", "picture"].includes(w.kind) || w.kind.endsWith(".viewer") ? null : w.action ? "action" : w.source || "records");
  const lists = (w) => ["table", "list"].includes(w.kind);
  // a table's or list's lines may be the rows of a table: then its picks have that table's columns (row.<column>) too
  const rowFields = (w) => (rowsOf(w) ? rowsOf(w).fields : []);
  const fieldsOf = (w) => (src(w) === "records" ? (lists(w) ? rowFields(w) : []).concat((typeOf(w) || { fields: [] }).fields
      .filter((f) => !(rowsOf(w) && f.name === w.rows)))
    : spec.row_fields[src(w)] || []);
  // columns, group_by and sort name a record type's field by its name; a filter reads the stored path
  const colKey = (w, f) => (src(w) === "records" ? f.name : f.path);
  const fieldBy = (w, key) => fieldsOf(w).find((f) => f.name === key || f.path === key);
  const labelOf = (w, key) => { const f = fieldBy(w, key) || hopsOf(w).find((h) => h.name === key); return f ? f.label : key; };
  const isDate = (f) => f && /^date/.test(f.type);
  // a computed widget (a measure, a line, a bar chart of records) may also read a field one reference reaches;
  // one that counts each row of a table (rows), that table's columns and what a reference among them reaches
  const rowsOf = (w) => (w.rows && src(w) === "records"
    && ((typeOf(w) || {}).tables || []).find((t) => t.name === w.rows)) || null;
  const hopsOf = (w) => ((src(w) === "records" && (typeOf(w) || {}).hops) || [])
    .concat(rowsOf(w) ? rowsOf(w).columns.concat(rowsOf(w).hops) : []);
  const pathOf = (key) => String(key || "").split(":")[0];
  const bucketOf = (key) => String(key || "").split(":")[1] || "";
  const anyField = (w, key) => fieldBy(w, pathOf(key)) || hopsOf(w).find((h) => h.name === pathOf(key));
  const BUCKET_WORDS = { day: "Each day", week: "Each week", month: "Each month", quarter: "Each quarter", year: "Each year" };

  const glyph = { count: "123", table: "▤", list: "☰", board: "▥", chart: "▮▮", line: "∿", tree: "⌥", links: "↗", picture: "◔" };
  // a list is of records (or work), or one an action gives: what was set for the other is kept, to come back to
  function toAction(w, key) {
    const was = {};
    for (const k of Object.keys(w)) if (!["kind", "title", "grid", "action", "$was"].includes(k)) { was[k] = w[k]; delete w[k]; }
    w.$was = was;
    w.action = key;
  }
  function fromAction(w) {
    if (w.action === undefined) return;
    delete w.action; delete w.empty;
    Object.assign(w, w.$was || {});
    delete w.$was;
  }
  function defaults(w) {
    if (w.action !== undefined) return;
    if (typeOf(w) && !typesFor(w).includes(typeOf(w))) for (const k of ["type", "where", "filter", "columns", "sort"]) delete w[k];
    const t = cat.types.find((x) => (w.kind === "tree" ? x.tree : true)) || cat.types[0];
    if (kindOf(w).sources.length && !w.type && src(w) === "records" && t) w.type = t.id;
    if ((typeOf(w) || {}).kinds) { for (const k of ["group_by", "lanes"]) delete w[k]; if (!(w.column || []).every((c) => c.mark)) delete w.column; }  // a board of any type has its three columns
    else if ((w.kind === "board" || w.kind === "chart") && !w.group_by) {
      const tt = typeOf(w);
      const f = src(w) === "records" ? (tt && (fieldBy(w, tt.lifecycle || "") || tt.fields.find((x) => x.choices.length)))
        : fieldsOf(w).find((x) => x.name === "status" || x.name === "role" || x.name === "by");
      if (f) w.group_by = colKey(w, f);
    }
    if (w.kind === "line" && !w.x) {  // a line runs over a date: the type's first, by month
      const f = fieldsOf(w).find((x) => isDate(x) && x.filter !== false);
      if (f) w.x = colKey(w, f) + ":month";
    }
    if (w.kind === "timeline" && !(w.start && w.end)) {  // a timeline runs from one date to another: the type's first two
      const ds = fieldsOf(w).filter((x) => isDate(x) && x.filter !== false);
      if (ds[0]) { w.start = w.start || colKey(w, ds[0]); w.end = w.end || colKey(w, ds[1] || ds[0]); }
    }
    if (w.kind === "calendar" && !fieldsOf(w).some((f) => isDate(f) && colKey(w, f) === w.date)) {  // each record on the day of the type's first date
      const f = fieldsOf(w).find((x) => isDate(x) && x.filter !== false);
      if (f) w.date = colKey(w, f); else delete w.date;
    }
    if (w.kind === "links" && !(w.links || []).length) w.links = cat.pages.length ? [{ ...cat.pages[0] }] : [{ label: "Inbox", href: "/" }];
    if (w.kind === "picture" && !w.picture && cat.pictures.length) { keepPicture(w, cat.pictures[0]); }
  }
  function slug(t) {
    let s = (t || "").toLowerCase().normalize("NFKD").replace(/[̀-ͯ]/g, "").replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
    if (s && !/^[a-z]/.test(s)) s = "view-" + s;
    return s === "new" ? "new-view" : s;
  }

  function drawViewPanel(panel) {
    const doc = c.doc;
    // the id follows the title until somebody writes one
    let follows = !boot.locked_id && (!doc.id || doc.id === slug(doc.title));
    const idBox = input(doc.id, (v) => { follows = false; set(doc, "id", v.trim()); },
      { id: "dz-id", pattern: "[a-z][a-z0-9-]*", disabled: boot.locked_id, spellcheck: "false" });
    panel.append(title("Title", "dz-title", doc.title, (v) => {
        set(doc, "title", v);
        if (follows) { doc.id = slug(v); idBox.value = doc.id; }
      }),
      field("Id", idBox, boot.locked_id ? "A view keeps its id." : "Lower case letters, digits and dashes; it is the view's address."),
      field("Summary", input(doc.summary, (v) => set(doc, "summary", v), { id: "dz-summary" }), "A line under the title."),
      ...(root.dataset.space ? [] : [  // a space's view is a tab of its page, for whoever may open the space
        ...(boot.asks_groups ? [chips("Who may see it (none chosen: everyone)", cat.roles.map((r) => [r.id, r.name]), doc.roles,  // later on its page, as its limit
          (v) => set(doc, "roles", v)), el("p", { class: "muted small" }, "The policy owners may see it too.")] : [])]),
      el("p", { class: "muted small" }, "Whoever opens it sees only the records and work they may see."));
  }
  function drawWidgetPanel(panel, w) {
    const ks = kindOf(w), s = src(w);
    if (w.closed) {  // a picture that this person may not open: theirs to place or to take off
      panel.append(el("p", { class: "muted" }, "This picture is not open to you. It stays on the view as it is, and you may put it elsewhere or remove it."));
      return;
    }
    panel.append(title("Title", "dz-w-title", w.title, (v) => set(w, "title", v)));
    panel.append(field("Kind", select_(Object.entries(spec.kinds).map(([k, x]) => [k, x.label]), w.kind, (v) => {
      if (v !== "list") fromAction(w);
      w.kind = v;
      if (!v.endsWith(".viewer")) delete w.of;
      const allowed = spec.kinds[v].sources;
      if (allowed.length && !allowed.includes(src(w) || "records")) w.source = allowed[0];
      if (v !== "picture") { delete w.picture; delete w.version; } else { w.title = ""; delete w.links; delete w.empty; }
      if (v === "links" || v === "picture") for (const k of ["source", "type", "workflow", "role", "status", "where", "filter", "query", "columns", "group_by", "lanes", "sort", "descending", "limit", "rows", "measure", "x", "series", "start", "end", "date"]) delete w[k];
      for (const k of ["group_by", "lanes", "columns", "edit", "add", "sort", "limit", "rows", "measure", "x", "series", "start", "end", "date"]) if (!has(w, k)) delete w[k];
      if (!has(w, "sort")) delete w.descending;
      if (!lists(w)) dropRows(w);
      if (w.kind !== "board") delete w.column;  // a board's own columns (written in the text) go with it
      if (w.kind === "board" && w.group_by && (bucketOf(w.group_by) || !fieldBy(w, w.group_by))) delete w.group_by;
      defaults(w);
      changed(); drawCanvas(); drawPanel();
    }, undefined), ks.about));
    if (w.kind === "links") return linksPanel(panel, w);
    if (w.kind === "picture") return picturePanel(panel, w);
    if (w.kind.endsWith(".viewer")) {  // (which field's file it shows is written in the view's text)
      panel.append(el("p", { class: "muted" }, "It shows the file in the field " + w.of + " of the record the view is of."));
      return;
    }
    const gives = cat.gives || [], action = w.action !== undefined;
    const listing = w.kind === "list" && !root.dataset.space && !c.doc.of;  // (what an action gives is for a view of no record)
    if ((ks.sources.length > 1 || listing) && !root.dataset.space) {  // (a space holds records alone)
      const options = ks.sources.map((k) => [k, listing && k === "records" ? "Records of a type" : spec.sources[k]]);
      if (listing && (gives.length || action)) options.push(["action", "A list an action gives"]);
      const box = field(w.kind === "list" ? "What it lists" : "Shows", select_(options, s, (v) => {
        if (v === "action") { toAction(w, gives[0].id); changed(); drawCanvas(); drawPanel(); return; }
        if (w.action !== undefined) {
          fromAction(w);
          if (v === src(w)) { defaults(w); changed(); drawCanvas(); drawPanel(); return; }  // as it was
        }
        for (const k of ["type", "workflow", "role", "status", "where", "filter", "query", "columns", "edit", "add", "group_by", "lanes", "sort", "rows", "measure", "x", "series", "column", "start", "end", "date"]) delete w[k];
        w.source = v === "records" ? undefined : v;
        if (v === "records") delete w.source;
        defaults(w); changed(); drawCanvas(); drawPanel();
      }));
      box.querySelector("select").id = "dz-w-lists";
      panel.append(box);
    }
    if (listing && !gives.length && !action) panel.append(window.PH.noListAction());
    if (action) {
      const known = gives.find((a) => a.id === w.action);
      const box = field("The action", select_([...gives.map((a) => [a.id, a.title, a.from]), ...(known ? [] : [[w.action, w.action + " (not in force)"]])], w.action,
        (v) => set(w, "action", v, true)));
      box.querySelector("select").id = "dz-w-action";
      const none = field("With no row", select_(window.PH.noRow(w.empty), w.empty || "", (v) => set(w, "empty", v, true)));
      none.querySelector("select").id = "dz-w-none-row";
      panel.append(box, none);
      return;
    }
    if (s === "records") {
      panel.append(field("Record type", select_(typesFor(w).map((t) => [t.id, t.label, t.from]), w.type, (v) => {
        for (const k of ["where", "filter", "query", "columns", "edit", "add", "group_by", "lanes", "sort", "rows", "measure", "x", "series", "column", "start", "end", "date"]) delete w[k];
        w.type = v; defaults(w); changed(); drawCanvas(); drawPanel();
      }, w.type ? undefined : "Choose a type")));
      const tables = (typeOf(w) || {}).tables || [];
      if (has(w, "rows") && tables.length) {
        panel.append(field("The rows of", select_(tables.map((t) => [t.name, t.label]), w.rows, (v) => {
          // what read the record, or the rows it no longer shows, goes with the choice
          for (const k of ["measure", "series", "where", "filter"]) delete w[k];
          if (w.group_by && String(w.group_by).includes(".*.")) delete w.group_by;
          dropRows(w);
          if (v) w.rows = v; else delete w.rows;
          if (v && lists(w)) for (const k of ["edit", "add"]) delete w[k];
          defaults(w); changed(); drawCanvas(); drawPanel();
        }, "No table: the records"), "A line, or a count of one, for each row, with its record's own fields."));
      }
    } else if (s === "signatures") {
      panel.append(field("Signed on", select_(cat.types.filter((t) => !t.kinds).map((t) => [t.id, t.label, t.from]), w.type,
        (v) => set(w, "type", v, true), "Any type"), "Sign-offs on the records you may read"));
    } else {
      panel.append(field("Workflow", select_(cat.workflows.map((x) => [x.id, x.title, x.from]), w.workflow,
        (v) => set(w, "workflow", v), "Any workflow")));
      panel.append(field("Of records", select_(cat.types.filter((t) => !t.kinds).map((t) => [t.id, t.label, t.from]), w.type,
        (v) => set(w, "type", v), "Any record"), "The work of the workflow each record follows, whichever its space gave it"));
      const sts = s === "items" ? spec.item_status : spec.run_status;
      panel.append(chips(s === "items" ? "Status (none chosen: open and claimed)" : "Status (none chosen: any)",
        sts.map((x) => [x, x]), w.status, (v) => set(w, "status", v)));
      if (s === "items") panel.append(field("For the group", select_(cat.roles.map((r) => [r.id, r.name, r.from]), w.role,
        (v) => set(w, "role", v), "Any group")));
    }
    if (s === "records" && (typeOf(w) || {}).kinds) panel.append(field("Advanced search", input(w.query, (v) => {
      set(w, "query", v.trim() ? v : undefined);
      if (w.query && w.sort) { delete w.sort; delete w.descending; drawPanel(); }
    }, { id: "dz-query", spellcheck: "false" }), "As on the Search page: type = Task ORDER BY due. It says its own order."));
    if (has(w, "filter")) filterPanel(panel, w);
    if (has(w, "measure") && s === "records" && !(typeOf(w) || {}).kinds) measurePanel(panel, w);
    if (has(w, "group_by") && !(typeOf(w) || {}).kinds) {  // (a board of any type has its three columns)
      // whom every record names is no column of a board, and what is known of them (f.far) is counted in a bar chart alone
      const fs = fieldsOf(w).filter((f) => f.filter !== false && (w.kind === "chart" || !f.far) && !(f.kept && ["board", "history"].includes(w.kind)));
      const far = w.kind === "chart" ? hopsOf(w) : [];  // a board's columns are its records' own values
      const opts = fs.map((f) => [colKey(w, f), f.label]).concat(far.map((h) => [h.name, h.label]));
      const g = pathOf(w.group_by), gf = anyField(w, w.group_by);
      const box = el("div", { class: "dz-row" }, select_(opts, g, (v) => {
        const f = anyField(w, v), b = bucketOf(w.group_by);
        if (v !== w.group_by) delete w.column;  // the columns named states of the old grouping
        set(w, "group_by", v && b && isDate(f) ? `${v}:${b}` : v, true);
      }, "Choose a field"));
      box.firstChild.id = "dz-group";
      if (w.kind === "chart" && isDate(gf)) box.append(select_(spec.buckets.map((b) => [b, BUCKET_WORDS[b] || b]), bucketOf(w.group_by),
        (v) => set(w, "group_by", v ? `${g}:${v}` : g), "Each day"));
      panel.append(el("div", { class: "dz-field" }, el("label", { for: "dz-group" }, w.kind === "board" ? "A column for each" : w.kind === "timeline" ? "A band for each" : "A bar for each"), box));
    }
    if (has(w, "start")) {
      const dates = fieldsOf(w).filter((f) => isDate(f) && f.filter !== false).map((f) => [colKey(w, f), f.label]);
      for (const [k, label, id] of [["start", "Each bar begins at", "dz-start"], ["end", "and ends at", "dz-end"]]) {
        const box = el("div", { class: "dz-row" }, select_(dates, w[k], (v) => set(w, k, v, true), "Choose a date"));
        box.firstChild.id = id;
        panel.append(el("div", { class: "dz-field" }, el("label", { for: id }, label), box));
      }
      if (!dates.length) panel.append(el("small", { class: "help muted" }, "This type has no date for a timeline."));
    }
    if (has(w, "date")) {
      const dates = fieldsOf(w).filter((f) => isDate(f) && f.filter !== false).map((f) => [colKey(w, f), f.label]);
      if (w.query && w.date && !fieldBy(w, w.date)) dates.push([w.date, w.date]);  // a date of the types its search names
      const box = el("div", { class: "dz-row" }, select_(dates, w.date, (v) => set(w, "date", v, true), "Choose a date"));
      box.firstChild.id = "dz-date";
      panel.append(el("div", { class: "dz-field" }, el("label", { for: "dz-date" }, "On the day of"), box));
      if (!dates.length) panel.append(el("small", { class: "help muted" }, "This type has no date for a calendar."));
    }
    if (has(w, "lanes") && !(typeOf(w) || {}).kinds) {  // a board's rows: a field as it is, other than the one that makes its columns
      const lf = fieldsOf(w).filter((f) => f.filter !== false && !f.far && !isDate(f) && colKey(w, f) !== w.group_by)
        .map((f) => [colKey(w, f), f.label]);
      const box = el("div", { class: "dz-row" }, select_(lf, w.lanes, (v) => set(w, "lanes", v || undefined, true), "No rows"));
      box.firstChild.id = "dz-lanes";
      panel.append(el("div", { class: "dz-field" }, el("label", { for: "dz-lanes" }, "A row for each"), box));
    }
    if (has(w, "x")) {
      const dates = fieldsOf(w).filter((f) => isDate(f) && f.filter !== false).map((f) => [colKey(w, f), f.label])
        .concat(hopsOf(w).filter(isDate).map((h) => [h.name, h.label]));
      const box = el("div", { class: "dz-row" },
        select_(dates, pathOf(w.x), (v) => set(w, "x", v ? `${v}:${bucketOf(w.x) || "month"}` : undefined, true), "Choose a date"),
        select_(spec.buckets.map((b) => [b, BUCKET_WORDS[b] || b]), bucketOf(w.x) || "month",
          (v) => { if (w.x) set(w, "x", `${pathOf(w.x)}:${v}`); }));
      box.firstChild.id = "dz-x";
      panel.append(el("div", { class: "dz-field" }, el("label", { for: "dz-x" }, "Along the bottom"), box));
    }
    if (has(w, "series")) {
      const fs = fieldsOf(w).filter((f) => f.filter !== false && !isDate(f) && !["text", "markdown", "number", "decimal"].includes(f.type))
        .map((f) => [colKey(w, f), f.label]).concat(hopsOf(w).filter((h) => !isDate(h) && !["number", "decimal"].includes(h.type)).map((h) => [h.name, h.label]));
      panel.append(field("A line for each", select_(fs, w.series, (v) => set(w, "series", v), "One line"),
        "At most eight lines; the rest are added up as Other."));
    }
    if (has(w, "columns")) columnsPanel(panel, w);
    if (has(w, "edit") && s === "records" && !rowsOf(w) && !(typeOf(w) || {}).kinds) panel.append(
      el("label", { class: "radio dz-check" }, el("input", { type: "checkbox", id: "dz-edit", checked: !!w.edit,
        onchange: (ev) => set(w, "edit", ev.target.checked || undefined) }), "Change values in the list"),
      el("p", { class: "muted small" }, "By whoever may change them on the record's page. A status opens the record's moves."));
    if (has(w, "add") && s === "records" && !rowsOf(w) && (w.add || !(typeOf(w) || {}).kinds)) panel.append(  // (records of any type: which one is added is said in the text)
      el("label", { class: "radio dz-check" }, el("input", { type: "checkbox", id: "dz-add", checked: !!w.add,
        onchange: (ev) => set(w, "add", ev.target.checked ? w.type : undefined) }), "Add records here"),
      el("p", { class: "muted small" }, "By typing a title at the end, for whoever may create one. If more is needed, only that is asked."));
    if (has(w, "sort") && !w.query) {
      const fs = fieldsOf(w).filter((f) => f.sort ?? f.filter !== false);
      const box = el("div", { class: "dz-row" },
        select_(fs.map((f) => [colKey(w, f), f.label]), w.sort, (v) => { set(w, "sort", v, true); }, "Newest first"));
      box.firstChild.id = "dz-sort";
      if (w.sort) box.append(el("label", { class: "radio" }, el("input", { type: "checkbox", checked: !!w.descending,
        onchange: (ev) => set(w, "descending", ev.target.checked || undefined) }), "Largest or latest first"));
      panel.append(el("div", { class: "dz-field" }, el("label", { for: "dz-sort" }, "Order by"), box));
    }
    if (has(w, "limit")) panel.append(field("At most", input(w.limit, (v) => set(w, "limit", v === "" ? undefined : Math.max(1, parseInt(v, 10) || 1)),
      { type: "number", min: "1", max: "1000", placeholder: w.kind === "tree" ? "500" : "25", id: "dz-limit" }), "rows shown"));
  }
  // what names a row's column: nothing of it stays once the widget's lines are no longer those rows
  function dropRows(w) {
    const row = (p) => /^row\./.test(p || "");
    if (w.columns) w.columns = w.columns.filter((c) => !row(c.path) && !row(c.days_until));
    if (w.columns && !w.columns.length) delete w.columns;
    if (row(w.sort)) { delete w.sort; delete w.descending; }
    if (/\brow\./.test(w.where || "") || ((w.filter || {}).rules || []).some((r) => row(r.path))) { delete w.where; delete w.filter; }
  }
  function measurePanel(panel, w) {  // how many, or a total, an average, the least or the most of a number
    const t = typeOf(w) || { fields: [], hops: [], cells: [] }, rt = rowsOf(w);
    const m = /^(sum|avg|min|max)\((.+)\)$/.exec(w.measure || "");
    const fn = m ? m[1] : "", [on, less] = m ? m[2].split(/\s+-\s+/) : ["", ""];
    const isNum = (f) => ["number", "decimal"].includes(f.type);
    // counting rows, the number is a column of the row; else a field of the record, a table's column or a hop
    const nums = rt ? rt.columns.filter(isNum).concat(rt.hops.filter(isNum)).map((c) => [c.name, c.label])
      : t.fields.filter((f) => isNum(f) && !f.list).map((f) => [f.name, f.label])
        .concat((t.cells || []).map((c) => [c.name, c.label]))
        .concat((t.hops || []).filter(isNum).map((h) => [h.name, h.label]));
    const words = { sum: "The total of", avg: "The average of", min: "The least", max: "The most" };
    const box = el("div", { class: "dz-row" }, select_(spec.measures.map((x) => [x, words[x] || x]), fn, (v) => {
      set(w, "measure", v ? `${v}(${(v === "sum" && less) ? `${on} - ${less}` : on || (nums[0] || [""])[0]})` : undefined, true);
    }, "How many"));
    box.firstChild.id = "dz-measure";
    const put = (a, b) => set(w, "measure", a ? `${fn}(${b ? `${a} - ${b}` : a})` : undefined, true);
    if (fn) box.append(select_(nums, on, (v) => put(v, less), "Choose a number"));
    // a net: one number less another (an amount in less an amount out), of the same kind
    const others = nums.filter(([k]) => k !== on);
    if (fn === "sum" && on && rt && others.length) box.append(select_(others, less || "", (v) => put(on, v), "Less nothing"));
    panel.append(el("div", { class: "dz-field" }, el("label", { for: "dz-measure" }, "Show"), box,
      fn && !nums.length ? el("small", { class: "help muted" }, "This type has no number to add up.") : null));
  }
  // ---- filters, with pickers
  function opsFor(f) {
    const o = spec.ops, all = ["under", "==", "!=", "in", "not in", "<", "<=", ">", ">=", "empty", "set"];
    let ks = all;
    if (f && f.ops) ks = all.filter((k) => f.ops.includes(k.replace("not in", "in")) || (["empty", "set"].includes(k) && !["type", "$work"].includes(f.name)));
    else if (f && f.place) ks = ["under", "==", "!=", "in", "not in", "empty", "set"];
    else if (!f) ks = all.slice(1);
    else if (f.choices && f.choices.length || f.type === "role" || f.type === "choice") ks = ["==", "!=", "in", "not in", "empty", "set"];
    else if (f.type === "boolean") ks = ["==", "!=", "empty", "set"];
    else if (f.type === "number" || f.type === "decimal" || f.type === "integer" || isDate(f)) ks = ["==", "!=", "<", "<=", ">", ">=", "empty", "set"];
    else ks = ["==", "!=", "in", "not in", "empty", "set"];
    const dated = { "<": "is before", "<=": "is on or before", ">": "is after", ">=": "is on or after" };
    return ks.map((k) => [k, isDate(f) && dated[k] ? dated[k] : o[k]]);
  }
  function choicesOf(f) {
    if (!f) return [];
    if (f.type === "role") return cat.roles.map((r) => [r.id, r.name]);
    return (f.choices || []).map((c) => [c, (f.labels && f.labels[c]) || c]);
  }
  function filterPanel(panel, w) {
    const box = el("fieldset", { class: "dz-filter" }, el("legend", {}, "Only those where"));
    panel.append(box);
    if ((w.where || asText.has(w)) && !w.filter) {
      const ta = el("textarea", { class: "code", rows: "3", id: "dz-where", spellcheck: "false",
        oninput: (ev) => { const v = ev.target.value.trim(); if (v) w.where = v; else delete w.where; changed(); } });
      ta.value = w.where;
      box.append(field("Condition", ta, "Written as a condition: it says more than the pickers can show."),
        el("button", { type: "button", class: "subtle", onclick: () => { delete w.where; asText.delete(w); changed(); drawPanel(); } },
          "Use pickers instead (clears it)"));
      return;
    }
    const f = w.filter || { match: "all", rules: [] };
    // (whether the work on a record is finished is asked of one, and is no field of it: ``work``)
    const work = src(w) === "records" && (typeOf(w) || {}).work, fs = [...(lists(w) ? [] : rowFields(w)), ...fieldsOf(w)]
      .filter((x) => x.filter !== false).concat(work ? [work] : []);
    const commit = (redraw) => { w.filter = f; delete w.where; if (!f.rules.length) { delete w.filter; } changed(); if (redraw) drawPanel(); };
    if (f.rules.length > 1) box.append(field("Match", select_([["all", "all of these"], ["any", "any of these"]], f.match,
      (v) => { f.match = v; commit(); })));
    f.rules.forEach((r, i) => {
      const fd = fs.find((x) => x.path === r.path), ch = choicesOf(fd);
      const fsel = select_(fs.map((x) => [x.path, x.label]), r.path, (v) => {
        f.rules[i] = { path: v, op: "==" };
        const nf = fs.find((x) => x.path === v), ch = choicesOf(nf);
        if (ch.length) f.rules[i].value = ch[0][0]; else if (isDate(nf)) { f.rules[i].op = "<="; f.rules[i].today = ""; }
        else if (nf && nf.type === "boolean") f.rules[i].value = true;
        else if (nf && nf.type === "member") f.rules[i].me = true;
        else if (nf && nf.place) Object.assign(f.rules[i], placeRule());
        else f.rules[i].value = "";
        commit(true);
      });
      fsel.setAttribute("aria-label", `Condition ${i + 1}: field`);
      const osel = select_(opsFor(fd), r.op, (v) => {
        r.op = v;
        if (r.me && v !== "==" && v !== "!=") { delete r.me; r.value = ""; }
        if (r.of && !["under", "==", "!="].includes(v)) { delete r.of; r.value = ""; }
        if (v === "empty" || v === "set") { delete r.value; delete r.today; delete r.me; }
        else if (v === "in" || v === "not in") {
          delete r.today;
          // a tick list starts with nothing ticked: the one value before it may be the first choice, which nobody chose
          if (!Array.isArray(r.value)) r.value = ch.length || r.value == null || r.value === "" ? [] : [r.value];
        }
        else if (Array.isArray(r.value)) r.value = r.value[0] ?? (ch.length ? ch[0][0] : "");  // none ticked: the first, as its list shows
        else if (isDate(fd) && !("value" in r) && !("today" in r)) r.today = "";
        commit(true);
      });
      osel.setAttribute("aria-label", `Condition ${i + 1}: how`);
      const row = el("div", { class: "dz-rule" }, fsel, osel);
      const valueBox = ruleValue(r, fd, i, commit, w);
      if (valueBox) row.append(valueBox);
      row.append(el("button", { type: "button", class: "subtle dz-del", "aria-label": `Remove condition ${i + 1}`,
        onclick: () => { f.rules.splice(i, 1); commit(true); } }, "×"));
      box.append(row);
    });
    box.append(el("div", { class: "dz-row" },
      el("button", { type: "button", class: "subtle", disabled: !fs.length, onclick: () => {
        const x = fs[0], ch = choicesOf(x);
        f.rules.push(ch.length ? { path: x.path, op: "==", value: ch[0][0] } : isDate(x) ? { path: x.path, op: "<=", today: "" }
          : x.type === "member" ? { path: x.path, op: "==", me: true } : x.place ? { path: x.path, ...placeRule() } : { path: x.path, op: "==", value: "" });
        commit(true);
      } }, "+ Add a condition"),
      el("button", { type: "button", class: "link", onclick: async () => {
        const res = await draft();
        const i = c.doc.widget.indexOf(w), wh = res && res.widgets[i] && res.widgets[i].where;
        delete w.filter;
        if (wh) w.where = wh; else delete w.where;
        asText.add(w);
        drawPanel();
      } }, "Write it as a condition")));
    if (!f.rules.length) box.append(el("p", { class: "muted small" }, "Every one, for now."));
  }
  // a place (where a record is kept): anywhere under the record the view is of, when it is of one, else under one looked for
  const placeRule = () => c.doc.of ? { op: "under", of: true } : { op: "under", value: "" };
  const placeNames = {};  // an address: what the place is called
  function placeBox(r, lab, w, commit) {
    const wrap = el("div", { class: "dz-date dz-place-pick" });
    if (c.doc.of || r.of) {
      const which = select_([["of", "the record this view is of"], ["one", "a place"]], r.of ? "of" : "one", (v) => {
        if (v === "of") { r.of = true; delete r.value; } else { delete r.of; r.value = ""; }
        commit(true);
      });
      which.setAttribute("aria-label", lab);
      wrap.append(which);
      if (r.of) return wrap;
    }
    const at = (q) => "/api/places?type=" + encodeURIComponent(w.type || "") + q;
    const box = el("input", { type: "text", value: placeNames[r.value] || r.value || "", placeholder: "Find a place by its name or key",
      "aria-label": c.doc.of ? lab + " (a place)" : lab,
      onchange: () => { if (box.value.trim() !== (placeNames[r.value] || "")) { r.value = box.value.trim(); commit(); } } });
    wrap.append(box);
    const menu = linkPicker(box, "", "", {}, null, { label: "Places", own: () => [], from: (q) => at("&q=" + encodeURIComponent(q)),
      found: (list) => list, take: (row) => { placeNames[row.target] = row.words; r.value = row.target; box.value = row.words; commit(); } });
    box.addEventListener("focus", () => { box.select(); menu.open(true); });
    box.addEventListener("click", () => { if (!menu.shown) { menu.open(true); menu.look(); } });
    if (/\//.test(r.value || "") && !placeNames[r.value]) fetch(at("&ref=" + encodeURIComponent(r.value)), { credentials: "same-origin" })
      .then((x) => x.ok ? x.json() : { records: [] }).then(({ records: [p] }) => {
        if (p) { placeNames[p.target] = p.words; if (box.value === p.target) box.value = p.words; } }).catch(() => {});
    return wrap;
  }
  function ruleValue(r, fd, i, commit, w) {
    if (r.op === "empty" || r.op === "set") return null;
    const ch = choicesOf(fd), lab = `Condition ${i + 1}: value`;
    if (r.op === "in" || r.op === "not in") {
      if (ch.length) {
        const cur = new Set(r.value || []);
        return el("div", { class: "dz-multi", role: "group", "aria-label": lab }, ch.map(([v, l]) => el("label", { class: "radio" },
          el("input", { type: "checkbox", checked: cur.has(v), onchange: (ev) => {
            if (ev.target.checked) cur.add(v); else cur.delete(v);
            r.value = ch.map((c) => c[0]).filter((x) => cur.has(x)); commit();
          } }), l)));
      }
      return input((r.value || []).join(", "), (v) => { r.value = v.split(",").map((x) => x.trim()).filter(Boolean); commit(); },
        { "aria-label": lab, placeholder: "a, b, c" });
    }
    if (ch.length) { const s = select_(ch, r.value, (v) => { r.value = v; commit(); }); s.setAttribute("aria-label", lab); return s; }
    if (fd && fd.place) return placeBox(r, lab, w, commit);
    if (fd && fd.type === "boolean") {
      const s = select_([["true", "yes"], ["false", "no"]], String(r.value), (v) => { r.value = v === "true"; commit(); });
      s.setAttribute("aria-label", lab); return s;
    }
    if (isDate(fd)) {
      const wrap = el("div", { class: "dz-date" });
      const draw = () => {
        wrap.textContent = "";
        const hs = select_([["today", "today"], ["after", "days from today"], ["before", "days ago"], ["date", "a date"]],
          "today" in r ? (/^\+/.test(r.today || "") ? "after" : /^-/.test(r.today || "") ? "before" : "today") : "date", (v) => {
            if (v === "date") { delete r.today; r.value = new Date().toISOString().slice(0, 10); }
            else { delete r.value; const n = (/(\d+)/.exec(r.today || "") || [0, 7])[1]; r.today = v === "today" ? "" : (v === "after" ? "+" : "-") + n + "d"; }
            commit(); draw();
          });
        hs.setAttribute("aria-label", lab);
        if ("today" in r && r.today) {
          const n = (/(\d+)/.exec(r.today) || [0, 7])[1];
          wrap.append(input(n, (v) => { const k = Math.max(0, parseInt(v, 10) || 0); r.today = (r.today[0] === "-" ? "-" : "+") + k + "d"; commit(); },
            { type: "number", min: "0", max: "3650", class: "dz-n", "aria-label": `Condition ${i + 1}: how many days` }));
        } else if (!("today" in r)) {
          wrap.append(input(r.value, (v) => { r.value = v; commit(); }, { type: "date", "aria-label": `Condition ${i + 1}: date` }));
        }
        wrap.append(hs);
      };
      draw();
      return wrap;
    }
    if (fd && fd.type === "member" && (r.op === "==" || r.op === "!=")) {  // the reader's own, written as the member, not as text
      const wrap = el("div", { class: "dz-date" });
      const who = select_([["me", "the person looking at it"], ["one", "a member (by id)"]], r.me ? "me" : "one", (v) => {
        if (v === "me") { r.me = true; delete r.value; } else { delete r.me; r.value = ""; }
        commit(true);
      });
      who.setAttribute("aria-label", lab);
      wrap.append(who);
      if (!r.me) wrap.append(input(r.value || "", (v) => { r.value = v; commit(); }, { type: "text", "aria-label": `${lab} (a member's id)` }));
      return wrap;
    }
    const numeric = fd && (fd.type === "number" || fd.type === "decimal" || fd.type === "integer");
    return input(r.value, (v) => { r.value = numeric && v !== "" && !Number.isNaN(Number(v)) ? Number(v) : v; commit(); },
      { type: numeric ? "number" : "text", "aria-label": lab });
  }

  // ---- columns
  function columnsPanel(panel, w) {
    const cols = w.columns || [];
    const box = el("fieldset", { class: "dz-cols" }, el("legend", {}, w.kind === "board" ? "On each card" : "Columns"));
    const commit = () => { if (cols.length) w.columns = cols; else delete w.columns; changed(); drawPanel(); };
    const nameOf = (c) => (c.days_until ? `Days until ${labelOf(w, c.days_until)}` : c.holder || c.cases ? c.label : labelOf(w, c.path));
    cols.forEach((c, i) => {
      const lab = input(c.label || "", (v) => { if (v) c.label = v; else delete c.label; changed(); },
        { placeholder: nameOf(c), "aria-label": `Heading of the column ${nameOf(c)}` });
      box.append(el("div", { class: "dz-col" }, el("span", { class: "dz-cn" }, nameOf(c)), lab,
        el("button", { type: "button", class: "subtle", "aria-label": `Move ${nameOf(c)} up`, disabled: i === 0,
          onclick: () => { cols.splice(i - 1, 0, cols.splice(i, 1)[0]); commit(); } }, "↑"),
        el("button", { type: "button", class: "subtle", "aria-label": `Move ${nameOf(c)} down`, disabled: i === cols.length - 1,
          onclick: () => { cols.splice(i + 1, 0, cols.splice(i, 1)[0]); commit(); } }, "↓"),
        el("button", { type: "button", class: "subtle", "aria-label": `Remove the column ${nameOf(c)}`,
          onclick: () => { cols.splice(i, 1); commit(); } }, "×")));
    });
    const used = new Set(cols.map((c) => c.path));
    const addSel = select_(fieldsOf(w).filter((f) => f.column !== false && !used.has(colKey(w, f))).map((f) => [colKey(w, f), f.label]), "",
      (v) => { if (v) { cols.push({ path: v }); commit(); } }, "+ Add a column");
    addSel.setAttribute("aria-label", "Add a column");
    box.append(addSel);
    const dates = src(w) === "records" && !(typeOf(w) || {}).kinds && ["table", "list", "board", "tree"].includes(w.kind)
      ? fieldsOf(w).filter((f) => isDate(f) && !f.far && !f.kept).map((f) => [colKey(w, f), f.label]) : [];
    if (dates.length) {
      const days = select_(dates, "", (v) => { if (v) { cols.push({ days_until: v }); commit(); } }, "+ Days until…");
      days.setAttribute("aria-label", "Add a column of days until a date");
      box.append(days);
    }
    if (!cols.length) box.append(el("p", { class: "muted small" }, (typeOf(w) || {}).kinds ? "None chosen: the name, the type and the status." : "None chosen: the title."));
    panel.append(box);
  }

  // ---- links
  function linksPanel(panel, w) {
    const ls = w.links || [];   // (nothing is written until a link is added)
    const box = el("fieldset", { class: "dz-cols" }, el("legend", {}, "Links"));
    const list = "dz-pages";
    if (!$(list)) document.body.append(el("datalist", { id: list }, cat.pages.map((p) => el("option", { value: p.href }, p.label))));
    ls.forEach((l, i) => {
      box.append(el("div", { class: "dz-link" },
        input(l.label, (v) => { l.label = v; changed(); }, { "aria-label": `Link ${i + 1}: words`, placeholder: "Words" }),
        input(l.href, (v) => { l.href = v.trim(); changed(); }, { "aria-label": `Link ${i + 1}: where to`, placeholder: "/views/…", list }),
        el("button", { type: "button", class: "subtle", "aria-label": `Remove link ${i + 1}`, onclick: () => { ls.splice(i, 1); changed(); drawPanel(); } }, "×")));
    });
    const pick = select_(cat.pages.map((p, i) => [String(i), p.label]), "", (v) => {
      if (v !== "") { ls.push({ ...cat.pages[+v] }); w.links = ls; changed(); drawPanel(); }
    }, "+ Add a page in Nova");
    pick.setAttribute("aria-label", "Add a page in Nova");
    box.append(pick, el("button", { type: "button", class: "subtle", onclick: () => { ls.push({ label: "", href: "" }); w.links = ls; changed(); drawPanel(); } }, "+ Another address"));
    panel.append(box);
  }

  // on a space's view a picture is followed: whoever changes the space's views changes its pictures too
  function keepPicture(w, p) { w.picture = p.ref; if (root.dataset.space) delete w.version; else w.version = p.version; }
  function picturePanel(panel, w) {
    const now = cat.pictures.find((p) => p.ref === w.picture), known = cat.pictures.map((p) => [p.ref, p.label]);
    if (w.picture && !now) known.unshift([w.picture, w.picture]);  // one the person who changes the view may not open stays as it is
    if (!known.length) panel.append(el("p", { class: "muted" }, "There is no picture that you may open yet."));
    else panel.append(field("Picture", select_(known, w.picture, (v) => {
      const p = cat.pictures.find((x) => x.ref === v);
      if (p) { keepPicture(w, p); changed(); drawCanvas(); drawPanel(); }
    }), "Its own title is used unless you give one. Whoever may not open it sees nothing here."));
    if (w.version) panel.append(el("p", { class: "muted" }, `The view shows version ${w.version}: a later change to the picture is not shown until the view is changed.`));
    if (now && w.version && now.version !== w.version) panel.append(el("button", { type: "button", class: "secondary", id: "dz-newest",
      onclick: () => { w.version = now.version; changed(); drawCanvas(); drawPanel(); } }, `Show version ${now.version}, the newest`));
    if (!w.version && w.picture) panel.append(el("p", { class: "muted" }, "The view shows the picture as it is whenever it is opened."));
    if (root.dataset.space && now) panel.append(el("button", { type: "button", class: "subtle", id: "dz-follow",
      onclick: () => { if (w.version) delete w.version; else w.version = now.version; changed(); drawCanvas(); drawPanel(); } },
      w.version ? "Follow the picture" : `Keep version ${now.version}`));
  }

  return {
    blocks: "widget", drawn: "widgets", draft: "/api/views/draft",
    extra: () => (root.dataset.space ? { space: root.dataset.space } : {}),   // a view of a space lists what is kept there
    grid: { columns: COLS, maxHeight: spec.max_height },
    palette: Object.entries(spec.kinds).filter(([, ks]) => ks.palette !== false)  // (the others are written in the view's text)
      .map(([k, ks]) => ({ id: k, label: ks.label, about: ks.about, glyph: glyph[k] || "▢" })),
    make: (k) => {
      const w = { kind: k, title: { count: "How many", picture: "" }[k] ?? spec.kinds[k].label };
      defaults(w);
      return w;
    },
    size: (k) => spec.kinds[k].size,
    of: (w) => w.kind,
    label: (w) => kindOf(w).label,
    duplicate: (copy, w) => { copy.title = (w.title || kindOf(w).label) + " (copy)"; },
    panelWhole: drawViewPanel, panelBlock: drawWidgetPanel,
    problem: (x) => x.replace(/^widget [^:]*: /, ""),
    count: (w, p) => (["links", "picture"].includes(w.kind) || w.kind.endsWith(".viewer") || w.action !== undefined ? "" : String(p.total)),
    opens: () => true,
    reread: () => {},
    words: { untitled: "Untitled", whole: "View settings", remove: "Remove this widget",
      start: "Give the view a title and add widgets; Nova checks it as you go.",
      unreachable: "Could not reach Nova to check the view." },
  };
}

document.addEventListener("DOMContentLoaded", () => {
  const ed = document.getElementById("dash-editor");
  if (ed) canvas(ed, viewKind);
});
})();
"""

JS = JS + CANVAS_JS + DASH_JS + SCREEN_JS

DASH_CSS = r"""
/* ---- dashboards: a view's widgets on a 12-column grid (/views/<id>) and the editor that places them */
/* a widget's rows (h) place it beside and under the others; they reserve no height: its card is as tall as what it
   shows (a chart of one bar is one bar high), and a card is not stretched to the height of the one beside it */
.dash-grid{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));grid-auto-rows:auto;gap:12px;
align-items:start;margin:0 0 16px}
.dash-cell{min-width:0;background:var(--raised);border-radius:var(--radius);box-shadow:var(--shadow-raised);padding:12px 16px;overflow:auto}
.dash-cell>.section{margin:0}.dash-cell>.section.card{box-shadow:none;padding:0;background:transparent}
.dash-cell h2{font-size:14px;line-height:20px;margin:0 0 8px}
.dash-cell .board{overflow-x:auto}.dash-cell .tablewrap>table{margin:0}
ul.dash-links,ul.dash-list{list-style:none;padding:0;margin:0}
ul.dash-links li,ul.dash-list li{padding:6px 0;border-top:1px solid var(--border)}
ul.dash-links li:first-child,ul.dash-list li:first-child{border-top:0}
ul.dash-links a{font-weight:500}
@media (max-width:720px){.dash-grid{display:flex;flex-direction:column;align-items:stretch}.dash-cell{grid-column:auto!important;grid-row:auto!important}}

.dz-bar{display:flex;align-items:flex-start;gap:12px;flex-wrap:wrap;margin:0 0 12px}
.dz-grow{flex:1}.dz-hist{display:inline-flex;gap:8px}
.dz-mode{display:inline-flex;border-radius:var(--radius-md);box-shadow:inset 0 0 0 1px var(--control-border);overflow:hidden}
.dz-mode button{border-radius:0;box-shadow:none;background:transparent}
.dz-mode button[aria-pressed=true]{background:var(--selected-bg);color:var(--selected-fg)}
#dz-status{font-size:13px;line-height:20px;max-width:640px;color:var(--subtle)}
#dz-status .ed-problems{margin:4px 0 0;padding-left:18px;color:var(--danger-fg)}
.dz-main{display:grid;grid-template-columns:200px minmax(0,1fr);gap:16px;align-items:start}
.dz-main[hidden],.dz-code[hidden]{display:none}
.dz-palette{background:var(--raised);border-radius:var(--radius);box-shadow:var(--shadow-raised);padding:12px;
position:sticky;top:64px;max-height:calc(100vh - 80px);overflow:auto}
.dz-palette h2{font-size:14px;line-height:20px;margin:0 0 8px}
.dz-group{font-size:12px;line-height:16px;margin:8px 0 0;color:var(--subtle);flex:none;align-self:center}
.dz-kinds{display:flex;flex-direction:column;gap:6px}
button.dz-kind{height:auto;display:grid;grid-template-columns:32px minmax(0,1fr);align-content:start;align-items:center;
text-align:left;white-space:normal;padding:8px;gap:4px 8px;cursor:grab;
background:var(--surface);box-shadow:inset 0 0 0 1px var(--border)}
button.dz-kind:hover{background:var(--neutral-hover)}
.dz-glyph{flex:0 0 32px;height:32px;border-radius:var(--radius-sm);display:grid;place-items:center;background:var(--selected-bg);
color:var(--selected-fg);font-size:12px;font-weight:700}
.dz-kl{display:contents}.dz-kl b{color:var(--fg);font-size:13px}
.dz-kl small{font-weight:400;font-size:11px;line-height:14px;color:var(--subtlest);grid-column:1/-1;
display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:3;overflow:hidden}
.dz-stage{position:relative;min-width:0}
.dz-canvas{position:relative;min-height:336px;border-radius:var(--radius);
background-color:var(--sunken);
background-image:linear-gradient(to right,var(--border) 1px,transparent 1px),linear-gradient(to bottom,var(--border) 1px,transparent 1px);
background-size:var(--colw,60px) var(--rowh,68px);background-position:-6px -6px;outline:1px dashed var(--border-bold);outline-offset:0}
.dz-canvas.drop{outline:2px solid var(--focus)}
.dz-empty{position:absolute;top:40px;left:50%;transform:translateX(-50%);width:min(420px,calc(100% - 32px));text-align:center;
color:var(--subtle);pointer-events:none;margin:0;padding:12px 16px;background:var(--raised);border-radius:var(--radius);box-shadow:var(--shadow-raised)}
.dz-w{position:absolute;display:flex;flex-direction:column;background:var(--raised);border-radius:var(--radius-md);
box-shadow:var(--shadow-raised);overflow:hidden;transition:left .12s,top .12s,width .12s,height .12s}
.dz-w:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
.dz-w.on{box-shadow:0 0 0 2px var(--brand),var(--shadow-raised)}
.dz-w.bad{box-shadow:0 0 0 2px var(--danger),var(--shadow-raised)}
.dz-w.lifted{transition:none;z-index:5;box-shadow:var(--shadow-overlay);opacity:.92}
.dz-ghost{position:absolute;border-radius:var(--radius);background:var(--selected-bg);outline:2px dashed var(--brand);z-index:1;pointer-events:none}
.dz-head{display:flex;align-items:center;gap:6px;padding:4px 4px 4px 8px;border-bottom:1px solid var(--border);
cursor:move;touch-action:none;user-select:none;min-height:32px}
.dz-grip{color:var(--subtlest);font-size:14px}
.dz-kindl{font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:var(--subtlest);white-space:nowrap}
.dz-title{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13px}
.dz-total:empty{display:none}
button.dz-x{height:24px;width:24px;padding:0;font-size:16px}
.dz-body{flex:1;min-height:0;overflow:hidden;padding:8px 12px;font-size:13px}
.dz-body .section{margin:0}.dz-body .section>h2:first-child{display:none}
.dz-body .section.card{box-shadow:none;padding:0;background:transparent}
.dz-body .stat{margin:0;font-size:32px;line-height:40px;font-weight:600}
.dz-body table{font-size:12px}.dz-body .board .col{min-width:120px}
.dz-wp{margin:0;padding-left:16px;color:var(--danger-fg);font-size:12px}
.dz-w[hidden]{display:none}
.dz-canvas.ordered{background-image:none;padding:8px 8px 1px}
.dz-w.locked .dz-grip{display:none}
.dz-readonly .dz-palette,.dz-readonly #dz-tab-add,.dz-readonly .dz-hist{display:none}
@media (min-width:761px){.dz-readonly .dz-main{grid-template-columns:minmax(0,1fr)}}
.dz-w.locked .dz-head{cursor:default}.dz-w.locked{background:var(--sunken)}
.dz-mark{height:4px;margin:-8px 0 4px;border-radius:2px;background:var(--brand)}
.dz-stage{container-type:inline-size}
.dz-canvas.ordered .dz-resize{display:none}
.dz-canvas.ordered.cols{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:12px;align-content:start;align-items:start;padding:8px}
.dz-canvas.ordered.cols>.dz-w{min-width:0;container-type:inline-size}.dz-canvas.ordered.cols>.dz-mark{grid-column:1/-1;margin:0}
.dz-w.dz-before{box-shadow:-6px 0 0 -2px var(--brand),var(--shadow-raised)}
@media (max-width:640px){.dz-canvas.ordered.cols>.dz-w{grid-column:1/-1!important}}   /* (a phone; beside its panels it is narrow on a computer too) */
@container (max-width:220px){.dz-kindl,.dz-grip{display:none}}
.dz-layout{display:flex;flex-wrap:wrap;gap:4px 12px;align-items:center}.dz-layout p{margin:0;flex:1 1 260px}
.dz-tabs{margin:0 0 8px}
#screen-editor .dz-empty{top:auto;bottom:136px}   /* in the canvas: its tabs stand above it */
.dz-tablist{display:flex;flex-wrap:wrap;gap:4px;border-bottom:1px solid var(--border);padding:0 0 4px}
.dz-tab{background:transparent;box-shadow:none;max-width:100%;overflow:hidden;text-overflow:ellipsis}
.dz-tab[aria-pressed=true]{background:var(--selected-bg);color:var(--selected-fg)}
.dz-tab.drop{outline:2px solid var(--focus)}
.dz-tabset{display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;margin:8px 0 0}
.dz-tabset label{margin:0}.dz-tabset input{width:auto;flex:1 1 120px;max-width:260px;margin:0}
.dz-resize{position:absolute;right:0;bottom:0;width:16px;height:16px;cursor:nwse-resize;touch-action:none;
background:linear-gradient(135deg,transparent 50%,var(--border-bold) 50%,var(--border-bold) 60%,transparent 60%,transparent 70%,var(--border-bold) 70%,var(--border-bold) 80%,transparent 80%)}
.dz-palette .small{font-size:12px;line-height:16px}
.sp-body .dz-field{margin:16px 0 0}.sp-body .dz-field>label{display:block;margin:0 0 6px}.sp-body .dz-row>*{margin-top:0}
.dz-rule{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr) 28px;gap:4px;align-items:start;margin:0 0 8px;
padding:6px;background:var(--sunken);border-radius:var(--radius-md)}
.dz-rule>:nth-child(3):not(button){grid-column:1/3}
.dz-rule select,.dz-rule input{margin:0}
.dz-rule .dz-del{grid-column:3;grid-row:1}
.dz-multi{grid-column:1/3;display:flex;flex-wrap:wrap}.dz-multi label.radio{margin:2px 10px 2px 0;font-size:13px}
.dz-date{display:flex;gap:4px}.dz-date .dz-n{width:72px;flex:0 0 72px}
.dz-row{display:flex;gap:4px 8px;align-items:center;flex-wrap:wrap}.dz-row select{flex:1 1 100%;min-width:0}
.dz-col,.dz-link{display:flex;gap:4px;align-items:center;margin:0 0 4px}
.dz-col .dz-cn{flex:0 0 35%;font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.dz-col input,.dz-link input{margin:0;flex:1;min-width:0}
.dz-col button,.dz-link button{height:28px;width:28px;padding:0}
.dz-quad{display:grid;grid-template-columns:1fr 1fr;gap:0 8px}
.dz-fields{margin:0;min-width:0}.dz-fields ul{list-style:none;margin:0;padding:0;max-height:360px;overflow-y:auto}
.dz-fields li{display:flex;align-items:center;gap:2px;min-height:28px}.dz-fields li label{flex:1;display:flex;align-items:center;gap:6px;margin:0;min-width:0;font-weight:400;overflow-wrap:anywhere}
.dz-fields li input{width:auto;margin:0}.dz-fields li button{width:28px;height:28px;padding:0}.dz-fields li button[aria-disabled=true]{opacity:.35}
.dz-check{margin-top:12px}
.dz-code textarea{min-height:28em}
.dz-foot{margin-top:16px}
.dz{container:dzpage/inline-size}
@container dzpage (max-width:699px){.dz-main{grid-template-columns:minmax(0,1fr)}
  .dz-palette{grid-column:1/-1;position:static;max-height:none;min-width:0}.dz-kinds{flex-direction:row;overflow-x:auto;padding:2px}
  button.dz-kind{flex:0 0 auto}}
@media (max-width:760px){.dz-main{grid-template-columns:minmax(0,1fr)}
  .dz-kl small{display:none}button.dz-kind{flex:0 0 auto;padding:6px 10px 6px 6px;grid-template-columns:24px max-content}.dz-glyph{height:24px}
  .dz-kinds{gap:4px}}
"""

CSS = CSS + DASH_CSS

# a record's work, on its own page: where it is beside the title, what can be done now under it
RECWORK_CSS = r"""
.rec-status{display:flex;flex-wrap:wrap;gap:4px 12px;align-items:center;min-height:32px}
.rs-item{display:inline-flex;gap:6px;align-items:center}
.rec-work{border:1px solid var(--line);border-radius:var(--radius);background:var(--sunken);padding:12px 16px;margin:0 0 16px}
.rec-work>*+*{margin-top:12px}
.rw-moves{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.rw-moves form.inline{margin:0}
.rw-acts,.rw-starts{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.rw-step{border-top:1px solid var(--line);padding-top:12px}.rw-step>h3{margin:0 0 8px}.rec-work>.rw-step:first-child{border-top:0;padding-top:0}
.rw-step>details.section{margin:0}.rw-step>*+details.section{margin-top:12px}.rw-step>details.section[open]>.card{margin:8px 0 0}
.rw-verbs{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:8px}
.rw-scratch>summary{cursor:pointer}.rw-scratch progress{width:12em;vertical-align:middle;margin-right:8px}
.rw-scratch .scratch-sec{border-top:1px solid var(--line);padding-top:8px;margin-top:8px}.rw-scratch .scratch-sec>h4{margin:0 0 4px}
.rw-scratch .scratch-text{border-left:3px solid var(--line-2);padding-left:12px;margin:4px 0 8px;overflow-wrap:anywhere}
.cancel-work>summary{cursor:pointer;color:var(--subtle);font-size:13px}
.sign-move{border-left:3px solid var(--line-2);padding-left:12px}
ol.timeline{list-style:none;padding:0;margin:0}
ol.timeline li{padding:6px 0;border-bottom:1px solid var(--line)}
.tl-at{display:inline-block;min-width:9em;font-size:13px}
.hist-views{margin:0 0 8px}.rw-activity+.hist-views{margin-top:12px}.hist-filters{margin:0 0 8px}.hist-filters,.compare-picks{align-items:flex-end}.hist-pages{margin:8px 0}
table.history-table tbody.hist-group{border-top:2px solid var(--border)}
table.history-table td{vertical-align:top}table.history-table .hist-kind,table.history-table td.hist-date,table.history-table .hist-change>a{white-space:nowrap}
table.history-table :is(.hist-before,.hist-after)>.muted{white-space:nowrap}table.history-table .hist-actor .who{align-items:flex-start}
table.history-table .hist-diff{margin:6px 0 0}table.history-table .hist-diff summary{cursor:pointer}
table.history-table .hist-diff .diff-text{padding:6px 8px;font-size:13px;line-height:20px;overflow-wrap:anywhere}table.history-table .hist-whole+.diff-key{margin-top:12px}
.hist-band{margin:0 0 12px}.hist-band .hist-svg{display:block;width:100%;height:auto;max-width:900px}
.hist-band .hist-strip{display:none;gap:6px}.hist-band .hist-strip li{gap:6px}.hist-band .hist-strip li+li::before{margin:0}
.hist-seg rect{stroke:var(--sunken);stroke-width:1;fill:var(--loz-default-bg)}.hist-seg text{fill:var(--loz-default-fg);font-size:12px;font-weight:700}
.hist-seg.inprogress rect{fill:var(--loz-inprogress-bg)}.hist-seg.inprogress text{fill:var(--loz-inprogress-fg)}
.hist-seg.success rect{fill:var(--loz-success-bg)}.hist-seg.success text{fill:var(--loz-success-fg)}
.hist-seg.removed rect{fill:var(--loz-removed-bg)}.hist-seg.removed text{fill:var(--loz-removed-fg)}
.hist-seg.moved rect{fill:var(--loz-moved-bg)}.hist-seg.moved text{fill:var(--loz-moved-fg)}
.hist-seg.new rect{fill:var(--loz-new-bg)}.hist-seg.new text{fill:var(--loz-new-fg)}
.hist-seg.now rect{stroke:var(--brand);stroke-width:2.5}
.hist-date{fill:var(--subtle);font-size:12px}
.hist-tick{fill:var(--fg);stroke:none}.hist-tick text{fill:var(--fg);font-size:12px}
.hist-tick .hist-ring{fill:none;stroke:var(--fg);stroke-width:2}.hist-tick .hist-line{fill:none;stroke:var(--fg);stroke-width:2.5}
.hist-stages{margin:4px 0 0}.hist-stages summary{cursor:pointer}
@media (max-width:640px){.hist-band .hist-svg{display:none}.hist-band .hist-strip{display:flex}}
@media (max-width:640px){main table.history-table.stacked:not(.kv) td:empty{display:none}}
table.history-table tbody.hist-now td{background:var(--sunken)}.hist-now .aw-mark{color:var(--link);font-weight:600;white-space:normal}
table.history-table .hist-note{margin:2px 0 0}table.history-table .hist-ran{margin:2px 0 0;font-size:.9em}
.filters.when{display:inline-flex;gap:4px;margin-left:8px}.filters.when .btn.selected{background:var(--selected-bg);color:var(--selected-fg)}
.rw-activity{border-top:1px solid var(--line);padding-top:12px}
.rw-activity>details>summary{cursor:pointer;list-style-position:outside}
.rw-activity .ra-h{display:inline;margin:0;font-size:15px}
.rw-activity .ra-then{margin:12px 0 4px;font-size:14px}
ul.ra-list{margin:8px 0 0}ul.ra-list>li{padding:2px 0}
ul.ra-started{margin:4px 0 0 20px}ul.ra-started>li{padding:2px 0}
.ra-mark{display:inline-block;width:1em;text-align:center;color:var(--subtle)}
.ra-word.bad{font-weight:600}.ra-failed .ra-mark{color:var(--danger-fg)}
.ra-live{margin:8px 0 0}
.tl-ran{margin:4px 0 0 9em}.tl-ran>summary{cursor:pointer;color:var(--subtle);font-size:13px}
@media (max-width:640px){.tl-ran{margin-left:0}}
/* a record's journey (JourneyPages): the stages it has been in, the work done in each, the moves between them */
.jr-strip{list-style:none;display:flex;flex-wrap:wrap;gap:6px 0;align-items:center;padding:0;margin:0 0 8px}
.jr-strip li{display:inline-flex;align-items:center}
.jr-strip li+li::before{content:"\203A";color:var(--subtlest);margin:0 6px}
.jr-strip a{text-decoration:none}.jr-strip a:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
.jr-strip li.now .loz{outline:2px solid var(--brand);outline-offset:1px}
.jr-legend{display:flex;flex-wrap:wrap;gap:4px 16px;margin:0 0 12px}
.jr-k{display:inline-flex;align-items:center;gap:6px;white-space:nowrap}
.jr-k .av{width:20px;height:20px;background:var(--subtle)}.jr-k .jr-mark{width:20px;height:20px;font-size:16px}
.jr-move ul.ra-list>li::before{content:"⚙︎";margin-right:6px;color:var(--subtle)}
ol.jr-stages li{border-bottom:0;padding:0}
ol.jr-stages>li.jr-stage>details{border-left:2px solid var(--line);margin-left:11px;padding:0 0 4px 20px}
ol.jr-stages>li.jr-stage.now>details{border-left-color:var(--brand)}
.jr-stage>details>summary{position:relative;display:flex;flex-wrap:wrap;gap:4px 12px;align-items:baseline;padding:8px 0 4px;
list-style:none;cursor:pointer}
.jr-stage>details>summary::-webkit-details-marker{display:none}
.jr-stage>details>summary::before{content:"";position:absolute;left:-28px;top:11px;box-sizing:border-box;width:14px;height:14px;
border-radius:50%;background:var(--surface);border:2px solid var(--border-bold)}
.jr-stage.now>details>summary::before{border-color:var(--brand);background:var(--brand)}
.jr-stage.by>details>summary::before{content:none}
.jr-dot{position:absolute;left:-33px;top:5px;display:grid;place-items:center;width:24px;height:24px;border-radius:50%;
background:var(--surface)}
.jr-dot.auto{box-sizing:border-box;border:2px solid var(--border-bold)}.jr-dot.auto .jr-mark{width:auto;height:auto;font-size:14px}
.jr-stage.now .jr-dot{box-shadow:0 0 0 2px var(--surface),0 0 0 4px var(--brand)}
.jr-stage>details:not([open])>summary::after{content:"\2026";color:var(--subtlest)}
ul.jr-lines{margin:2px 0 4px}
ol.jr-stages li.jr-line{display:flex;flex-wrap:wrap;gap:2px 8px;align-items:center;padding:3px 0;min-height:28px}
ol.jr-stages li.jr-line:is(.jr-edit,.jr-note){position:relative;padding-left:32px}.jr-line:is(.jr-edit,.jr-note)>.jr-mark{position:absolute;left:0;top:5px}
.jr-package>.jr-handnote{margin-left:0}
.jr-mark{display:inline-grid;place-items:center;flex:none;width:24px;height:24px;color:var(--subtle)}
.jr-who .who{display:inline-flex;align-items:center;gap:6px}
.jr-work.jr-person .jr-who,.jr-work.jr-agent .jr-who{order:-1}
.jr-said{color:var(--subtle)}.jr-at{margin-left:auto;white-space:nowrap}
.jr-going .jr-said,.ra-word.going,.jr-word.going{color:var(--brand);font-weight:600}
.jr-open .jr-said,.jr-taken .jr-said{color:var(--fg);font-weight:600}
.jr-none{margin:2px 0 6px}
.jr-move{margin:6px 0 8px;padding:8px 12px;border:1px solid var(--line);border-radius:var(--radius);background:var(--sunken)}
.jr-move.jr-failed{border-color:var(--danger-fg)}.jr-move.jr-going{border-color:var(--brand)}
.jr-move-head{display:flex;flex-wrap:wrap;gap:4px 8px;align-items:center}
.jr-rail{color:var(--subtlest)}.jr-arrow{color:var(--subtlest)}
.jr-tag{font-size:12px;line-height:16px;color:var(--subtle);border:1px solid var(--line);border-radius:var(--radius-sm);padding:0 4px}
.jr-wrote,.jr-handnote{margin:4px 0 0}.jr-line>.jr-handnote{flex-basis:100%;margin:0 0 2px 32px}.jr-move ul.ra-list{margin:6px 0 0 4px}
.jr-fold{margin:4px 0 0}.jr-fold>summary{cursor:pointer;color:var(--subtle);font-size:13px}
.jr-fold ul{margin:4px 0 0 20px;padding:0;color:var(--subtle);font-size:13px;list-style:disc}
ol.jr-stages .jr-fold li{padding:1px 0}
.jr-line>.jr-fold{margin:0}
.jr-passed,.jr-refused,.jr-outside,.jr-frames{flex-basis:100%;line-height:24px}.jr-passed .who{margin-right:2px}.jr-who:empty{display:none}
.jr-then{margin:8px 0 0 4px;padding-left:12px;border-left:2px solid var(--line)}.jr-then>p{margin:0 0 4px}
.jr-move.nested{border:0;background:none;padding:0;margin:0 0 4px}
.jr-live{margin:12px 0 0}
.ra-retried{display:block;margin-left:1.4em}
.jr-spin{display:inline-block;flex:none;box-sizing:border-box;width:12px;height:12px;margin-right:2px;vertical-align:-1px;
border:2px solid var(--line);border-top-color:var(--brand);border-radius:50%;animation:jr-spin .9s linear infinite}
@keyframes jr-spin{to{transform:rotate(360deg)}}
@media (prefers-reduced-motion:reduce){.jr-spin{animation:none}}
/* the mark of work an agent or an automation has (web/holder.py, agent_work_mark): it turns only while queued or worked on */
.aw-mark .jr-spin{margin-right:4px}
.c-asked{margin:0 0 12px}
.agent-queue h3 .count{font-weight:400;color:var(--subtle)}.agent-queue .aq-rows>li{padding:4px 0}
.aw-still{width:14px;height:14px;margin-right:4px;vertical-align:-2px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.aw-done .aw-still{color:var(--success-icon)}.aw-failed .aw-still{color:var(--danger-icon)}
.aw-passed .aw-still,.aw-no-worker .aw-still{color:var(--subtle)}
.aw-mark:has(>.visually-hidden) :is(.jr-spin,.aw-still){margin-right:0}
.tile .foot .aw-mark{display:inline-flex;align-items:center}
@media (max-width:640px){.jr-at{margin-left:0;flex-basis:100%}}
.jr-think{flex-basis:100%;margin:0 0 2px 32px;min-width:0}
.jr-think>summary{cursor:pointer;color:var(--subtle);font-size:13px}
.jr-think.going>summary{color:var(--link);font-weight:600}.jr-think.looped>summary{color:var(--danger-fg)}
.jr-looked{flex-basis:100%;margin:0 0 2px 32px;min-width:0}
.jr-looked>summary{cursor:pointer;color:var(--subtle);font-size:13px}
.jr-looked-list{margin:4px 0 0;padding-left:18px;font-size:13px;overflow-wrap:anywhere;max-height:320px;overflow-y:auto;
/* a list longer than its box shows a shadow on the edge that has more, as .tablewrap does */
background:linear-gradient(to bottom,var(--bg) 30%,transparent) center top/100% 40px no-repeat local,
linear-gradient(to top,var(--bg) 30%,transparent) center bottom/100% 40px no-repeat local,
radial-gradient(farthest-side at 50% 0,rgba(0,0,0,.35),transparent) center top/100% 12px no-repeat scroll,
radial-gradient(farthest-side at 50% 100%,rgba(0,0,0,.35),transparent) center bottom/100% 12px no-repeat scroll}
@media print{.jr-looked-list{max-height:none;overflow:visible;background:none}}
.jr-looked-list li{margin:0 0 4px}.jr-looked>p{margin:4px 0 0}
.jr-think-text{max-height:320px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px;line-height:1.45;
margin:4px 0 0;padding:8px 10px;background:var(--sunken);border:1px solid var(--line);border-radius:var(--radius);color:var(--subtle)}
"""

CSS = CSS + RECWORK_CSS

# a record's page: the header, the workflow strip, the open work, its content, then the tabs, then the comments; one column, no side
RECPAGE_CSS = r"""
/* the only filled area on the page: where the work is at the left, what this person may do now at the right */
.wf-strip{display:flex;flex-wrap:wrap;align-items:center;gap:12px 24px;margin:0 0 12px;padding:14px 16px;border-radius:10px;background:var(--header)}
.wfs-where{flex:1 1 320px;min-width:0;line-height:20px}.wfs-where p{margin:0}.wfs-where>.wfs{margin-bottom:4px}.wfs-where>*+*{margin-top:4px}
.wfs-acts{display:flex;flex-direction:column;align-items:flex-end;gap:8px;max-width:100%}
.wfs-acts .wfs-do{gap:8px;justify-content:flex-end}
.wf-strip :is(.btn,button){max-width:100%;height:auto;min-height:32px;white-space:normal;overflow-wrap:anywhere}
.wf-strip :is(.btn.primary,button.primary){min-height:36px;padding-inline:16px}
.record .wf-strip button[aria-disabled=true],.record .wf-strip button[aria-disabled=true]:hover{background:none;color:var(--subtle);box-shadow:inset 0 0 0 1px var(--border);cursor:default}
ol.wfs{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;align-items:flex-start;gap:8px 32px;flex:1 1 auto;min-width:0}
.wfs>li{display:flex;flex-direction:column;align-items:flex-start;gap:4px;position:relative;min-width:0}
.wfs-k{font-size:11px;line-height:16px;font-weight:700;text-transform:uppercase;letter-spacing:.04em;color:var(--subtle)}
/* the strip on a record is where it came from, where it is and where it can go next (#91): between two it can go to is "or". What does
   not fit goes on over rows, never out of sight behind a scroll. The chevron belongs to the
   stage it leads on from, so no row starts with one, and each stage keeps its moves in its own column, never wider than the strip. */
.wfs>li{max-width:min(260px,100%)}
@media (min-width:641px){.wfs>li:not(:last-child)::after{content:"\203A";content:"\203A" / "";position:absolute;right:-20px;top:0;font-size:20px;line-height:20px;color:var(--subtle)}}
.wfs>li.wfs-none{font-size:13px;line-height:20px;color:var(--subtle)}
.wf-strip .wfs>li.wfs-future:not(:last-child)::after{content:"or";content:"or" / "";right:-22px;font-size:13px}
@media (max-width:640px){.wf-strip ol.wfs{padding-right:24px}.wf-strip .wfs>li:not(:last-child)::after{content:"\203A";content:"\203A" / "";position:absolute;right:-20px;top:0;font-size:20px;line-height:20px;color:var(--subtle)}
.wf-strip .wfs>li.wfs-future:not(:last-child)::after{content:"or";content:"or" / "";right:-22px;font-size:13px}}
.wfs-open{position:absolute;left:0;right:0;top:0;height:24px;border-radius:var(--radius-sm)}.wfs-open:hover{box-shadow:0 0 0 1px var(--border)}
table.wfs-table td{vertical-align:top}table.wfs-table tr.here td{font-weight:600}
.wfs-ring{display:inline-flex;padding:2px;border:2px solid var(--link);border-radius:var(--radius-sm);animation:wfs-pulse 3s ease-in-out infinite}
@keyframes wfs-pulse{0%,100%{box-shadow:0 0 0 0 var(--link)}50%{box-shadow:0 0 0 5px transparent}}
@media (prefers-reduced-motion:reduce){.wfs-ring{animation:none}}
.wf-strip .wfs{align-items:center;font-size:12px;line-height:16px;font-weight:500;color:var(--subtle)}
.wf-strip .wfs>li .loz{display:inline;padding:0;border:0;background:none;color:inherit;font:inherit;letter-spacing:0;text-transform:none;white-space:normal;vertical-align:baseline}
.wf-strip .wfs-ring{padding:0 8px;border-color:var(--brand);border-radius:999px;background:var(--surface);color:var(--selected-fg)}
.wfs-waits:has(+.wfs-nothing),.wfs-nothing{display:inline}.wfs-waits+.wfs-nothing{margin-left:4px}
.wfs-waits form.inline{margin:0 0 0 8px}
.wf-strip .wfs>li.wfs-none{font-size:12px;line-height:16px}.wf-strip .wfs>li:not(:last-child)::after{font-size:14px;line-height:16px}
.wfs-how>summary,.wfs-why summary{display:inline;list-style:none;cursor:pointer;color:var(--subtle);text-decoration:underline;text-underline-offset:3px}
.wfs-how>summary:hover,.wfs-why summary:hover{color:var(--fg)}:is(.wfs-how,.wfs-why)>summary::-webkit-details-marker{display:none}
.wfs-how[open]>.wfs-about{margin-top:4px}
.wfs-also{color:var(--subtle)}.wfs-sep{margin:0 6px}
ol.wfs-stages{margin:12px 0}
.wfs-do{display:flex;flex-wrap:wrap;gap:4px}.wfs-do form.inline{margin:0}
.wfs-act.wfs-step>.wfs-k{display:block;font-weight:600;color:var(--fg)}
.wfs-act>.wfs-k{text-transform:none;letter-spacing:0;font-size:13px;overflow-wrap:anywhere}
.wfs-about{margin:0;max-width:80ch}

.rw-starts,.rw-aside{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 12px}
.rec-page{display:flex;flex-direction:column;gap:20px;margin:16px 0 28px}
.rec-page>*{margin-top:0;margin-bottom:0}
.rec-page>.prose{max-width:820px}
.rec-toc{border:1px solid var(--border);border-radius:var(--radius-sm);padding:6px 12px;max-width:820px}.rec-toc>summary{cursor:pointer;color:var(--subtle);font-size:13px}
.rec-files{display:flex;flex-direction:column;gap:16px}
.rec-file{margin:0;position:relative}.rec-file-unread{display:flex;flex-wrap:wrap;gap:4px 12px;align-items:center;margin-top:8px}.rec-file-unread p{margin:0}
.rec-file-head{margin:0 0 8px;display:flex;flex-wrap:wrap;gap:4px 16px;align-items:center;color:var(--subtle);font-size:12px}.rec-file-ways{display:flex;flex-wrap:wrap;gap:4px 16px;margin-left:auto}
.rec-file-head b{font-weight:400}.rec-file-ways a{color:var(--subtle);text-decoration:none}.rec-file-ways a:hover{color:var(--fg);text-decoration:underline}
.doc-frame{display:block;width:100%;height:78vh;min-height:420px;border:1px solid var(--border);border-radius:var(--radius-sm);background:var(--surface)}
.doc-image{display:block;max-width:100%;height:auto;border:1px solid var(--border);border-radius:var(--radius-sm)}
.rec-file-box{border:1px solid var(--border);border-radius:var(--radius-sm);background:var(--sunken);padding:12px 16px}.rec-file-box p{margin:0}.rec-file-box p+p{margin-top:4px}
/* the ways past the frame, and into it, are for the keyboard: over the frame while one has the focus, and out of sight else */
.doc-skip{position:absolute;z-index:3;margin:8px;padding:8px 12px;display:flex;flex-wrap:wrap;gap:4px 12px;align-items:center;font-size:var(--fs-2,14px);background:var(--surface);border-radius:8px;box-shadow:inset 0 0 0 1px var(--border),var(--shadow-overlay)}
.doc-skip:not(:focus-within){width:1px;height:1px;margin:0;padding:0;overflow:hidden;clip-path:inset(50%)}
.doc-wrap{position:relative}.doc-wrap:not(.active) .doc-frame{cursor:pointer}
.doc-wrap:not(.active)::after{content:"Click to work in the document";position:absolute;right:12px;bottom:12px;padding:2px 8px;border-radius:var(--radius-sm);background:var(--sunken);border:1px solid var(--border);font-size:var(--fs-1,12px);color:var(--subtle);pointer-events:none}
.in-force-file{border:1px solid var(--border);border-radius:var(--radius-sm);padding:6px 12px}.in-force-file>summary{cursor:pointer;color:var(--subtle);font-size:var(--fs-2,14px)}.in-force-file[open]>summary{margin-bottom:8px}
[data-redraw-cards]:empty{display:none}
.rec-cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:16px 24px;align-items:start}
.rec-cards>section{min-width:0}.rec-cards>section>*:first-child{margin-top:0}.rec-cards>section>:last-child{margin-bottom:0}
.rec-cards h2{margin:0 0 4px;font-size:16px;line-height:20px;font-weight:600}
#tabs{scroll-margin-top:72px}
.rec-tab{margin:0 0 24px}
dl.facts{display:grid;grid-template-columns:minmax(0,1fr);gap:0;margin:0}dl.facts dt{color:var(--subtle);font-size:12px;margin-top:6px}dl.facts dt:first-child{margin-top:0}dl.facts dd{margin:0;overflow-wrap:anywhere}
.rw-ends{margin-top:12px;display:flex;flex-wrap:wrap;gap:8px}
.page-comments.record-comments{max-width:none}.record-comments .c-new textarea{width:100%;box-sizing:border-box}
details.menu-pop>ul form.inline{margin:0}details.menu-pop>ul .btn{border:0;background:none;padding:0;min-height:0;font-weight:400;color:var(--link,inherit);cursor:pointer}
@media (max-width:640px){.doc-frame{height:70vh;min-height:360px}
.wfs-acts{flex:1 1 100%;align-items:stretch}.wfs-acts .wfs-do>*{flex:1 1 auto}.wfs-acts .wfs-do :is(.btn,button){width:100%;min-height:44px}}
"""
CSS = CSS + RECPAGE_CSS

# the top of a record's page (``record_head.py``), after the Nebari design system: its path, its title, the line under it and its menu
RECHEAD_CSS = r"""
.record .crumbs{margin:0 0 4px}.record .crumbs li{min-width:0;overflow-wrap:anywhere}
.record .crumbs li+li::before{content:"\203A";content:"\203A" / "";padding:0 8px;color:var(--subtlest)}
.record .crumbs a[aria-current=page]{color:var(--fg)}
.record .pagehead{margin:0}.record .pagehead h1{margin:0;font-size:28px;line-height:36px;letter-spacing:-.2px}
.rec-line{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 16px;margin:4px 0 0}
.rec-line .rl-name{font-weight:500}.rec-line .rl-k,.rl-rest dt{color:var(--subtle)}
.rec-line .rec-status{display:contents}
.rl-more>summary{list-style:none;cursor:pointer;color:var(--subtle);text-decoration:underline}.rl-more>summary::-webkit-details-marker{display:none}
.rl-more>summary:hover{color:var(--fg)}.rl-more[open]{flex-basis:100%}
.rl-rest{display:flex;flex-wrap:wrap;gap:4px 24px;margin:4px 0 0}.rl-rest>div{display:inline-flex;gap:4px;min-width:0}.rl-rest dd{margin:0;overflow-wrap:anywhere}
.rec-alert{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 8px;margin:8px 0 0}
.record .pagehead~.restriction{margin:12px 0 0}.record .rec-page:empty{margin:0 0 8px}
/* what is so and asks nothing of anyone (it is in review, so not edited) is plain text: colour is for what needs attention */
.record>.flash.info{margin:0 0 4px;padding:0;background:none;color:var(--subtle)}.record>.flash.info::before{content:none}
.record>.pagehead+.flash.info{margin-top:12px}
.record :is(.wf-strip,.rec-line,.rec-alert,.pagehead,.waiting-now)+*{margin-top:16px}
/* a badge is a pill in plain words; a state that needs nothing is plain text, on a record's page only */
:is(.record,.held) :is(.loz,.flag,.risk-low,.risk-medium,.risk-high,.flag-normal,.flag-abnormal,.flag-critical,.badge){padding:0 8px;border-radius:999px;font-weight:500;text-transform:none;letter-spacing:0}
:is(.record,.held) :is(.loz:not(.moved,.wait,.removed,.bad,.bold),.flag-normal){display:inline;padding:0;background:none;color:inherit;font-size:inherit;line-height:inherit;font-weight:400;vertical-align:baseline}
.record :is(button.secondary,.btn.secondary,button:not([class],.dz-mode *)){background:var(--surface);color:var(--fg)}
.record :is(button.secondary,.btn.secondary,button:not([class],.dz-mode *)):hover{background:var(--sunken)}
details.rec-menu>ul{width:264px;border-radius:8px;box-shadow:inset 0 0 0 1px var(--border),var(--shadow-overlay)}
details.rec-menu ul{list-style:none;margin:0;padding:4px}details.rec-menu ul ul{padding:0}details.rec-menu ul li{margin:0;padding:0}
.rec-menu li :is(a,.btn,button),details.rec-menu>ul .btn{display:block;width:100%;height:auto;min-height:0;margin:0;padding:6px 8px;border:0;border-radius:6px;
background:none;box-shadow:none;color:var(--fg);font-size:14px;line-height:20px;font-weight:400;text-align:left;text-decoration:none;white-space:normal;overflow-wrap:anywhere;cursor:pointer}
.rec-menu li :is(a,.btn,button):is(:hover,:focus-visible){background:var(--neutral);color:var(--fg)}
details.rec-menu ul li.menu-end{margin-top:4px;padding-top:4px;border-top:1px solid var(--border)}
.rec-menu .menu-end :is(a,.btn,button),.rec-menu .menu-end :is(a,.btn,button):is(:hover,:focus-visible){color:var(--danger-fg)}
/* its tabs: words 24 px apart over one thin line, the open one in the text's own colour over the brand's */
nav.tabs:is(.record *,.work-tabs){gap:0 24px;border-bottom-width:1px}nav.tabs:is(.record *,.work-tabs) a{padding:6px 0;margin-bottom:-1px}
nav.tabs:is(.record *,.work-tabs) a[aria-current]{color:var(--fg);border-bottom-color:var(--brand)}
/* those of Your work are the same row on four pages. It scrolls within itself where the page is narrower (its line is drawn inside it, or it would scroll up and
   down too), and each tab is as wide as its name in bold, so that none moves when another is the open one */
nav.tabs.work-tabs{flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none;border-bottom:0;box-shadow:inset 0 -1px var(--border)}
nav.tabs.work-tabs>a[href]{flex:none;display:flex;flex-direction:column;align-items:flex-start;justify-content:center;margin-bottom:0;outline-offset:-2px}
nav.tabs.work-tabs>a::after{content:attr(data-name);height:0;overflow:hidden;visibility:hidden;font-weight:600}
.why-not li{padding:8px 0}.why-not li+li{border-top:1px solid var(--border)}
/* why can't someone open this (``why_pages.py``): each of the seven things with its mark, and the words that say it */
.why-said>:first-child{margin-top:0}.why-said .why-head{margin:0 0 8px;font-size:16px;line-height:24px;font-weight:600;overflow-wrap:anywhere}
.why-said h3{margin:16px 0 4px;font-size:14px;line-height:20px}.why-said li{margin:0;overflow-wrap:anywhere}.why-said li p{margin:0}.why-said>ul+p{margin:16px 0}
.why-said .why-acts li{position:relative;padding:8px 0 8px 24px}.why-said .why-acts li+li{border-top:1px solid var(--border)}.why-said .why-ways li{padding:4px 0}
.why-acts li::before{position:absolute;left:0;font-weight:600;content:"\2713";content:"\2713" / "";color:var(--success-icon)}
.why-acts li.no::before{content:"\2715";content:"\2715" / "";color:var(--danger-icon)}
@media (max-width:640px){.why-said form :is(select,.filters>*){min-height:44px}.why-said form .filters>*{flex:1}}
@media (max-width:640px){.record .pagehead h1{font-size:24px;line-height:28px}
.record .pagehead .actions:has(>:is(:not(.rec-menu),.rec-add)){width:100%}.record .pagehead .actions>:is(:not(.rec-menu),.rec-add){flex:1 1 0}
.record .pagehead .actions :is(.btn,summary){min-height:44px}.rec-menu:not(.rec-add)>summary{width:44px;padding-inline:0;justify-content:center}.rec-add>summary{width:100%;justify-content:center}}
"""
CSS = CSS + RECHEAD_CSS

# the records it holds (``record_held.py``): lists with no box, whose date and state stand in the same two columns all down the page
RECHELD_CSS = r"""
.held{margin:0;scroll-margin-top:72px}.held :is(h2,h3),section.children>h2{margin:0;padding:0 0 4px;font-size:16px;line-height:20px;font-weight:600}
.held h3{font-size:14px}.held .count{font-weight:400;color:var(--subtle)}.held .via{margin-left:4px;font-size:12px;line-height:16px;font-weight:400}
.held-rows{table-layout:fixed;margin:0}.held-rows col.c-when{width:24%}.held-rows col.c-state{width:18%}
.held-rows thead th{height:0;padding:0;border:0}.held-rows td{padding:8px 16px 8px 0;overflow-wrap:anywhere}.held-rows td:last-child{padding-right:0}
.held-rows tbody tr+tr>td{border-top:1px solid var(--border)}.held-rows :is(.c-when,.c-state){color:var(--subtle)}
.held-rows tbody tr:hover>td{background:none}.held-rows tbody tr:hover .c-name>a{text-decoration:underline}
.held-rows .c-name :is(.flag,.loz){margin-left:4px}.held-rows form.inline{margin:0 0 0 8px;display:inline}
.held+p{margin:4px 0 0}.held>p{margin:4px 0 0}.held .blocked{margin:8px 0 0}
#main>.held{margin:16px 0 24px}
.links-head{margin:0;font-size:16px;line-height:20px;font-weight:600}
/* what waits for someone now: the grey of the workflow strip, or, under a strip, a list like the others */
.waiting-now{padding:12px 16px 4px;border-radius:8px;background:var(--header)}.waiting-now:empty{display:none}.wf-strip~.waiting-now{padding:0;background:none}
.waiting-now .badge.due{display:inline;padding:0;background:none;font-size:inherit;line-height:inherit;font-weight:400;color:inherit}
.file-tools .rec-add>ul{left:0;right:auto}
.rec-add>summary::after{content:"\25BE";content:"\25BE" / "";margin-left:8px}
@media (max-width:640px){main table.held-rows:not(.kv):not(.stacked){display:block;overflow:visible;white-space:normal}
.held-rows tbody{display:block}.held-rows thead{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
.held-rows tbody tr{display:flex;flex-wrap:wrap;gap:0 16px;padding:8px 0}.held-rows tbody tr+tr{border-top:1px solid var(--border)}
.held-rows tbody tr>td,.held-rows tbody tr+tr>td{width:auto;padding:0;border:0}.held-rows td.c-name{flex:1 1 100%}.held-rows td:empty{display:none}}
"""
CSS = CSS + RECHELD_CSS

# the Details tab of a record's page and the box to comment in (``record_details.py``, ``live_pages.py``)
RECDETAILS_CSS = r"""
table.rec-details,table.rec-details>tbody>tr:is(.kv-wide,:has(>.group)){display:block;width:auto}
table.rec-details>tbody{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,max(380px,40%)),1fr));gap:0 40px}
table.rec-details>tbody>tr{display:grid;grid-template-columns:136px minmax(0,1fr);padding:0}
table.rec-details>tbody>tr:is(.kv-wide,.kv-long,:has(>.group)){grid-column:1/-1}
table.rec-details>tbody>tr>:is(th,td){display:block;width:auto;padding:7px 0;white-space:normal;overflow-wrap:break-word}
table.rec-details>tbody>tr>th{padding-right:12px;color:var(--subtle)}table.rec-details>tbody>tr>td{font-weight:400}
table.rec-details>tbody>tr>.group{padding:16px 0 4px;font-size:14px;line-height:20px;font-weight:600;letter-spacing:0;text-transform:none;color:var(--fg)}
table.rec-details>tbody>tr:first-child>.group{padding-top:0}
table.rec-details td>.btn.small{display:inline;min-height:0;margin-left:4px;padding:0;border:0;background:none;box-shadow:none;font-size:12px;line-height:20px;font-weight:400;text-decoration:underline;color:var(--subtle)}
@media (max-width:640px){table.rec-details>tbody>tr{grid-template-columns:112px minmax(0,1fr)}}
/* a screen whose fields have widths or places: 12 columns, in the page's order, one column where the box is narrow */
.scr{container-type:inline-size;min-width:0;width:100%}
.scr-grid{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:12px 16px;align-items:start}
.scr-cell{min-width:0}.scr-cell>:is(label,.field,fieldset,.picker){margin:0}.scr-cell:has(>[hidden]:only-child){display:none}
@container (max-width:480px){.scr-grid>.scr-cell{grid-column:1/-1!important;grid-row:auto!important}}
table.rec-details>tbody>tr.kv-laid>td{width:auto;padding:0}
/* the Details widget: names and values in short lines, as many columns as its own width has room for */
.det{container-type:inline-size;min-width:0;width:100%;text-align:left;padding-bottom:8px}
.det-title{margin:0;padding:8px 0 2px;font-size:14px;line-height:20px;font-weight:600;color:var(--fg)}
.det-list{display:grid;grid-template-columns:minmax(0,1fr);gap:0 24px;margin:0}
.det-list>div{display:grid;grid-template-columns:minmax(0,38%) minmax(0,1fr);gap:0 8px;align-content:start;align-items:baseline;min-width:0;padding:3px 0}
.det-list dt{margin:0;color:var(--subtle);overflow-wrap:anywhere}.det-list dd{margin:0;min-width:0;overflow-wrap:anywhere}
.det-list>div.det-wide{grid-column:1/-1;grid-template-columns:minmax(0,1fr)}
@container (min-width:520px){.det-list{grid-template-columns:repeat(2,minmax(0,1fr))}}
@container (min-width:840px){.det-list{grid-template-columns:repeat(3,minmax(0,1fr))}}
table.rec-cell,table.rec-cell tbody,table.rec-cell tr,table.rec-cell th,table.rec-cell td{display:block;width:auto;min-width:0}
table.kv.rec-cell th{width:auto;white-space:normal;padding:4px 0 0;color:var(--subtle)}table.kv.rec-cell td{padding:0 0 4px;font-weight:400}
.kv-foot{display:flex;flex-wrap:wrap;gap:0 4px;margin:8px 0;font-size:12px;line-height:16px;color:var(--subtle)}.kv-foot details[open]{flex:1 0 100%}
.kv-foot details.advanced{margin:0;padding:0;border:0;background:none}
.kv-foot summary{width:fit-content;padding:0;font-size:12px;line-height:16px;font-weight:400;color:inherit;text-decoration:underline;list-style:none}
.kv-foot summary::-webkit-details-marker{display:none}.kv-foot summary:hover{color:var(--fg)}.kv-foot table.kv{margin-top:8px}
/* one line until it is pressed or holds something: then its help and its button. What was typed is never folded away */
.page-comments{margin-top:24px;padding-top:16px}.page-comments h2:not(.visually-hidden){font-size:16px;line-height:20px}
.c-new{margin:0}.c-new textarea{width:100%;box-sizing:border-box}
.c-new:not(:focus-within):has(textarea:placeholder-shown):not(:has(.c-on:not([hidden]))) textarea{display:block;height:34px;min-height:0;padding:6px 12px;resize:none;overflow:hidden;background:var(--sunken)}
.c-new:not(:focus-within):has(textarea:placeholder-shown):not(:has(.c-on:not([hidden]))) :is(small,.filters){display:none}
"""
CSS = CSS + RECDETAILS_CSS

# a record's page under a finger: what is pressed is 44 px high (a link in a sentence is not), without the page growing where there is
# room around it already
RECPHONE_CSS = r"""
@media (max-width:640px){
.record :is(.btn,button,select,input:not([type=checkbox],[type=radio],[type=hidden])),.record details.menu-pop>ul :is(a,button){min-height:44px}
.record details.menu-pop>ul a{display:flex;align-items:center}
nav.tabs:is(.record *,.work-tabs) a{display:inline-flex;align-items:center;min-height:44px;box-sizing:border-box;padding:0}
/* a link among words is pressed above and below them too, over what is only read there */
.record :is(.crumbs,.rec-line,.rec-alert,.rec-file-ways,.rec-tab) a:not(.btn,.tile,.tile-link),.record table.rec-details td>.btn.small,
.record :is(.rl-more,.wfs-how,.kv-foot details,.hist-stages,.in-force-file)>summary{position:relative;z-index:1;padding-block:14px;margin-block:-14px}
/* where such links stand under each other, their lines are as far apart */
.record table.rec-details>tbody>tr:has(>td :is(a,button))>:is(th,td),.record .rec-tab table.history-table td:has(a),.record .rec-tab ul.plain>li:has(>a){padding-block:12px}
.record :is(.work-row,details.section)>summary{min-height:44px;box-sizing:border-box;padding-block:12px}.record .thread details>summary{padding-block:14px}
/* a row of a list is pressed anywhere: its link covers it, and what else is in it is over that */
.held-rows tbody tr{position:relative;min-height:44px;box-sizing:border-box}.held-rows .c-name>a:first-of-type::after{content:"";position:absolute;inset:0}
.held-rows :is(details,form,.c-when a,.c-state a){position:relative;z-index:1}.held-rows .c-name:has(>.peek){padding-right:44px}
.held-rows details.peek{position:static}.held-rows details.peek>summary{position:absolute;z-index:1;top:0;right:0;display:grid;place-items:center;width:44px;height:44px;margin:0;padding:0}
.held-rows details.peek[open]>:not(summary){position:relative;z-index:1;margin-right:-44px}
/* and a row of what is under the record, whose state and holder are changed where they stand: a line of its own for them */
.record table.under tbody tr{position:relative;gap:0 12px;padding-block:0 4px}.record table.under tbody tr>td.t{position:static;display:flex;flex-wrap:wrap;align-items:center;gap:0 4px;min-height:44px}
.record table.under td.t>a:not(.under-fold)::after{content:"";position:absolute;inset:0}
.record table.under td:not(.t,:empty){display:flex;align-items:center;gap:4px;min-height:24px}
.record table.under td:not(.t) a{position:relative;z-index:1;display:inline-flex;align-items:center;min-height:44px}
.record table.under .under-fold{position:absolute;z-index:1;top:0;left:calc(var(--lvl,0)*16px - 10px);width:44px;height:44px;margin:0}
.c-new:not(:focus-within):has(textarea:placeholder-shown):not(:has(.c-on:not([hidden]))) textarea{height:44px;padding-block:11px}
/* and the forms its moves and its menu open */
dialog.form-modal :is(.btn,button,select,label.radio,input:not([type=checkbox],[type=radio],[type=hidden])):not(.ng *){min-height:44px}
dialog.form-modal label.radio:has(>input.opt-input){justify-content:center}dialog.form-modal .fm-close{width:44px;height:44px}
}
"""
CSS = CSS + RECPHONE_CSS

STRUCTURE_CSS = """
.st-layout{display:grid;grid-template-columns:minmax(0,1fr) 340px;gap:24px;align-items:start}
@media (max-width:1000px){.st-layout{grid-template-columns:1fr}}
.st-canvas{overflow:auto;border:1px solid var(--border);border-radius:var(--radius);background:var(--sunken);padding:8px}
.st-legend{display:flex;gap:8px 14px;align-items:center;flex-wrap:wrap;font-size:13px;color:var(--subtle);margin:0 0 6px 4px}
.st-key{display:inline-block;width:22px;height:0;border-top:2px solid var(--border-bold);vertical-align:middle}
.st-key.hand{border-top-color:var(--brand)}.st-key.field{border-top:2px dashed var(--subtlest)}
.st-svg{display:block;font:13px/1 inherit;touch-action:none;user-select:none}
.st-svg .st-node rect,.st-svg .st-root rect{fill:var(--surface);stroke:var(--border-bold);stroke-width:1}
.st-svg .st-root rect{fill:transparent;stroke-dasharray:4 3}.st-svg .st-root text{fill:var(--subtle)}
.st-svg .st-node text{fill:var(--fg)}.st-svg .st-node{cursor:grab}
.st-svg .st-node:hover rect,.st-svg .st-node:focus rect{stroke:var(--brand);stroke-width:2}
.st-svg .st-node:focus{outline:none}.st-svg .st-node:focus-visible rect{stroke:var(--focus);stroke-width:3}
.st-svg .st-node.selected rect{fill:var(--selected-bg);stroke:var(--selected-fg);stroke-width:2}
.st-svg .st-node.proposed rect{stroke:var(--warning);stroke-dasharray:5 3}
.st-svg .st-badge{fill:var(--warning-fg);font-size:11px}
.st-svg .st-node .st-also{fill:var(--subtle);font-size:11px}
.st-svg .drop rect{stroke:var(--success);stroke-width:3;fill:var(--success-bg)}
.st-svg .dragging{opacity:.75;cursor:grabbing}.st-svg.is-dragging .st-arcs{opacity:.25}
.st-svg .st-part{fill:none;stroke:var(--border-bold);stroke-width:1.5}
.st-svg .st-arc path{fill:none;stroke-width:1.5}.st-svg .st-arc text{font-size:11px}
.st-svg .st-arc.hand path{stroke:var(--brand)}.st-svg .st-arc.hand text{fill:var(--brand)}
.st-svg .st-arc.field{display:none}.st-svg.show-fields .st-arc.field{display:inline}
.st-svg .st-arc.field path{stroke:var(--subtlest);stroke-dasharray:4 3}
.st-svg .st-arc.hl path{stroke-width:3}.st-svg .st-arc.field.hl path{stroke:var(--subtle)}
.st-svg #st-arrow path{fill:var(--subtle)}
.st-side h2{margin-top:0}.st-side form.card{margin:12px 0}.st-links li{padding:4px 0}
.st-links form.inline{display:inline;margin-left:6px}
"""
CSS = CSS + STRUCTURE_CSS

STRUCTURE_JS = r"""
// The record structure (/define/structure): drag a type onto another to propose making it a part of that one (as well,
// when it has several owners: a drag takes none of them away, and the words say what a change ends), or onto "Top
// level"; hovering a type lights its links; a tick shows what reference fields point at too.
(function () {
  const svg = document.querySelector(".st-svg");
  if (!svg) return;
  const fields = document.getElementById("st-fields");
  if (fields) fields.addEventListener("change", () => svg.classList.toggle("show-fields", fields.checked));
  const light = (t, on) => svg.querySelectorAll(".st-arc").forEach((a) => {
    if (a.dataset.from === t || a.dataset.to === t) a.classList.toggle("hl", on);
  });
  svg.querySelectorAll(".st-node").forEach((n) => {
    n.addEventListener("pointerenter", () => light(n.dataset.type, true));
    n.addEventListener("pointerleave", () => light(n.dataset.type, false));
    n.addEventListener("focus", () => light(n.dataset.type, true));
    n.addEventListener("blur", () => light(n.dataset.type, false));
  });
  const sel = svg.querySelector(".st-node.selected");
  if (sel) light(sel.dataset.type, true);
  const dlg = document.getElementById("st-move");
  if (!dlg || !dlg.showModal) return;
  dlg.querySelector("[data-close]").addEventListener("click", () => dlg.close());
  let drag = null;
  const scale = () => { const r = svg.getBoundingClientRect(); return svg.viewBox.baseVal.width / r.width; };
  svg.addEventListener("pointerdown", (ev) => {
    const n = ev.target.closest(".st-node");
    if (!n || ev.button !== 0) return;
    drag = { n, x: ev.clientX, y: ev.clientY, moved: false, over: null };
  });
  window.addEventListener("pointermove", (ev) => {
    if (!drag) return;
    const dx = ev.clientX - drag.x, dy = ev.clientY - drag.y;
    if (!drag.moved && Math.hypot(dx, dy) < 6) return;
    if (!drag.moved) { drag.moved = true; drag.n.classList.add("dragging"); svg.classList.add("is-dragging"); }
    const k = scale();
    drag.n.setAttribute("transform", `translate(${dx * k},${dy * k})`);
    drag.n.style.pointerEvents = "none";
    const under = document.elementFromPoint(ev.clientX, ev.clientY);
    const over = under && under.closest(".st-node, .st-root");
    if (drag.over && drag.over !== over) drag.over.classList.remove("drop");
    drag.over = over && over !== drag.n ? over : null;
    if (drag.over) drag.over.classList.add("drop");
  });
  window.addEventListener("pointerup", () => {
    if (!drag) return;
    const d = drag; drag = null;
    if (!d.moved) return;
    d.n.removeAttribute("transform"); d.n.style.pointerEvents = ""; d.n.classList.remove("dragging");
    svg.classList.remove("is-dragging");
    const stop = (ev) => { ev.preventDefault(); d.n.removeEventListener("click", stop, true); };
    d.n.addEventListener("click", stop, true);  // a drag is not a click on the type
    setTimeout(() => d.n.removeEventListener("click", stop, true), 0);
    if (!d.over) return;
    d.over.classList.remove("drop");
    const owner = d.over.dataset.type || "", partOf = d.n.dataset.partOf, several = "several" in d.n.dataset;
    if (owner ? d.n.dataset.owners.split(" ").includes(owner) : !partOf) return;  // where it is already: no change
    const f = dlg.querySelector("form");
    f.elements.op.value = owner && several ? "add-owner" : "owner";
    f.elements.type.value = d.n.dataset.type;
    f.elements.owner.value = owner;
    const ends = partOf ? ` They will no longer be part of ${partOf}.` : "";
    dlg.querySelector("#st-move-what").textContent = !owner
      ? `Make ${d.n.dataset.label} stand alone, part of nothing?${ends}`
      : several ? `Let ${d.n.dataset.label} be part of ${d.over.dataset.label} as well? They stay part of ${partOf}. To take one away, select the type and change what it is part of.`
      : `Make ${d.n.dataset.label} part of ${d.over.dataset.label}? Each will belong to one, and be shown on its page.${ends}`;
    dlg.showModal();
    f.elements.note.focus();
  });
})();
"""
JS = JS + STRUCTURE_JS

# ---- the sign-in pages (no one signed in): a card on a quiet page, the dev sign-in's people as cards (``App.layout``,
# ``page_login`` in server.py). Everything is under ``body.auth`` or ``.pick-*``.
AUTH_CSS = r"""
body.auth{background:var(--sunken)}
body.auth .auth-main{min-height:100vh;box-sizing:border-box;display:flex;align-items:flex-start;justify-content:center;
padding:max(24px,8vh) 16px 48px}
.auth-card{width:100%;max-width:440px;box-sizing:border-box;background:var(--raised);border-radius:8px;
box-shadow:var(--shadow-raised);padding:32px}
.auth-card.wide{max-width:760px}
.auth-brand{display:flex;flex-direction:column;align-items:center;gap:8px;margin:0 0 20px;text-align:center}
.auth-mark{display:block;width:40px;height:40px;border-radius:var(--radius-md)}
.auth-org{font-size:14px;line-height:20px;font-weight:600;color:var(--subtle);overflow-wrap:anywhere}
.auth-card h1{font-size:24px;line-height:28px;text-align:center;margin:0 0 16px}
.auth-card h2{font-size:14px;line-height:20px;margin:0 0 4px}
.auth-card form.card{box-shadow:none;background:transparent;padding:0;margin:0;display:grid;gap:12px}
.auth-card form.card label{margin:0}
.auth-card form.card p{margin:0}
.auth-card button.auth-submit{width:100%;height:36px;margin-top:4px}
.auth-card .error{margin:0 0 16px}
.auth-card.wide>form.card,.auth-card.wide>.auth-note,.auth-card.wide>.error{max-width:380px;margin-left:auto;margin-right:auto}
.auth-lead{text-align:center;margin:0 0 20px}
.auth-note{font-size:12px;line-height:16px;margin:16px 0 0;text-align:center}
.auth-dev{border-top:1px solid var(--border-soft,var(--neutral-hover));margin-top:24px;padding-top:20px}
.auth-dev h2{text-align:center}.auth-dev>p{font-size:12px;line-height:16px;text-align:center;margin:0 0 16px}
.pick-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(216px,1fr));gap:12px}
.pick-grid.roomy{grid-template-columns:repeat(auto-fill,minmax(300px,1fr))}
.pick-grid form{margin:0;display:flex}
.pick-card{all:unset;box-sizing:border-box;display:flex;align-items:center;gap:12px;width:100%;min-width:0;padding:12px;
border-radius:var(--radius-sm);background:var(--raised);box-shadow:0 0 0 1px var(--card-edge);color:var(--fg);cursor:pointer;
font:inherit;transition:background .12s,box-shadow .12s}
.pick-card:hover{background:var(--neutral);box-shadow:0 0 0 1px var(--border-bold)}
.pick-card:active{background:var(--neutral-hover)}
.pick-card:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
.pick-card .av{width:36px;height:36px;font-size:13px}
.pick-text{display:flex;flex-direction:column;gap:2px;min-width:0;flex:1}
.pick-name{display:flex;align-items:center;gap:6px;min-width:0;font-weight:600;font-size:14px;line-height:20px}
.pick-nm{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.pick-name .badge{flex:none;font-weight:400}
.pick-role{font-size:12px;line-height:16px;color:var(--subtlest);display:-webkit-box;-webkit-line-clamp:2;
-webkit-box-orient:vertical;overflow:hidden;overflow-wrap:anywhere}
a.pick-card:hover{text-decoration:none;color:var(--fg)}
@media (max-width:560px){
  body.auth .auth-main{padding:16px 12px 32px}
  .auth-card,.auth-card.wide{padding:20px 16px;box-shadow:none;background:var(--raised)}
  .pick-grid,.pick-grid.roomy{grid-template-columns:1fr}
}
"""
CSS = CSS + AUTH_CSS


# The breakpoints, once (``on_tokens`` at the end of this file snaps every media query to them): a small phone, a phone, a
# narrow screen (the sidebar is a drawer under it) and a mid one. The script's own: from the narrow screen to RAIL_MAX the
# sidebar is a rail of icons, and under TREE_MIN the navigator starts folded (under ROOM_MIN on a page that draws in it, with a
# form beside the drawing: ``layout``'s ``room``).
BREAKPOINTS = (480, 640, 900, 1100)
RAIL_MAX = 1300
RAIL_ALONE = 1023   # with no second column beside it, the panel of the spaces has its words from a small laptop on
TREE_MIN = 1366
ROOM_MIN = 1700

# ---- resizable columns: the sidebar, the navigator, the content. ``COLS_BOOT`` runs in the page before the shell is
# drawn (so a saved width is there at first paint); ``COLS_JS`` (in app.js) makes the handles work. Both use the
# limits in ``COLS_BOOT``, which leaves ``window.NovaCols`` behind.
COLS_CSS = r"""
/* ---- resizable columns (wider than the menu-toggle width only) */
.col-resizer{display:none}
@media (min-width:901px){
  .shell{position:relative;grid-template-columns:var(--side-w,280px) minmax(0,1fr)}
  .shell.has-subnav{grid-template-columns:var(--side-w,280px) var(--nav-w,340px) minmax(0,1fr)}
  /* the columns' backgrounds and edges run the whole height of the page, not only the height of the window */
  .shell::before,.shell.has-subnav::after{content:"";position:absolute;top:0;bottom:0;pointer-events:none;border-right:1px solid var(--border)}
  .shell::before{left:0;width:var(--side-w,280px);background:var(--header)}
  .shell.has-subnav::after{left:var(--side-w,280px);width:var(--nav-w,340px)}
  /* the sidebar (sticky, so a stacking context of its own) is stacked above the navigator and the page's content, which come after
     it: a flyout from a rail link (z-index 30 inside the sidebar) is then not painted over by a board's columns. The resizers
     (6, after it in the markup) and the pane buttons (7) still paint over its edge; the top bar (20), its menus and dialogs
     stay above. */
  .side{z-index:6}
  .col-resizer{display:block;position:absolute;top:0;bottom:0;width:9px;z-index:6;cursor:col-resize;touch-action:none;
    outline:0;left:calc(var(--side-w,280px) - 5px)}
  .col-resizer[data-col=nav]{left:calc(var(--side-w,280px) + var(--nav-w,340px) - 5px)}
  .col-resizer::after{content:"";position:absolute;top:0;bottom:0;left:4px;width:1px;background:transparent;
    transition:background .12s,left .12s,width .12s}
  .col-resizer:hover::after{left:3px;width:3px;background:var(--border-bold,var(--border))}
  .col-resizer:focus-visible::after,.col-resizer.dragging::after{left:3px;width:3px;background:var(--brand)}
  .col-resizer:focus-visible{outline:2px solid var(--focus);outline-offset:-2px}
  html.col-resizing,html.col-resizing *{cursor:col-resize!important;user-select:none!important;-webkit-user-select:none!important}
  /* hiding a pane: a round button on the pane's edge (it follows the page down, under the top bar); a hidden pane stays as
     a thin strip (--strip-w, the same number as ``S`` in COLS_BOOT) that holds the button to bring it back; the sidebar is not
     hidden but narrowed to the rail of icons (``side-icons``, see NARROW_CSS), and the same button widens it again */
  .pane-tab{display:block;position:absolute;top:0;bottom:0;width:24px;z-index:7;pointer-events:none;
    left:calc(var(--side-w,280px) - 12px)}
  .pane-tab[data-col=nav]{left:calc(var(--side-w,280px) + var(--nav-w,340px) - 12px)}
  .pane-toggle{pointer-events:auto;position:sticky;top:68px;display:grid;place-items:center;width:24px;height:24px;padding:0;
    border-radius:50%;border:1px solid var(--border-bold,var(--border));background:var(--raised,var(--bg));color:var(--subtle);
    cursor:pointer;box-shadow:var(--shadow-raised);opacity:.75;transition:opacity .12s,background .12s,color .12s}
  .pane-toggle:hover,.pane-toggle:focus-visible,.side:hover~.pane-tab[data-col=side] .pane-toggle,
  .subnav:hover~.pane-tab[data-col=nav] .pane-toggle{opacity:1}
  .pane-toggle:hover{background:var(--neutral);color:var(--fg)}
  .pane-toggle:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
  .pane-toggle svg{width:14px;height:14px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
  html.side-icons .pane-tab[data-col=side] svg,html.nav-hidden .pane-tab[data-col=nav] svg{transform:rotate(180deg)}
  html.nav-hidden .subnav{overflow:hidden;padding:0}
  html.nav-hidden .subnav>*{display:none}
  html.nav-hidden .col-resizer[data-col=nav]{display:none}
  html.nav-hidden .pane-tab[data-col=nav]{left:calc(var(--side-w,280px) + 2px)}
  /* the sidebar's button sits on its border: the navigator's, on the strip beside it, goes lower, not on top of it */
  html.nav-hidden .pane-tab[data-col=nav] .pane-toggle{top:104px}
}
@media (max-width:900px){.pane-tab{display:none}}
"""
CSS = CSS + COLS_CSS

# Narrow screens (UI 7.4). The sidebar is a rail of icons when it is collapsed (the script sets ``side-icons`` on the page;
# each link keeps its name in its title and for a screen reader): by itself from 901 px to RAIL_MAX, by the person's choice at any
# width (the button on its edge, or the resizer dragged narrow). The navigator starts folded under TREE_MIN. Under 900 px the
# top bar keeps a search, the navigator is a button above the page's content, a table is stacked rows (each cell says its
# column) and a board scrolls by column, never the page.
NARROW_CSS = r"""
html.side-icons .side{padding:16px 4px;overflow-x:hidden}
html.side-icons .side .organization,html.side-icons .side .legal{display:none}
/* the law line leaves the rail with the words: it is the page's foot instead */
.main-legal{display:none;margin:32px 0 0;font-size:12px;line-height:16px;color:var(--subtlest)}
html.side-icons .main-legal{display:block}
.side .mono{display:none}
html.side-icons .side .sec{display:block;height:1px;margin:8px 8px;padding:0;overflow:hidden;font-size:0;line-height:0;background:var(--border)}
html.side-icons .side a.nav{justify-content:center;gap:0;padding:10px 0;font-size:0}
html.side-icons .side a.nav svg{width:20px;height:20px}
/* in the rail a link is its icon: the words stay for a screen reader (clipped, not hidden) and show as a flyout beside the link on
   hover and on keyboard focus (fixed, so the rail's own clipping cannot cut it; its height is where the link is); links that share an
   icon carry a monogram of their words on it */
html.side-icons .side a.nav .nav-t{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
html.side-icons .side a.nav:hover .nav-t,html.side-icons .side a.nav:focus-visible .nav-t{position:fixed;left:60px;top:auto;width:auto;height:auto;
  clip:auto;overflow:visible;margin-top:2px;padding:4px 8px;font-size:var(--fs-2);line-height:20px;font-weight:500;color:var(--fg);
  background:var(--raised);border:1px solid var(--border-bold);border-radius:var(--radius-md);box-shadow:var(--shadow-raised);z-index:30}
html.side-icons .side .mono{display:block;position:absolute;right:2px;bottom:0;min-width:16px;padding:0 2px;border-radius:var(--radius-xs);
  background:var(--brand);color:var(--brand-fg);font-size:var(--fs-1);font-weight:700;line-height:14px;text-align:center}
html.side-icons .side .count{position:absolute;top:0;right:2px;margin:0;min-width:16px;padding:0 4px;font-size:var(--fs-1);line-height:16px}
html.side-icons .side .count.also{margin:0;right:22px}
.search-icon{display:none}
@media (max-width:900px){
  .top form.search{display:block;position:relative;flex:1 1 120px;max-width:400px;margin:0 0 0 4px}
  .pane-tab[data-col=nav]{display:block;position:static;order:1;width:auto;height:auto;padding:8px 16px 0;pointer-events:auto}
  .pane-tab[data-col=nav] .pane-toggle{position:static;display:inline-flex;align-items:center;gap:8px;width:auto;height:32px;padding:0 12px;
    border-radius:var(--radius-md);opacity:1;font:inherit;font-weight:600}
  .pane-tab[data-col=nav] .pane-toggle{border:1px solid var(--border-bold);background:var(--raised);color:var(--subtle);cursor:pointer}
  .pane-tab[data-col=nav] .pane-toggle:hover{background:var(--neutral);color:var(--fg)}
  .pane-tab[data-col=nav] .pane-toggle svg{width:14px;height:14px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;
    stroke-linejoin:round;transform:rotate(-90deg)}
  html.nav-hidden .pane-tab[data-col=nav] svg{transform:rotate(180deg)}
  .shell>.subnav{order:2}.shell>main{order:3}
  .shell{align-content:start}  /* rows are as tall as their content: the navigator button's row is not stretched into a blank gap */
  html.nav-hidden .subnav:not(.owner-rail){display:none}
  .shell:has(.owner-rail) .pane-tab[data-col=nav]{display:none}
}
@media (min-width:901px){.pane-name{display:none}}
@media (max-width:640px){
  .top form.search{flex:0 0 36px;max-width:36px;margin:0 0 0 auto}
  .top form.search input{width:36px;min-width:0;height:32px;padding:0;color:transparent;cursor:pointer;caret-color:transparent}
  .top form.search input::placeholder{color:transparent}
  .top .search-icon{display:block;position:absolute;left:9px;top:7px;width:18px;height:18px;pointer-events:none;stroke:var(--subtle);
    fill:none;stroke-width:2;stroke-linecap:round}
  .top form.search:focus-within{position:absolute;left:8px;right:8px;top:12px;z-index:3;flex:none;max-width:none;margin:0}
  .top form.search:focus-within input{width:100%;padding:0 8px 0 36px;color:var(--fg);cursor:text;caret-color:auto}
  .top form.search:focus-within input::placeholder{color:var(--subtlest)}
  main table:not(.kv):not(.stacked){display:block;overflow-x:auto;white-space:nowrap}
  main table.stacked:not(.kv),main table.stacked:not(.kv) tbody,main table.stacked:not(.kv) tr{display:block;white-space:normal}
  main table.stacked:not(.kv){overflow:visible}
  main table.stacked:not(.kv) tr.stack-head{display:none}
  table.stacked tr{padding:8px 0;border-bottom:1px solid var(--border)}
  /* a cell is one block whatever it holds ("Title <span>v3</span>"): its label floats in the padding, a column of 6rem that takes
     no room of its own, and the content (text, spans, links) flows beside it, in one column */
  main table.stacked:not(.kv) td,main table.stacked:not(.kv) th{display:flow-root;white-space:normal;padding:4px 8px 4px calc(6rem + 16px);
    border:0;text-align:left;font-weight:400}
  main table.stacked:not(.kv) td::before,main table.stacked:not(.kv) th::before{content:attr(data-label);float:left;width:6rem;
    margin:0 8px 0 calc(-6rem - 8px);font-size:var(--fs-1);line-height:20px;font-weight:600;color:var(--subtle);overflow-wrap:anywhere}
  main table.stacked:not(.kv) td:not([data-label]),main table.stacked:not(.kv) td[data-label=""],main table.stacked:not(.kv) th:not([data-label]),
  main table.stacked:not(.kv) th[data-label=""]{padding-left:8px}
  main table.stacked:not(.kv) td:not([data-label])::before,main table.stacked:not(.kv) td[data-label=""]::before,
  main table.stacked:not(.kv) th:not([data-label])::before,main table.stacked:not(.kv) th[data-label=""]::before{display:none}
  .board{grid-auto-columns:minmax(240px,85vw);scroll-snap-type:x proximity;overscroll-behavior-x:contain}
  .board>.col{scroll-snap-align:start}
  .filters>*{max-width:100%}.filters select{width:100%!important}.filters input:not([type=checkbox]):not([type=radio]){flex:1 1 100%!important;min-width:0!important}
  details.menu-pop>ul{max-width:calc(100vw - 32px)}
  main img,main video,main iframe{max-width:100%}main pre{max-width:100%;overflow-x:auto}
}
@media (max-width:480px){
  .top .btn.create{padding:0 10px}.avatar-menu>button .chev{display:none}
}
"""
CSS = CSS + NARROW_CSS

COLS_BOOT = r"""(function(){
var P=(window.NovaPrefix&&window.NovaPrefix.prefix)||"",root=document.documentElement,HAS_NAV=@HASNAV@;
/* (a list of names, the settings' second column, needs less room than a tree) */
var D={side:{def:280,min:180,max:480,v:"--side-w"},nav:{def:root.dataset.cols?260:340,min:160,max:640,v:"--nav-w"}},CONTENT=360,S=28;
/* the settings' columns are kept apart from the work's (``data-cols`` on the page's root names whose they are) */
function key(c){var w=root.dataset.cols;return"nova.cols."+(P||"/")+(w?"."+w:"")+"."+c}
function get(c){try{var n=parseInt(localStorage.getItem(key(c)),10);return n>0?n:D[c].def}catch(e){return D[c].def}}
function put(c,n){try{if(n===D[c].def)localStorage.removeItem(key(c));else localStorage.setItem(key(c),String(n))}catch(e){}}
function wide(){return root.clientWidth||innerWidth}
/* the navigator starts folded below @TREE@ px (the content gets the room); a person's own choice, kept, wins */
function dflt(c){var w=wide();return c==="side"?w>@NARROW@&&w<=(HAS_NAV?@RAIL@:@ALONE@):c==="nav"&&(root.dataset.room==="closed"||w<@TREE@||"room"in root.dataset&&w<@ROOM@)}
function saved(c){try{var v=localStorage.getItem(key(c)+".hidden");if(v==="1")return true;if(v==="0")return false}catch(e){}return null}
function got(c){var v=saved(c);return v===null?dflt(c):v}
/* the sidebar's own look follows its own state: collapsed it is a rail of icons, R wide; wider it is full (words). A person's
   choice, kept (the ".hidden" key: "1" the rail, "0" full), wins; by default, from 901 px to @ALONE@ px it is the rail (the
   content gets the room), to @RAIL@ px beside a second column, and wider windows have it full. The window is asked again each time (a resize moves the default). */
var R=56;
function cl(c,n,max){return Math.max(D[c].min,Math.min(max==null?D[c].max:Math.min(D[c].max,max),Math.round(n)))}
function room(){return(root.clientWidth||innerWidth)-CONTENT}
var want={side:get("side"),nav:get("nav")},now={},sv={side:saved("side")},hid={side:got("side"),nav:HAS_NAV&&got("nav")};
function eff(c){return c==="side"?hid.side?R:now.side:hid[c]?S:now[c]}
function fit(){
  if(sv.side===null)hid.side=dflt("side");
  now.nav=HAS_NAV?cl("nav",want.nav,room()-(hid.side?R:D.side.min)):want.nav;
  now.side=cl("side",want.side,room()-(HAS_NAV?eff("nav"):0));
  if(HAS_NAV)now.nav=cl("nav",want.nav,room()-eff("side"));
  root.style.setProperty(D.side.v,eff("side")+"px");
  root.style.setProperty(D.nav.v,eff("nav")+"px");
  root.classList.toggle("side-icons",hid.side&&wide()>@NARROW@);
  root.classList.toggle("nav-hidden",hid.nav);
  try{root.dispatchEvent(new Event("nova-cols"))}catch(e){}
}
/* fold the navigator, or collapse the sidebar to the rail (v true) or widen it (v false); ``keep`` false changes it for now only
   (a drag keeps it when it ends); what equals the default is not kept at all */
function hide(c,v,keep){
  if(c==="nav"&&!HAS_NAV)return;
  v=!!v;
  if(c==="side")sv.side=v===dflt(c)?null:v;
  hid[c]=v;
  if(keep!==false)try{if(v===dflt(c))localStorage.removeItem(key(c)+".hidden");else localStorage.setItem(key(c)+".hidden",v?"1":"0")}catch(e){}
  fit();
}
function maxOf(c){return c==="side"?Math.min(D.side.max,Math.max(D.side.min,room()-(HAS_NAV?eff("nav"):0))):
  Math.min(D.nav.max,Math.max(D.nav.min,room()-eff("side")))}
window.NovaCols={D:D,R:R,want:want,now:now,hid:hid,eff:eff,hide:hide,fit:fit,put:put,maxOf:maxOf,dflt:dflt,hasNav:HAS_NAV};
fit();
})();""".replace("@TREE@", str(TREE_MIN)).replace("@ROOM@", str(ROOM_MIN)).replace("@RAIL@", str(RAIL_MAX)).replace("@ALONE@", str(RAIL_ALONE)).replace("@NARROW@", str(BREAKPOINTS[2]))

COLS_JS = r"""
// The column handles: drag, arrow keys (Shift: bigger steps), double-click or Enter to go back to the default. The sidebar's
// look follows its width: dragged (or stepped) narrower than SNAP it is the rail of icons (R wide, the full width kept for the
// way back), wider than SNAP it is full again.
(function () {
  const C = window.NovaCols;
  const SNAP = 120;
  const handles = document.querySelectorAll(".col-resizer");
  if (!C || !handles.length) return;
  const narrow = window.matchMedia("(max-width:900px)");
  function show() { C.fit(); aria(); }
  function aria() {
    handles.forEach((h) => {
      const c = h.dataset.col;
      h.setAttribute("aria-valuenow", String(C.eff(c)));
      h.setAttribute("aria-valuemin", String(c === "side" ? C.R : C.D[c].min));
      h.setAttribute("aria-valuemax", String(C.maxOf(c)));
    });
  }
  // ``keep`` false (a drag in progress) changes what is drawn only; the drag's end keeps it
  function set(c, px, keep) {
    if (c === "side") {
      if (px < SNAP) { C.hide("side", true, !!keep); show(); return; }
      C.hide("side", false, !!keep);
    }
    C.want[c] = Math.max(C.D[c].min, Math.min(C.maxOf(c), Math.round(px)));
    show();
    if (keep) C.put(c, C.want[c]);
  }
  function reset(c) {
    C.want[c] = C.D[c].def;
    C.put(c, C.want[c]);
    if (c === "side") C.hide("side", C.dflt("side"));
    show();
  }
  function origin(h) { return h.parentNode.getBoundingClientRect().left; }
  handles.forEach((h) => {
    const c = h.dataset.col;
    let before = 0;   // the width kept when the drag began: a sidebar dragged down to the rail goes through its least width on the way
    h.addEventListener("pointerdown", (ev) => {
      if (narrow.matches || (ev.button !== undefined && ev.button !== 0)) return;
      ev.preventDefault();
      before = C.want[c];
      h.setPointerCapture(ev.pointerId);
      h.classList.add("dragging");
      document.documentElement.classList.add("col-resizing");
    });
    h.addEventListener("pointermove", (ev) => {
      if (!h.hasPointerCapture(ev.pointerId)) return;
      const x = ev.clientX - origin(h);
      set(c, c === "side" ? x : x - C.eff("side"), false);
    });
    const end = (ev) => {
      if (!h.classList.contains("dragging")) return;
      h.classList.remove("dragging");
      document.documentElement.classList.remove("col-resizing");
      if (h.hasPointerCapture(ev.pointerId)) h.releasePointerCapture(ev.pointerId);
      if (c === "side" && C.hid.side) C.want.side = before;   // a drag that ends on the rail keeps the full width it began with
      C.put(c, C.want[c]);
      if (c === "side") C.hide("side", C.hid.side);
    };
    h.addEventListener("pointerup", end);
    h.addEventListener("pointercancel", end);
    h.addEventListener("lostpointercapture", end);
    h.addEventListener("dblclick", () => { reset(c); });
    h.addEventListener("keydown", (ev) => {
      const step = ev.shiftKey ? 64 : 16;
      const rail = c === "side" && C.hid.side;
      let to = null;
      if (ev.key === "Enter") { ev.preventDefault(); reset(c); return; }
      // the rail has no steps: a key towards wider gives the full sidebar at its last width; stepping the full one under its
      // least width (or Home) gives the rail
      if (ev.key === "ArrowLeft") to = rail ? 0 : C.now[c] - step;
      else if (ev.key === "ArrowRight") to = rail ? C.want[c] : C.now[c] + step;
      else if (ev.key === "Home") to = c === "side" ? 0 : C.D[c].min;
      else if (ev.key === "End") to = C.maxOf(c);
      if (to === null) return;
      ev.preventDefault();
      if (c === "side" && to < C.D.side.min) to = 0;
      set(c, to, true);
    });
  });
  window.addEventListener("resize", show);
  document.documentElement.addEventListener("nova-cols", aria);   // the button, or the "[" key, folds or widens the sidebar
  show();
})();
// Hiding a pane: the round button on its edge (and, for the sidebar, the "[" key; the sidebar is not hidden but narrowed to the
// rail of icons, and widened again). The state is saved the way the widths are (NovaCols, in the page before the shell is
// drawn), so the next page is drawn that way from its first paint.
(function () {
  const C = window.NovaCols;
  const buttons = document.querySelectorAll(".pane-toggle");
  if (!C || !buttons.length) return;
  const narrow = window.matchMedia("(max-width:900px)");
  const name = { side: "sidebar", nav: "navigator" };
  function sync() {
    buttons.forEach((b) => {
      const c = b.dataset.col, hidden = !!C.hid[c];
      const verb = c === "side" ? (hidden ? "Widen the " : "Collapse the ") : (hidden ? "Show the " : "Hide the ");
      b.setAttribute("aria-expanded", String(!hidden));
      const what = b.dataset.name || name[c];
      b.setAttribute("aria-label", verb + what);
      b.setAttribute("title", verb + what + (c === "side" ? " ([)" : ""));
    });
  }
  function toggle(c) { C.hide(c, !C.hid[c]); sync(); }
  document.documentElement.addEventListener("nova-cols", sync);   // a drag of the sidebar's edge can fold or widen it
  buttons.forEach((b) => b.addEventListener("click", () => toggle(b.dataset.col)));
  document.addEventListener("keydown", (ev) => {
    if (ev.key !== "[" || ev.ctrlKey || ev.metaKey || ev.altKey || ev.defaultPrevented || narrow.matches) return;
    const t = ev.target;
    if (t && t.closest && t.closest("input,textarea,select,[contenteditable],[role=textbox],.cm-editor,.ProseMirror")) return;
    ev.preventDefault();
    toggle("side");
  });
  sync();
})();
"""
JS = JS + COLS_JS

# Tables as stacked rows on a phone, and refusals tied to their fields (UI 7.4, 7.3). A table with one header row and the same
# cells in every row gets each cell's column name (``data-label``) and the class ``stacked``; the style sheet stacks it under 640 px.
# A refusal's reason that starts with a field's label marks that field invalid and described by it (``aria-describedby``).
NARROW_JS = r"""
(function () {
  const SKIP = ".kv,.fates,.parts,.connections,.rows,.cal,.chart,.nostack";
  const INSIDE = ".nostack,.prose,fieldset.grid,.md-surface,.live-surface,[contenteditable]";
  // a table is stacked once it has a header row and two rows of the same cells; it is checked again each time the page changes
  // (a table drawn empty and filled by script, rows added to a stacked one), and ``data-stack`` is set only when it is stacked
  function stack(t) {
    if (t.matches(SKIP) || t.closest(INSIDE)) return;
    const rows = [...t.rows];
    if (rows.length < 2) return;
    const head = rows[0], n = head.cells.length;
    if (n < 2 || ![...head.cells].every((c) => c.tagName === "TH")) return;
    if (rows.some((r) => r.cells.length !== n || [...r.cells].some((c) => c.colSpan > 1 || c.rowSpan > 1))) return;
    const names = [...head.cells].map((c) => c.textContent.replace(/\s+/g, " ").trim());
    t.setAttribute("role", "table");
    rows.forEach((r, i) => {
      if (r.getAttribute("role") !== "row") r.setAttribute("role", "row");
      [...r.cells].forEach((c, j) => {
        if (!c.hasAttribute("role")) c.setAttribute("role", i === 0 ? "columnheader" : c.tagName === "TH" ? "rowheader" : "cell");
        if (i && !c.hasAttribute("data-label")) c.setAttribute("data-label", names[j]);
      });
    });
    head.classList.add("stack-head");
    t.classList.add("stacked");
    t.dataset.stack = "1";
  }
  // a refusal's reason is tied to a field of the form it belongs to: the form it is in, else the nearest form that follows it in
  // the same dialog or page (a refusal is drawn above its form), else one that precedes it; never a field of another form
  let forms = new WeakMap();   // a form's labelled fields, read once for each pass
  function fieldsOf(form) {
    if (forms.has(form)) return forms.get(form);
    const fields = [];
    form.querySelectorAll("label").forEach((l) => {
      const c = l.querySelector("input:not([type=hidden]):not([type=checkbox]):not([type=radio]),select,textarea");
      if (!c) return;
      const copy = l.cloneNode(true);
      copy.querySelectorAll("input,select,textarea,small,.req,.visually-hidden").forEach((n) => n.remove());
      const words = copy.textContent.replace(/[*:]/g, "").replace(/\s+/g, " ").trim().toLowerCase();
      if (words) fields.push([words, c]);
    });
    forms.set(form, fields);
    return fields;
  }
  function match(fields, said) {
    let best = null;
    for (const f of fields) {
      const w = f[0];
      if (said.startsWith(w) && (said.length === w.length || !/[a-z0-9]/.test(said[w.length])) && (!best || w.length > best[0].length)) best = f;
    }
    return best;
  }
  function candidates(li) {
    const own = li.closest("form");
    if (own) return [own];
    for (let n = li.parentElement; n; n = n.parentElement) {
      const all = [...n.querySelectorAll("form")];
      if (!all.length) continue;
      const after = all.filter((f) => li.compareDocumentPosition(f) & Node.DOCUMENT_POSITION_FOLLOWING);
      return [...after, ...all.filter((f) => !after.includes(f)).reverse()];
    }
    return [];
  }
  function tie() {
    forms = new WeakMap();
    document.querySelectorAll("ul.problems li, .flash.error ul li").forEach((li, i) => {
      if (li.dataset.tied) return;
      const said = li.textContent.trim().toLowerCase();
      let best = null;
      for (const form of candidates(li)) { best = match(fieldsOf(form), said); if (best) break; }
      if (!best) return;
      li.dataset.tied = "1";
      li.id = li.id || "form-problem-" + i;
      const c = best[1], by = (c.getAttribute("aria-describedby") || "").split(/\s+/).filter(Boolean);
      if (!by.includes(li.id)) by.push(li.id);
      c.setAttribute("aria-invalid", "true");
      c.setAttribute("aria-describedby", by.join(" "));
      const clear = () => c.removeAttribute("aria-invalid");   // changing the field answers the refusal
      c.addEventListener("input", clear, { once: true });
      c.addEventListener("change", clear, { once: true });
    });
  }
  // for a part of the page drawn again (``wire``): its tables are stacked before anything asks where things are. A page
  // laid out before that is shorter than it is about to be, and the browser takes a reader far down it up to where it ends.
  window.PH.stack = (root) => root.querySelectorAll("table").forEach((t) => { if (t.closest("main, dialog")) stack(t); });
  let queued = false;
  function run() {
    queued = false;
    window.PH.stack(document);
    tie();
  }
  function later() { if (!queued) { queued = true; requestAnimationFrame(run); } }
  run();
  new MutationObserver(later).observe(document.body, { childList: true, subtree: true });
})();
"""
JS = JS + NARROW_JS

# a file larger than a file input's limit is refused where it is chosen, before anything is sent (``data-max-bytes``)
FILE_LIMIT_JS = """
document.addEventListener("change", (ev) => {
  const input = ev.target;
  if (!input || input.type !== "file" || !input.dataset.maxBytes) return;
  const max = Number(input.dataset.maxBytes), big = Array.from(input.files || []).find((f) => f.size > max);
  const mb = (n) => (Math.round(n / 104857.6) / 10).toString().replace(/\\.0$/, "");
  input.setCustomValidity(big ? "This file is " + mb(big.size) + " MB; a file may be at most " + mb(max) + " MB." : "");
  if (big) input.reportValidity();
});
"""
JS = JS + FILE_LIMIT_JS

# every link to work lands on its record's Work tab at ``#work-<item>``: that row opens, and is scrolled to
WORK_JS = """
(function () {
  function open() {
    const m = /^#(work-[\\w-]+)$/.exec(location.hash || "");
    const row = m && document.getElementById(m[1]);
    if (!row || row.tagName !== "DETAILS") return;
    row.open = true;
    row.scrollIntoView({block: "start"});
  }
  window.addEventListener("hashchange", open);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", open); else open();
})();
"""
JS = JS + WORK_JS

WORK_CSS = """
.work-rows{display:flex;flex-direction:column;gap:8px}
.work-row{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);padding:8px 16px}
.work-row:target{border-color:var(--selected-fg)}
.work-row>summary{cursor:pointer}
.work-body{margin-top:8px}
.work-body p{margin:4px 0}
"""
CSS = CSS + WORK_CSS

# first in the script: what the page says about the app's prefix (``prefix.py``), or addresses as they are
from .picker import MANY  # noqa: E402
from .prefix import JS_SHIM  # noqa: E402
JS = JS_SHIM + JS.replace("PICKER_MANY", str(MANY))

# the outline of spaces (``outline.py``)
from .outline_assets import OUTLINE_CSS, OUTLINE_JS  # noqa: E402
CSS = CSS + OUTLINE_CSS
JS = JS + OUTLINE_JS

# a value changed where a list shows it (``in_place.py``)
from .in_place_assets import IN_PLACE_CSS, IN_PLACE_JS  # noqa: E402
CSS = CSS + IN_PLACE_CSS
JS = JS + IN_PLACE_JS

from .add_here_assets import ADD_HERE_CSS, ADD_HERE_JS  # noqa: E402
CSS = CSS + ADD_HERE_CSS
JS = JS + ADD_HERE_JS

# a view that follows the records (``view_live.py``)
from .view_live_assets import VIEW_LIVE_CSS, VIEW_LIVE_JS  # noqa: E402
CSS = CSS + VIEW_LIVE_CSS
JS = JS + VIEW_LIVE_JS

# the list an action gives, asked for once its page is drawn (``list_pages.py``)
from .list_pages import LIST_JS  # noqa: E402
JS = JS + LIST_JS

from .state_menu_assets import STATE_MENU_CSS, STATE_MENU_JS  # noqa: E402
CSS = CSS + STATE_MENU_CSS
JS = JS + STATE_MENU_JS

# what is under a record (``under_pages.py``)
from .under_assets import UNDER_CSS, UNDER_JS  # noqa: E402
CSS = CSS + UNDER_CSS
JS = JS + UNDER_JS

# who may see and change a record (``limit_pages.py``)
from .limit_assets import LIMIT_CSS, LIMIT_JS  # noqa: E402
CSS = CSS + LIMIT_CSS
JS = JS + LIMIT_JS

# what a specification says (``specification_lines.py``)
from .specification_assets import SPECIFICATION_CSS, SPECIFICATION_JS  # noqa: E402
CSS = CSS + SPECIFICATION_CSS
JS = JS + SPECIFICATION_JS

# the settings' columns (``settings_pages.py``)
from .settings_assets import SETTINGS_CSS, SETTINGS_JS  # noqa: E402
CSS = CSS + SETTINGS_CSS
JS = JS + SETTINGS_JS

# ---- the tokens, once: type scale, radii and breakpoints
# The style sheet is written in pieces, by many hands; this is the one place that holds it to the tokens (the type scale
# --fs-1..7, the radii and ``BREAKPOINTS``), so a size or width written by hand lands on the nearest of them. A diagram's
# text (SVG, drawn in the diagram's own units) keeps its size.
import re  # noqa: E402

TYPE_SCALE = (12, 14, 16, 20, 24, 28, 32)
_RADII = {1: "xs", 2: "xs", 6: "sm", 7: "sm", 8: "md", 9: "pill", 10: "", 16: "pill", 999: "pill"}
_SVG_PART = re.compile(r"^(?:text(?:[.:\[].*)?|\.(?:lc-\w+|st-svg|tl-tick|tl-band|tl-todaylabel|tl-name"
                       r"|vl-tick|vl-label)\b.*)$")


def _scale_of(px: int) -> int:
    """The step of the type scale (1..7) nearest a size; between two, the larger."""
    return 1 + min(range(len(TYPE_SCALE)), key=lambda i: (abs(TYPE_SCALE[i] - px), -TYPE_SCALE[i]))


def _is_svg_text(selector: str) -> bool:
    for part in selector.split(","):
        for word in re.split(r"[\s>+~]+", part.strip()):
            if _SVG_PART.match(word) or any(_SVG_PART.match(w) for w in re.findall(r"(?:^|(?<=\)))text(?:\.[\w-]+)+", word)):
                return True
    return False


def _snap_media(m: re.Match) -> str:
    """A width query lands on a breakpoint so that the rule never applies more widely than it was written: a ``max-width`` goes
    down to the breakpoint at or below it (700 -> 640, 767 -> 640), a ``min-width`` up to the one just over a breakpoint at or
    above it (700 -> 901). One past the last breakpoint, or under the first, is left as written."""
    def one(w: re.Match) -> str:
        kind, n = w.group(1), int(w.group(2))
        if kind == "max":
            down = [b for b in BREAKPOINTS if b <= n]
            return f"max-width:{down[-1]}px" if down else w.group(0)
        up = [b + 1 for b in BREAKPOINTS if b + 1 >= n]
        return f"min-width:{up[0]}px" if up else w.group(0)
    return re.sub(r"(max|min)-width:\s*(\d+)px", one, m.group(0))


def on_tokens(css: str) -> str:
    """``css`` with every media width on a breakpoint, every font size on the scale (``var(--fs-n)``) and every plain corner
    radius a radius token."""
    kept: list[str] = []
    css = re.sub(r"/\*.*?\*/", lambda m: kept.append(m.group(0)) or f"\0{len(kept) - 1}\0", css, flags=re.S)

    def rule(m: re.Match) -> str:
        selector, body = m.group(1), m.group(2)
        if not _is_svg_text(selector):
            body = re.sub(r"font-size:(\d+)px", lambda f: f"font-size:var(--fs-{_scale_of(int(f.group(1)))})", body)
            body = re.sub(r"(font:(?:[^;}]*?\s)?)(\d+)px(?=[/\s])", lambda f: f"{f.group(1)}var(--fs-{_scale_of(int(f.group(2)))})", body)
        body = re.sub(r"border-radius:(\d+)px(?=\s*(?:;|$|!important))",
                      lambda r: f"border-radius:var(--radius{'-' + _RADII[int(r.group(1))] if _RADII.get(int(r.group(1))) else ''})"
                      if int(r.group(1)) in _RADII else r.group(0), body)
        return f"{selector}{{{body}}}"

    css = re.sub(r"@media[^{]*", _snap_media, css)
    css = re.sub(r"([^{}]*)\{([^{}]*)\}", rule, css)
    return re.sub(r"\0(\d+)\0", lambda m: kept[int(m.group(1))], css)


CSS = on_tokens(CSS)
