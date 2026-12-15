"""The directions' [org] table: the organization a build sets up. Pure, so it is read without a browser."""
import re


def org(directions: dict) -> dict:
    """The [org] table: {overlay, owner: {id, name}}. Directions without one (written when a build installed a pack's
    demo) are refused with what to add."""
    o = directions.get("org")
    if o is None:
        raise SystemExit("the directions have no [org] table: a build sets the organization up with `nova init "
                         "--overlay <overlay> --owner <name>` and no longer installs a demo. Add\n"
                         "  [org]\n  overlay = \"openteams\"\n  owner = { id = \"ana\", name = \"Ana Ng\" }")
    if not isinstance(o, dict) or set(o) - {"overlay", "owner"}:
        raise SystemExit("[org] is a table with overlay and owner only")
    ov, ow = o.get("overlay"), o.get("owner")
    if not isinstance(ov, str) or not ov.strip():
        raise SystemExit("[org] overlay = \"...\": the overlay's directory or its example name")
    if (not isinstance(ow, dict) or set(ow) != {"id", "name"} or not all(isinstance(ow[k], str) and ow[k].strip()
                                                                       for k in ow)
            or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", ow["id"])):
        raise SystemExit("[org] owner = { id = \"ana\", name = \"Ana Ng\" }: both words, the id lower-case")
    return {"overlay": ov.strip(), "owner": {"id": ow["id"], "name": " ".join(ow["name"].split())}}


def theme(v, where: str = "theme"):
    """A theme name, checked by the one place that knows them: pipeline/themes.py (#172). Until that lands, the
    hub's own Appearance choices (there is no second list here)."""
    if v is None:
        return v
    try:
        from . import themes
    except ImportError:
        from nova.hub import Hub
        if v not in Hub.PREFERENCES["theme"] or v == "system":
            raise SystemExit(f"{where} = {v!r}: \"light\" or \"dark\" (a person's Appearance)") from None
        return v
    try:
        return themes.check(v)
    except ValueError as e:
        raise SystemExit(f"{where}: {e}") from None


def people(directions: dict) -> list[dict]:
    """The [[people]] the owner adds after init, in order: [{id, name, groups, theme}], theme the person's own or the
    top-level `theme` (None: left as it is). Ids are unique and are not the owner's."""
    top = theme(directions.get("theme"))
    out, seen = [], {org(directions)["owner"]["id"]} if "org" in directions else set()
    raw = directions.get("people") or []
    if not isinstance(raw, list):
        raise SystemExit("[[people]] is an array of tables: id, name, groups, theme")
    for i, p in enumerate(raw, 1):
        if not isinstance(p, dict) or set(p) - {"id", "name", "groups", "theme"}:
            raise SystemExit(f"[[people]] #{i}: keys are id, name, groups, theme")
        pid, name, groups = p.get("id"), p.get("name"), p.get("groups", [])
        if not isinstance(pid, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", pid):
            raise SystemExit(f"[[people]] #{i}: id = \"...\", lower-case")
        if pid in seen:
            raise SystemExit(f"[[people]] #{i}: {pid!r} is the owner's or listed twice")
        seen.add(pid)
        if not isinstance(name, str) or not name.strip():
            raise SystemExit(f"[[people]] {pid}: a name")
        if not isinstance(groups, list) or not all(isinstance(g, str) and g for g in groups):
            raise SystemExit(f"[[people]] {pid}: groups = [\"group-id\", ...]")
        out.append({"id": pid, "name": " ".join(name.split()), "groups": groups,
                    "theme": theme(p.get("theme"), f"[[people]] {pid}: theme") or top})
    return out
