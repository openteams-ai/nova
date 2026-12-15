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
