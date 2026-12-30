"""Connectors: what comes from outside Nova (a code host, a mail server, a chat, an outside MCP server) and attaches to
an organization's overlay. A connector is not a module: it is not in the stack the organization is built on, nothing requires it,
and it is found apart from the modules.

A connector is a directory, ``connectors/<id>/``, laid out as a module is (``nova/pack.py``) with ``connector.json``
and a ``[connector]`` table in place of ``module.json`` and ``[module]``:

    connector.json     ``[connector]``: id (its directory's name), name, version, requires_core, summary, and ``needs``
                       (the modules of the overlay it works on: ``["dms>=18"]``); roles, data classes,
                       grants and events as a module has them
    pack.py, lib/*.py  its hook tables (ACTIONS, PROVIDERS, GUARDS, STANDINS, OUTSIDE, UNREAD, PANELS, PAGES, TICKS, ...)
                       and code, reviewed by digest as a module's is
    types/ screens/ workflows/ skills/ blocks/ views/
                       its own definitions, ids that start with the connector's (``<id>-`` for a workflow, skill,
                       block or view; a type's id starts with the connector's name, ``MailboxMessage`` for ``mailbox``)
    extends/           additions to definitions of the modules it ``needs`` (and of what they require), nothing else

An overlay attaches connectors in its pack.json, by name:

    connectors = ["mailbox"]           # attached with no settings, or
    [connectors.mailbox]               # attached, and its settings (the connector's code reads them: ``settings``)
    folders = ["INBOX"]

A connector is refused when the overlay does not have a module it needs, when it adds to a definition that is not a
module it needs, and when its id is one of a module's. The core knows no connector by name.

Connectors are found in the directories of ``NOVA_CONNECTORS`` (a path list, ``os.pathsep``: where a client keeps its
own) and then among those that come with Nova, in ``connectors/`` beside the source or where ``NOVA_SHIPPED_CONNECTORS``
says (Nova's image does); a name found in more than one place is refused, never one picked.
"""

from __future__ import annotations

import ipaddress
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from . import definitions, remarks
from . import pack as packmod
from .fields import check_param_spec

# those that come with Nova, offered in the browser: ``connectors/`` beside the source, or where an image that installs Nova apart from it keeps them
SHIPPED_DIR = Path(os.environ.get("NOVA_SHIPPED_CONNECTORS") or Path(__file__).resolve().parent.parent / "connectors")
CONNECTORS_DIRS: list[Path] = [Path(d) for d in os.environ.get("NOVA_CONNECTORS", "").split(os.pathsep) if d] + [SHIPPED_DIR]
CONNECTOR_ID = re.compile(r"[a-z][a-z0-9-]*")
MARKER = "connector"   # the stem of its file: connector.json (connector.toml is read one more release)


def shipped() -> list[str]:
    """The ids of the connectors that come with this Nova."""
    return sorted(d.name for d in SHIPPED_DIR.iterdir() if definitions.has_unit_file(d, MARKER)) if SHIPPED_DIR.is_dir() else []


def find(name_or_path: str) -> Path:
    """A connector's directory, by path or by name (looked up in every connectors directory)."""
    p = Path(name_or_path)
    if definitions.has_unit_file(p, MARKER):
        return p.resolve()
    if CONNECTOR_ID.fullmatch(name_or_path or ""):
        seen = {(top / name_or_path).resolve() for top in CONNECTORS_DIRS
                if definitions.has_unit_file(top / name_or_path, MARKER)}
        if len(seen) > 1:
            raise ValueError(f"the connector {name_or_path} is found in more than one place "
                             f"({', '.join(sorted(map(str, seen)))}): a name is kept by one only; pass the path of the "
                             f"one meant")
        if seen:
            return next(iter(seen))
    raise FileNotFoundError(f"no connector at {name_or_path}")


