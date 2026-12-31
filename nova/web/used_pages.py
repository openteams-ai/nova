"""Where a definition is used, on its page and to whoever approves a change of it, and every space with what it is set up by, on Setup's
(``nova/where_used.py``). A space the reader may not open is counted, never named. Mixed into the site."""
from __future__ import annotations

import html

from .. import permission_lines, schema, setup_flow, specifications, visibility
from ..hub import _and

e = html.escape


class UsedPages:
    def spaces_told(self, me: dict, refs) -> tuple[list[str], int]:
        """Of these spaces, those the reader may open, and how many others there are."""
        refs = list(refs)
        seen = [s for s in refs if self._may_read(me, s.partition("/")[0]) and self._seen(me, s)]
        return seen, len(visibility.kept_quiet(self.reach_of(me), [s for s in refs if s not in seen]))

    def used_section(self, me: dict, kind: str, did: str) -> str:
        """Which definitions name this one and which spaces it counts in; for a policy owner, how many records too. A view is on no record, nor is Setup's workflow
        or a settings page."""
        hub = self.hub
        if kind in ("view", "settings", setup_flow.KIND):
            return ""
        named = [ref for k, d in hub.used_by(kind, did) if (ref := f"{k}/{d}" if k in specifications.KINDS else hub.definition_ref(k, d))]
        may_say = ""
        if kind == "type":
            named = [ref for ref in named if ref.partition("/")[0] != permission_lines.TYPE]
            may_say = self._permissions_naming(me, did)
        links = "".join(f"<li>{e(hub.record_type(r.partition('/')[0]).label)}: {self.record_link(r)}</li>" for r in named)
        return (f'<div class="section" id="used"><h2>Where it is used</h2>{self._reached(me, [(kind, did)])}'
                + (f'<p>These name it:</p><ul class="plain">{links}</ul>' if links else "") + may_say + "</div>")

    def _permissions_naming(self, me: dict, did: str) -> str:
        """Of a record type: the permission specifications with a line for it, each for whoever may read it, and where none has one, that
        its records are closed."""
        hub = self.hub
        rt = hub.record_types().get(did)
        if rt is None:
            return ""
        if rt.data_class == permission_lines.SCHEME:
            return f"<p>{e(permission_lines.WHO_WRITES)}.</p>"
        refs = [ref for ref in dict.fromkeys([permission_lines.STANDARD, *sorted(permission_lines.said(hub))])
                if permission_lines.by_type_of((specifications.says(hub, ref) or {}).get("lines") or [])(rt) is not None]
        if refs:
            links = "".join(f"<li>{self.record_link(ref)}</li>" for ref in refs if hub.may(me, "view", ref))
            if not links:
                return "<p>Who may do what with its records is said by permission specifications you may not open.</p>"
            return f'<p>Who may do what with its records is said by:</p><ul class="plain permission-naming">{links}</ul>'
        if rt.abstract or not rt.data_class or not permission_lines.written(hub):
            return ""
        return ("<p>No permission specification names it yet, so nobody but the organization's owner opens its records. "
                f'<a href="/records/{permission_lines.TYPE}">Permission specifications</a></p>')

    def reach_note(self, me: dict, parts: list[tuple[str, str]]) -> str:
        """For whoever may approve a change of these definitions: what it reaches, before they sign."""
        if not self._counts_told(me) or all(kind in ("view", "settings", setup_flow.KIND) for kind, _ in parts):
            return ""
        return f'<div class="reach"><h3>What it reaches</h3>{self._reached(me, parts)}</div>'

    def views_note(self, gone: dict[str, list[dict]]) -> str:
        """On a change that removes fields of record types (``Hub.fields_gone``): the views that read one, of those the reader may open, and
        in the same words whatever the others are, that no other is named."""
        if not gone:
            return ""
        views = self.hub.views_that_read(self.reader(), gone)
        rows = "".join(f'<li><a href="{e(self.view_href(v.id, self.hub.view_ref(v.id)))}">{e(v.title)}</a>'
                       f'{f", in {self.record_link(v.space)}" if v.space else ""}: {e(_and(read))}</li>' for v, read in views)
        words = f'{schema.counted(len(views), "view")} that you may open {"reads" if len(views) == 1 else "read"} a field this removes:' if views else \
            "No view that you may open reads a field this removes."
        return (f'<div class="reach views-lose"><h3>Views that read what it removes</h3><p>{e(words)}</p>'
                + (f'<ul class="plain">{rows}</ul>' if rows else "")
                + '<p class="muted">A view that you may not open is neither named nor counted here.</p></div>')

    def _counts_told(self, me: dict) -> bool:
        """How many records there are is told to policy owners, who approve: some may be of types that others don't read."""
        return me["kind"] == "person" and self.hub.is_policy_owner(me)

    def _reached(self, me: dict, parts: list[tuple[str, str]]) -> str:
        reach = self.hub.reach_of(parts)
        seen, hidden = self.spaces_told(me, reach.spaces)
        words = specifications.spaces_in_words(len(seen), hidden)
        if self._counts_told(me):
            words = " and ".join([*([words] if words else []), schema.counted(reach.records, "record")])
        links = "".join(f"<li>{self.record_link(s)}</li>" for s in seen)
        return f'<p>{e(words[:1].upper() + words[1:]) or "No space"}.</p>' + (f'<ul class="plain">{links}</ul>' if links else "")

    def spaces_overview(self, me: dict) -> str:
        """Every space with the specifications it is set up by."""
        spaces = self.hub.spaces_set_up()
        seen, hidden = self.spaces_told(me, spaces)
        kinds = [k for k in specifications.KINDS.values() if any(k.type in set_up for set_up in spaces.values())]
        if not kinds:
            return ""
        rows = "".join(f'<tr><th scope="row">{self.record_link(s)}</th>'
                       + "".join(f"<td>{self.record_link(spaces[s][k.type]) if spaces[s].get(k.type) else ''}</td>" for k in kinds) + "</tr>" for s in seen)
        what = ", ".join(dict.fromkeys(self.hub.record_type(s.partition("/")[0]).label for s in seen))
        table = (f'<div class="tablewrap"><table><thead><tr><th scope="col">{e(what)}</th>{"".join(f"<th scope=col>{e(k.label)}</th>" for k in kinds)}'
                 f'</tr></thead><tbody>{rows}</tbody></table></div>') if rows else ""
        more = f'<p class="muted">{"And " if seen else ""}{schema.counted(hidden, "space")} you may not open.</p>' if hidden else ""
        return (f'<section class="children contents setup-spaces" aria-labelledby="set-up-h"><h2 id="set-up-h">Spaces and what they are set up by '
                f'<span class="count">{len(seen) + hidden}</span></h2>{table}{more}</section>')
