"""A space specification and its four written in one go (#791): **New** beside each of the four in its form, and **Start from a copy of**.

**New** sends the form as it is typed. What was typed is kept as the writer's own draft, and the part's own form opens (the one every
specification of that kind has), written for the record specification chosen. Once it is made, the writer is back on the space specification
with it filled in; a permission specification is filled in on its page first, which has the way back.

**A copy** takes a space specification in force that the writer may open, and copies those of its four they tick; the others stay shared.
Everything it makes is a draft, which gives nobody anything until it is approved (``nova/specification_set.py``).

Nothing is checked here that writing a specification does not check: each is made by ``Hub.create_record`` as the writer. Mixed into the
site."""
from __future__ import annotations

import html
import urllib.parse

from .. import permission_lines, schema, specifications, written_for
from ..hub import Denied, Invalid, NotFound

e = html.escape
DRAFT = specifications.FORM_DRAFT   # the setting of a member's own draft
PAGE = "/specification-sets"
FIELDS = ("name", "about", *specifications.NAMES.values())
WORDS = {specifications.RECORDS: "records", specifications.PERMISSIONS: "permissions", specifications.WORKFLOWS: "workflows",
         specifications.SCREENS: "screens"}   # what a part made from a space specification is called after its name
FIRST = "Choose or make the record specification first: the other three are written for it."