def load_connector(name_or_path: str, expect_sha256: str | None = None, *, run_code: bool = True,
                   expect_digest: str | None = None, aliases: dict | None = None) -> packmod.Pack:
    """A connector as a Pack (``kind = "connector"``), read like a module. ``expect_sha256``: the pack.py (and lib/)
    that was installed; ``expect_digest``: every file as it was reviewed and installed. Other files are refused before
    any of its code runs. ``run_code=False`` reads its definitions only."""
    d = find(name_or_path)
    if expect_digest:
        now = packmod.digest(d)
        if not packmod.digest_is(expect_digest, now, packmod.byte_digest(d), aliases):
            load_connector(name_or_path, run_code=False)  # a file that does not read is named as such first
            raise packmod.ModuleChanged(
                f"the files of the {d.name} connector are not the ones that were reviewed and installed (it was "
                f"{expect_digest[:12]}, it is {now[:12]} now): it is not run until a policy owner reviews and "
                f"upgrades it")
    try:
        c = packmod._load(d, "connector", expect_sha256, run_code)
    except (KeyError, TypeError, AttributeError, remarks.TextError, UnicodeDecodeError) as exc:
        raise ValueError(f"the connector {d.name} has a file that does not read: {type(exc).__name__} {exc}") from None
    if expect_digest and not packmod.digest_is(expect_digest, c.digest, c.byte_digest, aliases):  # changed between the check and the read
        raise packmod.ModuleChanged(f"the files of the {c.id} connector changed while it was being loaded: it is not "
                                    f"run until a policy owner reviews and upgrades it")
    return c


def check_ids(c: packmod.Pack, pack_dir: Path, workflows: dict, blocks: dict) -> None:
    """A connector's own definitions carry its name, so they cannot meet a module's or the overlay's."""
    cid = c.id
    if not CONNECTOR_ID.fullmatch(cid or "") or cid != pack_dir.name:
        raise ValueError(f"the connector in {pack_dir.name}/ calls itself {cid}: a connector's id is its directory's "
                         f"name (lower-case letters, digits and dashes), so the overlay finds it again")
    prefix = cid + "-"
    for what, ids in (("workflow", workflows), ("block", blocks), ("view", c.view_sources), ("skill", c.skills),
                      ("prompt", c.prompts), ("gate", c.gate_sources), ("screen", c.screen_sources),
                      ("record", [r.split("/", 1)[1] for r in c.record_sources])):
        bad = [i for i in ids if not i.startswith(prefix)]
        if bad:
            raise ValueError(f"connector {cid}: {what} ids start with {prefix!r}: {', '.join(bad)}")
    if bad := [i for i in c.action_sources if not i.startswith(cid + ".")]:
        raise ValueError(f"connector {cid}: action ids start with {cid + '.'!r}: {', '.join(bad)}")
    squashed = cid.replace("-", "")
    bad = [t for t in c.type_sources if not re.sub(r"[^a-z0-9]", "", t.lower()).startswith(squashed)]
    if bad:
        raise ValueError(f"connector {cid}: type ids start with the connector's name ({cid}): {', '.join(bad)}")
    if c.subjects:
        raise ValueError(f"connector {cid}: a connector adds no [[subjects]]; the overlay says who its work is about")
    kinds = {"type": "type_sources", "view": "view_sources", "workflow": "workflow_sources"}
    for kind, did in c.extensions:
        if kind not in kinds:
            raise ValueError(f"connector {cid}: extends/ adds to a type, a view or a workflow, not a {kind}")


def _settings(doc, where: str) -> tuple[list[str], dict]:
    """The overlay's ``connectors``: a list of ids, or a table of id -> settings table. Returns (ids, settings)."""
    if doc is None:
        return [], {}
    if isinstance(doc, list):
        ids, settings = doc, {}
    elif isinstance(doc, dict):
        ids, settings = list(doc), dict(doc)
        for cid, table in doc.items():
            if not isinstance(table, dict):
                raise ValueError(f"{where}: connectors.{cid} is a table of that connector's settings ([connectors.{cid}])")
    else:
        raise ValueError(f"{where}: connectors is a list of connector ids (\"connectors\": [\"name\"]) or objects of "
                         f"settings ({{\"name\": {{...}}}})")
    if not all(isinstance(i, str) and CONNECTOR_ID.fullmatch(i) for i in ids):
        raise ValueError(f"{where}: connectors names connectors by id (lower-case letters, digits and dashes)")
    if len(set(ids)) != len(ids):
        raise ValueError(f"{where}: connectors names a connector twice")
    return ids, settings


