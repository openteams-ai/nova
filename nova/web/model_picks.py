"""The drop-downs an AI model is picked from, grouped by where the model runs.

An agent's profile (:func:`model_options`) offers the models here and, of those off the premises, only what the organization
allows (``ModelGateway.policy``): allowing another is decided under Settings, Where data goes, by two policy owners."""

from __future__ import annotations

import html

from ..models import default_model

e = html.escape

HERE = {"ollama": "On this server", "litellm": "On this server (through LiteLLM)", "standin": "No model"}
NOT_LISTED = "Not yet allowed for this agent: the organization must list it among its hosted models"
NONE_ALLOWED = "The organization allows none of these yet: a policy owner proposes one under Settings, Where data goes"


def _backend(spec: str) -> str:
    return spec.partition("/")[0]


def _group(label: str, options: list[str]) -> str:
    return f'<optgroup label="{e(label)}">{"".join(options)}</optgroup>'


def _hosted_group(provider: str, options: list[str]) -> str:
    return _group(f"{provider} (hosted, outside the organization)", options)


def _label(row: dict, marks: bool = False) -> str:
    """A model in words: its id, after the name its provider gives it."""
    name = row["spec"].partition("/")[2] or "Stand-ins: the pack's fixed answers"
    if row.get("hosted") and row.get("label") not in (None, name):
        name = f"{row['label']} · {name}"
    return (name + (" · sees pictures" if marks and row["sees"] else "")
            + (" · Nova's default" if row["spec"] == default_model() else ""))


def _hosted_option(hub, row: dict, current: str, agent: str) -> str:
    """One model off the premises, for this agent: picked freely when it is allowed for it; when it is allowed for another,
    with what picking it asks (a second policy owner's approval lists it), or not at all where only the overlay can."""
    spec, where = row["spec"], row["hosted"]
    sel = " selected" if spec == current else ""
    if agent in where["agents"]:
        return f'<option value="{e(spec)}"{sel}>{e(_label(row))}</option>'
    if getattr(hub.models, "hostable", lambda s: None)(spec):
        asks = (f"This sends the agent's work to {where['provider']}, outside the organization. "
                f"A second policy owner must approve it.")
        return (f'<option value="{e(spec)}"{sel} data-asks="{e(asks)}">{e(_label(row))} · a second policy owner must '
                f'approve it</option>')
    if sel:
        return f'<option value="{e(spec)}" selected>{e(_label(row))} · not allowed for this agent now</option>'
    return f'<option disabled>{e(_label(row))}: {e(NOT_LISTED)}</option>'


def model_options(hub, got: dict, current: str, *, agent: str = "", sees: bool = False, none: str = "") -> str:
    """The options of one of a profile's model drop-downs, from what the gateway offers now (``got``:
    ``ModelGateway.offered``). ``current`` stays there and selected when nothing offers it (its server down, the model
    removed, no longer allowed), so changing something else does not change the model. ``sees``: only the models here that take
    pictures (none is shown to a model off the premises). ``none``: the words of the choice that names no model."""
    rows = [r for r in got["models"] if not (sees and (r["sees"] is False or r.get("hosted")))]
    out = f'<option value=""{" selected" if not current else ""}>{e(none)}</option>' if none else ""
    if current and current not in {r["spec"] for r in rows}:
        out += f'<option value="{e(current)}" selected>{e(current)} (not reachable now)</option>'
    here: dict[str, list[str]] = {}
    hosted: dict[str, list[str]] = {}
    if not sees:   # a provider's group is there even when none of its models can be picked, saying why
        hosted = {h["provider"]: [f'<option disabled>{e(h["why"])}</option>'] if h["why"] else [] for h in got["hosted"]}
    for r in rows:
        if not r.get("hosted"):
            sel = " selected" if r["spec"] == current else ""
            here.setdefault(HERE.get(_backend(r["spec"]), _backend(r["spec"])), []).append(
                f'<option value="{e(r["spec"])}"{sel}>{e(_label(r, marks=not sees))}</option>')
        elif r["hosted"]["agents"] or r["spec"] == current:   # of a provider's models, only what the organization allows
            hosted.setdefault(r["hosted"]["provider"], []).append(_hosted_option(hub, r, current, agent))
    for h in got["hosted"]:
        if not sees and not hosted[h["provider"]]:
            lists = any(_backend(r["spec"]) == h["backend"] for r in rows)
            why = NONE_ALLOWED if lists else f"{h['provider']} lists no models for this key"
            hosted[h["provider"]] = [f"<option disabled>{e(why)}</option>"]
    standin = here.pop(HERE["standin"], [])
    out += "".join(_group(label, options) for label, options in here.items())
    out += "".join(_hosted_group(provider, options) for provider, options in hosted.items())
    return out + (_group(HERE["standin"], standin) if standin else "")