class SpecificationNewPages:
    def specification_new_routes(self, R) -> None:
        R("GET", PAGE + r"-copy", self.page_specification_copy)
        R("POST", PAGE + r"-copy", self.post_specification_copy)

    def _writes(self, me: dict, kind: str) -> None:
        """Refused unless ``me`` writes specifications, of this kind too."""
        if not (permission_lines.holds(self.hub, me, "editor") and self.hub.may_create(me, kind)):
            raise Denied("only a policy owner says who may do what, in person")

    # ------------------------------------------------------------------------------------------ the writer's draft
    def _draft(self, me: dict) -> dict | None:
        return self.hub.db.get_setting(f"{DRAFT}{me['id']}")

    def _keep_draft(self, me: dict, draft: dict) -> None:
        self.hub.db.set_setting(f"{DRAFT}{me['id']}", draft)

    def draft_saved(self, me: dict, rid: str) -> None:
        """The space specification ``rid`` was saved by ``me``, or a new one made (``""``): their draft of it is forgotten, and with it
        the ways back to its form."""
        if (draft := self._draft(me)) and (draft.get("at") or "") == rid:
            self.hub.db.del_setting(f"{DRAFT}{me['id']}")

    def _back_href(self, draft: dict) -> str:
        at = draft.get("at")
        return (f"/records/{specifications.SPACE}/{urllib.parse.quote(at)}?edit=1&draft=1" if at else
                f"/records/{specifications.SPACE}/new?draft=1")

    def new_part(self, me: dict, rid: str, f: dict) -> str:
        """The form of a space specification sent by **New** beside one of its four: keeps what was typed and says where to go."""
        kind = str(f.get("_new") or "")
        if kind not in specifications.NAMES:
            raise Invalid("there is no such specification to write")
        self._writes(me, kind)
        typed = {k: str(f.get(k) or "") for k in FIELDS}
        records = typed[specifications.NAMES[specifications.RECORDS]]
        query = {"for_space": "1"}
        if kind != specifications.RECORDS:
            if not records or records not in self._record_choices(me):
                raise Invalid(FIRST)
            query[written_for.LINK] = records
        self._keep_draft(me, {"at": rid, "kind": kind, "typed": typed})
        return f"/records/{kind}/new?{urllib.parse.urlencode(query)}"

    def _draft_for(self, me: dict, rtype: str) -> dict | None:
        draft = self._draft(me)
        return draft if draft and draft.get("kind") == rtype else None

    def draft_mark(self, me: dict, rtype: str, q: dict, kept: dict | None) -> str:
        """In the form of a part that is made for a space specification: what says so."""
        asked = q.get("for_space") or (kept or {}).get("_for_space")
        if not asked or not (draft := self._draft_for(me, rtype)):
            return ""
        name = draft["typed"].get("name", "").strip() or "the space specification"
        return (f'<input type="hidden" name="_for_space" value="1"><p><a href="{e(self._back_href(draft))}">Back to {e(name)}</a></p>')

    def draft_name(self, me: dict, rtype: str) -> str:
        """What a part made for the space specification is called, to be changed: after that one's name."""
        draft = self._draft_for(me, rtype)
        name = (draft or {}).get("typed", {}).get("name", "").strip()
        return f"{name} {WORDS[rtype]}"[:100] if name else ""

    def draft_seed(self, me: dict, rt, seed: dict | None, kept: dict | None, q: dict) -> dict | None:
        if kept is None and q.get("for_space") and (name := self.draft_name(me, rt.id)):
            return {"resourceType": rt.id, **(seed or {}), "name": name}
        return seed

    def draft_made(self, me: dict, ref: str) -> str | None:
        """``ref`` was made for the writer's space specification: it is written into their draft. Where to go back to, or None where the
        part is filled in on its own page first."""
        kind = ref.partition("/")[0]
        if not (draft := self._draft_for(me, kind)):
            return None
        draft["typed"][specifications.NAMES[kind]] = ref
        draft["part"] = ref
        self._keep_draft(me, draft)
        return None if kind == specifications.PERMISSIONS else self._back_href(draft)

    def draft_banner(self, me: dict, ref: str) -> str:
        """On the page of a part that was made for a space specification: the way back to it."""
        draft = self._draft(me)
        if not draft or draft.get("part") != ref:
            return ""
        name = draft["typed"].get("name", "").strip() or "the space specification"
        return f'<p class="flash info"><a class="btn secondary" href="{e(self._back_href(draft))}">Back to {e(name)}</a></p>'

    def draft_over(self, me: dict, rt, rec: dict | None, q: dict) -> dict | None:
        """The form of a space specification the writer comes back to: what they had typed, with what they made filled in."""
        if rt.id != specifications.SPACE or not q.get("draft") or not (draft := self._draft(me)):
            return rec
        if (draft.get("at") or "") != str((rec or {}).get("id") or ""):
            return rec
        out = {**(rec or {}), "resourceType": rt.id}
        for k, v in draft["typed"].items():
            if k in specifications.NAMES.values():
                v = {"reference": v} if v else None
            out[k] = v or None
        return {k: v for k, v in out.items() if v is not None}

    # ------------------------------------------------------------------------------------------ a copy
    def _copy_sources(self, me: dict) -> list[str]:
        return [r for r in specifications.in_force_of(self.hub, specifications.SPACE) if not self._record_closed(me, r)]

    def copy_link(self, me: dict) -> str:
        """On the form for a new space specification."""
        if not (permission_lines.holds(self.hub, me, "editor") and self._copy_sources(me)):
            return ""
        return f'<p data-wide><a href="{PAGE}-copy" data-modal>Start from a copy of…</a></p>'

    def page_specification_copy(self, req, error: Exception | None = None, kept: dict | None = None):
        me, hub = req["me"], self.hub
        self._writes(me, specifications.SPACE)
        sources = self._copy_sources(me)
        like = str((kept or {}).get("from") or req["query"].get("from") or "")
        err = f'<div class="flash error" role="alert">{self.refusal_html(error)}</div>' if error else ""
        crumbs = [("/records", "Records"), (f"/records/{specifications.SPACE}", hub.record_type(specifications.SPACE).plural), (None, "Copy")]
        crumbs = self.setup_crumbs(crumbs)
        said = lambda r: specifications.says(hub, r)   # noqa: E731
        if like not in sources:
            rows = "".join(f'<li><a href="{PAGE}-copy?{e(urllib.parse.urlencode({"from": r}))}" data-modal>{e(str(said(r).get("name")))}</a></li>'
                           for r in sources)
            body = f'<div data-modal-body>{err}<ul class="plain">{rows}</ul></div>'
            return self.layout(req, "Start from a copy of…", body, crumbs=crumbs)
        parts = ""
        for kind, field in specifications.NAMES.items():
            ref = schema.ref_of(said(like).get(field))
            label = specifications.KINDS[kind].label
            if not ref:
                continue
            if self._record_closed(me, ref):
                parts += f'<p>{e(specifications.choice(hub, me, ref) if specifications.offered(hub, ref) else schema.sentence(specifications.called(hub, ref, me)))}: stays shared.</p>'
                continue
            ticked = " checked" if (kept or {}).get(f"copy:{kind}") else ""
            parts += (f'<label class="check"><input type="checkbox" name="copy:{e(kind)}" value="1"{ticked}> '
                      f'Copy the {e(schema.mid_sentence(label))}: {e(str((said(ref) or {}).get("name")))}</label>')
        body = (f'<div data-modal-body>{err}<form method="post" action="{PAGE}-copy" class="card stack">'
                f'<input type="hidden" name="from" value="{e(like)}"><p>A copy of <b>{e(str(said(like).get("name")))}</b>.</p>'
                f'<label>Name<input name="name" required maxlength="100" value="{e(str((kept or {}).get("name", "")))}"></label>'
                f'<fieldset class="choices"><legend>What to copy</legend>{parts}'
                '<p class="muted">The others stay shared. A copy of the record specification needs a copy of each of the others, '
                'which are written for it.</p></fieldset>'
                '<div class="filters"><button class="primary">Make the copy</button>'
                f'<a class="btn secondary" href="/records/{specifications.SPACE}" data-modal-close>Cancel</a></div></form></div>')
        return self.layout(req, "Start from a copy of…", body, crumbs=crumbs)

    def post_specification_copy(self, req):
        from .server import Rendered
        me = req["me"]
        self._writes(me, specifications.SPACE)
        f = self.form(req)
        try:
            ref = self.copy_specifications(me, str(f.get("from") or ""), str(f.get("name") or "").strip(),
                                           {k for k in specifications.NAMES if f.get(f"copy:{k}")})
        except (Denied, Invalid, NotFound) as exc:
            raise Rendered(403 if isinstance(exc, Denied) else 422,
                           self.page_specification_copy(req, error=exc, kept=dict(f))) from None
        raise self._redirect(self.record_href(ref))

    def copy_specifications(self, me: dict, like: str, name: str, ticked: set[str]) -> str:
        """A draft of a space specification called ``name``, like ``like`` in force: a draft copy of each of the kinds ``ticked``, the
        others shared. All of it, or none."""
        hub = self.hub
        self._writes(me, specifications.SPACE)
        if like not in self._copy_sources(me):
            raise Invalid("choose a space specification in force to copy")
        said = specifications.says(hub, like)
        refs = {k: r for k, field in specifications.NAMES.items() if (r := schema.ref_of(said.get(field)))}
        ticked = ticked & set(refs)
        for k in ticked:
            if self._record_closed(me, refs[k]) or specifications.says(hub, refs[k]) is None:
                raise Invalid(f"the {schema.mid_sentence(specifications.KINDS[k].label)} is not one you may copy")
        if specifications.RECORDS in ticked and (shared := set(refs) - ticked):
            words = " and ".join(schema.mid_sentence(specifications.KINDS[k].label) for k in specifications.NAMES if k in shared)
            raise Invalid(f"a copy of the record specification needs a copy of the {words} too: each is written for one record specification")
        made = dict(refs)

        def make(kind: str, data: dict) -> None:
            self._writes(me, kind)
            title = f"{name} {WORDS[kind]}"[:100]
            made[kind] = f"{kind}/{hub.create_record(me, kind, {'name': title, **{k: v for k, v in data.items() if v}})['id']}"

        with hub.db:
            for kind in (specifications.RECORDS, specifications.PERMISSIONS, *specifications.REPLACED):
                if kind not in ticked:
                    continue
                was = specifications.says(hub, refs[kind])
                data = {"about": was.get("about")}
                records = made[specifications.RECORDS]
                if kind == specifications.RECORDS:
                    data.update({x["name"]: was.get(x["name"]) for x in specifications.KINDS[kind].fields
                                 if x["name"] != "moves" and hub.record_type(kind).field(x["name"])})
                else:
                    data[written_for.LINK] = {"reference": records}
                    if kind == specifications.PERMISSIONS:
                        data["lines"] = permission_lines.copy_of(hub, refs[kind], records)
                    else:
                        data.update(written_for.copied(hub, kind, refs[kind], records))
                make(kind, data)
            says = {specifications.NAMES[k]: {"reference": r} for k, r in made.items()}
            ref = hub.create_record(me, specifications.SPACE, {"name": name, **({"about": said["about"]} if said.get("about") else {}), **says})
        return f"{specifications.SPACE}/{ref['id']}"