def _reach(pack: packmod.Pack, start: list[str]) -> set[str]:
    """The modules of the organization these build on, and they: what a connector may add to."""
    by_id = {m.id: m for m in pack.modules}
    out, todo = set(), list(start)
    while todo:
        mid = todo.pop()
        if mid in by_id and mid not in out:
            out.add(mid)
            todo.extend(by_id[mid].requires)
    return out


def check_adds_to(pack: packmod.Pack, c: packmod.Pack, who: str, also: list = ()) -> None:
    """A connector adds only to the definitions of the modules it needs, and of what they require."""
    reach = _reach(pack, c.requires)
    for (kind, did) in c.extensions:
        source = {"type": "type_sources", "view": "view_sources", "workflow": "workflow_sources"}[kind]
        if not any(m.id in reach and did in getattr(m, source) for m in pack.modules):
            owners = [p.id if p is not pack else "the organization" for p in [pack, *pack.modules, *also]
                      if p is not c and did in getattr(p, source)]
            whose = ("the organization's" if owners[0] == "the organization" else f"the {owners[0]}'s") if owners \
                else "no part of the organization's"
            raise ValueError(f"{who} adds to the {kind} {did}, which is {whose}: a connector adds only to those of the "
                             f"modules it needs (and what they require)")


# ------------------------------------------------------------------------------- what an installed connector declares
# ``reaches`` in its [connector] table: each a host ("api.example.com", "host:8443"), or {"setting": name}, the address in that
# setting. ``settings``: each a parameter as an action declares one (name, type, label, help, required, choices), its type
# string, number, boolean, choice or url; a secret also says ``"secret": true`` and ``env``, the variable of Nova's
# environment that holds it: nothing of its value is ever kept or shown. An address (type url) may name ``env`` too: that
# variable, when the server sets it, is the address, whatever was given in the browser.
# ``editor``: what a connector that edits files says before its code runs: {"extensions": [...], "in_use_env": name}, the
# endings it edits and the variable whose being set says this server has its service in use.
_HOST = r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)*(?::[0-9]{1,5})?"
_SETTING_KEYS = {"name", "type", "label", "help", "required", "choices", "secret", "env"}
_TYPES = ("string", "number", "boolean", "choice", "url")


def declared(table: dict, cid: str) -> tuple[list, list]:
    """``(reaches, settings)`` of a connector's table, each checked in words."""
    at = f"the connector {cid}"
    asked, names = [], set()
    listed = table.get("settings") or []
    if not isinstance(listed, list):
        raise ValueError(f"{at}: settings is a list of parameters, each with a name, a type and a label")
    prefix = f"NOVA_{cid.upper().replace('-', '_')}_"
    for s in listed:
        if not isinstance(s, dict) or set(s) - _SETTING_KEYS:
            raise ValueError(f"{at}: a setting names {', '.join(sorted(_SETTING_KEYS))}, nothing else")
        name, type_, secret = s.get("name"), s.get("type", "string"), s.get("secret", False)
        if type_ not in _TYPES:
            raise ValueError(f"{at}: setting {name}: type is {', '.join(_TYPES)}, not {type_!r}")
        spec = {k: v for k, v in s.items() if k not in ("secret", "env")}
        if problems := check_param_spec({**spec, "type": "string" if type_ == "url" else type_}):
            raise ValueError(f"{at}: settings: {'; '.join(problems)}")
        if name in names:
            raise ValueError(f"{at}: setting {name} twice")
        names.add(name)
        env = s.get("env")
        if not isinstance(secret, bool) or secret and env is None or env is not None and not (
                (secret or type_ == "url") and isinstance(env, str) and re.fullmatch(prefix + r"[A-Z0-9_]+", env)):
            raise ValueError(f"{at}: setting {name}: a secret says \"secret\": true and env, the variable of Nova's "
                             f"environment that holds it, whose name begins {prefix}; only an address names one besides")
        asked.append({**s, "type": type_, "label": str(s.get("label") or name), "secret": secret})
    reaches = table.get("reaches") or []
    if not isinstance(reaches, list):
        raise ValueError(f"{at}: reaches is a list of hosts, or {{\"setting\": name}}")
    for r in reaches:
        if isinstance(r, str) and re.fullmatch(_HOST, r):
            continue
        if isinstance(r, dict) and set(r) == {"setting"} and any(
                s["name"] == r["setting"] and s["type"] == "url" and not s["secret"] and (s.get("required") or s.get("env"))
                for s in asked):
            continue
        raise ValueError(f"{at}: reaches: {r!r} is not a host (lower-case, no scheme and no wildcard), nor "
                         f"{{\"setting\": name}} of a setting of type url that is required or names env")
    if (editor := table.get("editor")) is not None:
        exts, used = (editor.get("extensions"), editor.get("in_use_env")) if isinstance(editor, dict) else (None, None)
        if not (isinstance(exts, list) and exts and all(isinstance(x, str) and re.fullmatch(r"[a-z0-9]{1,10}", x) for x in exts)
                and (used is None or isinstance(used, str) and re.fullmatch(prefix + r"[A-Z0-9_]+", used))):
            raise ValueError(f"{at}: editor is {{\"extensions\": [the endings it edits], \"in_use_env\": a variable whose "
                             f"name begins {prefix}}}")
    return reaches, asked


