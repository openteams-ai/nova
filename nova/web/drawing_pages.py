"""What the approver of a drawing is shown before they sign: the code they answer for, what it changes from the code in force, the columns
it needs and the pictures it reaches (``nova/drawings.py``). Mixed into the site."""
from __future__ import annotations

import difflib
import html

from .. import drawings, pictures, specifications

e = html.escape
MODEL = "<p>A model wrote this code.</p>"


class DrawingPages:
    def signs_over(self, me: dict, rt, ref: str, rec: dict) -> str:
        """The part of a signed move's dialog that says what is signed, where the type has one: a drawing's code, a specification's
        spaces and what it changes (``SpecificationPages``). Empty for any other."""
        if rt.id in specifications.KINDS:
            return self.set_link(me, ref) + self.specification_over(me, rt, ref, rec)
        if rt.id != drawings.DRAWING_TYPE:
            return ""
        code = str(rec.get("code") or "")
        now = drawings.in_force(self.hub, me, ref)
        changes = ""
        if now:
            lines = difflib.unified_diff(now.code.splitlines(), code.splitlines(), f"in force (version {now.version})", "this version", lineterm="")
            changes = f'<h3>What it changes</h3><pre class="diff">{self._diff(chr(10).join(lines))}</pre>'
        needs = "".join(f'<li><code>{e(n["column"])}</code>{e(" (" + n["kind"] + ")" if n.get("kind") else "")}{e(": " + n["about"] if n.get("about") else "")}</li>'
                        for n in rec.get("needs") or [] if n.get("column"))
        seen, hidden = drawings.pictures(self.hub, me, ref)
        links = "".join(f'<li><a href="{e(self.record_href(p["resourceType"] + "/" + p["id"]))}">{e(self.hub.title(p))}</a>'
                        + (f' <b>would not be drawn</b>: {e("; ".join(short))}' if (short := pictures.lacks(self.hub, me, p, rec.get("needs") or [])) else "")
                        + "</li>" for p in seen)
        return (f'<div class="signs-over"><h3>Pictures it reaches</h3><p>{e(drawings.reach_in_words(seen, hidden))}</p>'
                + (f'<ul class="plain">{links}</ul>' if links else "")
                + (f"<h3>Columns it needs</h3><ul class='plain'>{needs}</ul>" if needs else "")
                + f'{changes}<h3>The code</h3>{MODEL if drawings.by_model(self.hub, ref) else ""}<pre class="code" tabindex="0">{e(code)}</pre></div>')