def set_on_server(c: packmod.Pack) -> dict:
    """The addresses of ``c`` that the server's environment gives: {setting name: value}. They win over the browser's."""
    return {s["name"]: v for s in c.asked_settings
            if s.get("env") and not s["secret"] and (v := os.environ.get(s["env"], "").strip())}


def _private(host: str) -> bool:
    """Whether an address is on this machine or a private network: the only one reached by http."""
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback


def origin_of(url: str) -> str | None:
    """``scheme://host[:port]`` of an address a connector may reach, or None."""
    try:
        parts = urlsplit(url)
        netloc, host = parts.netloc.lower(), parts.hostname or ""
    except ValueError:
        return None
    if not re.fullmatch(_HOST, netloc) or not (parts.scheme == "https" or parts.scheme == "http" and _private(host)):
        return None
    return f"{parts.scheme}://{netloc}"


def values_given(c: packmod.Pack, raw: dict) -> dict:
    """``raw`` read by the settings ``c`` declares, secrets and unknown names left out; ``ValueError`` in words."""
    out, problems = {}, []
    for s in c.asked_settings:
        if s["secret"]:
            continue
        v, type_ = raw.get(s["name"]), s["type"]
        if type_ == "boolean":
            out[s["name"]] = v not in (None, "", False, "0")
            continue
        v = str(v).strip() if v is not None else ""
        if not v:
            if s.get("required") and s["name"] not in set_on_server(c):
                problems.append(f"{s['label']} is required")
            continue
        if len(v) > 500:
            problems.append(f"{s['label']} is longer than 500 characters")
        elif type_ == "url" and origin_of(v) is None:
            problems.append(f"{s['label']} is an https address (http only on a private network)")
        elif type_ == "choice" and v not in (s.get("choices") or []):
            problems.append(f"{s['label']} is one of {', '.join(map(str, s.get('choices') or []))}")
        elif type_ == "number":
            try:
                out[s["name"]] = float(v) if "." in v else int(v)
            except ValueError:
                problems.append(f"{s['label']} is a number")
        else:
            out[s["name"]] = v
    if problems:
        raise ValueError("; ".join(problems))
    return out


def missing_settings(c: packmod.Pack, values: dict) -> list[str]:
    """The labels of the required settings of ``c`` that have no value."""
    values = {**values, **set_on_server(c)}
    return [s["label"] for s in c.asked_settings if s.get("required") and not s["secret"] and values.get(s["name"]) in (None, "")]


def address_settings(c: packmod.Pack) -> list[str]:
    """The names of the settings that hold an address ``c`` reaches."""
    return [r["setting"] for r in c.reaches if isinstance(r, dict)]


def sources(c: packmod.Pack, values: dict) -> list[str]:
    """What the pages that show ``c`` may load from, connect to and frame: exactly the addresses it declares."""
    out, values = [], {**values, **set_on_server(c)}
    for r in c.reaches:
        if isinstance(r, str):
            out.append(f"https://{r}")
        elif (at := origin_of(str(values.get(r["setting"]) or ""))) is not None:
            out.append(at)
    return list(dict.fromkeys(out))


def attach(pack: packmod.Pack, listed, *, run_code: bool = True) -> None:
    """Attach the connectors an overlay names to its Pack (read with its modules): each loaded, checked against the
    modules the overlay has, its code merged. Refused in words, before anything is attached, when a connector needs a
    module the overlay lacks (or needs a newer one), shares a module's id, adds to a definition that is not one of the
    modules it needs, or brings a role, data class or code table the organization has already."""
    where = f"the organization {pack.dir.name}"
    ids, settings = _settings(listed, where)
    pack.connectors, pack.connector_settings = [], settings
    loaded = [load_connector(i, run_code=run_code) for i in ids]
    have = {m.id: m for m in pack.modules}
    for c in loaded:
        if c.id in have:
            raise ValueError(f"{where}: the connector {c.id} has the id of a module the organization has: a connector "
                             f"is not a module")
        absent = [r for r in c.requires if r not in have]
        if absent:
            raise ValueError(f"{where}: the connector {c.id} needs {', '.join(absent)}, which the overlay does not "
                             f"require: add {'it' if len(absent) == 1 else 'them'} to the overlay's requires, or do "
                             f"not attach the connector")
        old = packmod.too_old(c, {m.id: m.version for m in pack.modules})
        if old:
            raise ValueError(f"{where}: the connector {c.id} needs {', '.join(old)}")
        check_adds_to(pack, c, f"{where}: the connector {c.id}", loaded)
    for c in loaded:  # everything is read and checked: now merge, each refused before it changes anything
        add_connector(pack, c)


def add_connector(pack: packmod.Pack, c: packmod.Pack) -> None:
    """Merge a connector's code (actions, providers, guards, ticks, panels, pages...) and list it. Like a module it may
    not replace what the organization or another part defines (code tables, groups)."""
    for what in packmod.CODE_TABLES:
        mine, theirs = getattr(pack, what), getattr(c, what)
        clash = sorted(k for k in set(mine) & set(theirs) if mine[k] is not theirs[k])
        if clash:
            raise ValueError(f"connector {c.id}: {what} {', '.join(clash)} already exist in this organization")
    from . import hooks
    hooks.check_clash(pack, c, f"connector {c.id}")
    ids = {r["id"] for p in pack.all_parts() if p is not c for r in p.roles}
    clash = sorted(ids & {r["id"] for r in c.roles})
    if clash:
        raise ValueError(f"connector {c.id}: groups {', '.join(clash)} already exist in this organization")
    if c not in pack.connectors:
        pack.connectors.append(c)
    for what in packmod.CODE_TABLES:
        getattr(pack, what).update(getattr(c, what))
    for what in packmod.READ_TABLES:
        getattr(pack, what).update(getattr(c, what))
    pack.built = [*[b for b in pack.built if b not in c.built], *c.built]


def remove_connector(pack: packmod.Pack, c: packmod.Pack) -> None:
    """Undo ``add_connector``."""
    if c in pack.connectors:
        pack.connectors.remove(c)
    for what in packmod.CODE_TABLES:
        mine = getattr(pack, what)
        for k, v in getattr(c, what).items():
            if mine.get(k) is v:
                del mine[k]
    for what in packmod.READ_TABLES:
        mine = getattr(pack, what)
        for k, v in getattr(c, what).items():
            if mine.get(k) == v:
                del mine[k]
    pack.built = [b for b in pack.built if b not in c.built]


def settings(pack: packmod.Pack, connector_id: str) -> dict:
    """The overlay's settings for a connector (``[connectors.<id>]``), as put into force: what the connector's code
    reads, with the hub it runs in (``connectors.settings(hub.pack, "<id>")``). An empty table when it names none."""
    return dict(pack.connector_settings.get(connector_id) or {})
