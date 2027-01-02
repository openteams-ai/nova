"""The single settings on the settings' pages, each declared once: its form, the facts shown to whoever may not change it, and the
search of the settings (``settings_pages.py``) all read it here. A setting added to a page is declared here and drawn from here, so
it is found without being listed again. The groups of settings a module or an overlay declares come in by their own labels
(``Hub.setting_fields``)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .. import hooks
from ..policy import CORE_LABELS


@dataclass(frozen=True)
class Setting:
    key: str                      # what its form posts it as, where it is one input
    label: str
    help: str = ""
    part: str = ""                # the heading of its page it is under
    kind: str = ""                # the input it is, where that is all there is to it
    also: tuple[str, ...] = ()    # other words on its form: it is found by them too

    @property
    def id(self) -> str:
        """Where it is on its page: a result of the search opens there."""
        return "setting-" + re.sub(r"[^\w-]+", "-", self.key)


def by_key(settings: tuple[Setting, ...]) -> dict[str, Setting]:
    return {s.key: s for s in settings}


ORGANIZATION = (
    Setting("name", "Name", "what the organization is called, on every page and message", kind="text"),
    Setting("code", "Short code", "2 to 6 capital letters: the mark top left and the start of the key of work about no record; empty "
            "uses the name's initials", kind="text"),
    Setting("phone", "Phone", kind="tel"),
    Setting("email", "Email", "the organization's own address", kind="email"),
    Setting("address", "Address", kind="textarea"),
    Setting("website", "Website", "starting https://", kind="url"),
    Setting("timezone", "Time zone", "a name like America/Halifax: when the day starts and ends", kind="text"),
    Setting("escalation_role", "Who hears when work is stuck", "the group told when a step fails, is overdue with no one to escalate "
            "to, or a message cannot be sent", "When work is stuck"),
    Setting("ask_to_join", "Ask before joining", "Ticked, someone new waits on the Team page until a member admin adds them. Not "
            "ticked, whoever can open Nova is a member from their first visit, with the groups their sign-in gives them.", "New people"),
    Setting("office_format", "Exports are made as", "an exported record and an exported list are made as Word and Excel or as "
            "OpenDocument; a file already made stays as it is", "Office files"),
    Setting("blank_kinds", "Blank files offered", "What a person may start a new document from, instead of attaching a file: only the "
            "kinds a field accepts are offered there. A file of any kind is always taken by name, or attached already completed.",
            "Office files"),
    Setting("file_editor", "Office files are edited with", "where two of what is installed open the same kind of file; not "
            "chosen, the one installed first", "Office files"),
    Setting("search_seconds", "Longest one search may take, in seconds", "a query that needs longer stops, and says so",
            "Advanced search"),
    Setting("shortcuts", "Shortcuts", "What “Start work” offers first, and the workflows with a button on the top bar, for everyone who may use them. Modules add their own.",
            also=("Records", "Start work")),
    Setting("logo", "Logo file", "Shown in the mark top left of every page, in place of the short code. A PNG, JPEG, WebP or SVG "
            "picture of at most 512 KB.", "Logo"),
    Setting("export", "Export everything", "Downloads the whole organization as one file: every record, document, draft, piece of "
            "work and the track, as they are now."),
)

DATA_LOCATION = (
    *(Setting(k, label, part="The law") for k, label in CORE_LABELS.items()),
    Setting("models", "Models off the premises", "the agents that use one, who runs it, and whether it is given files"),
    Setting("model_agent", "Agent", "the agent that may use a model off the premises", "Models off the premises"),
    Setting("model_spec", "Model", "the model off the premises an agent may use", "Models off the premises"),
    Setting("model_files", "It may also be given files", "their words, pictures and bytes go there too", "Models off the premises"),
    Setting("internet", "Internet access", "which agents may read the internet, and what they may read"),
    Setting("internet_add", "Add addresses", "the addresses agents with internet access may read", "Internet access"),
    Setting("internet_drop", "Take away", "the addresses agents may no longer read", "Internet access"),
    Setting("internet_tools", "May read the internet with", "the tools an agent reads the internet through", "Internet access"),
    Setting("internet_comments", "May answer a mention of it with a comment", part="Internet access"),
    Setting("search_about", "What agents search the web for", part="Add a web search"),
    Setting("search_url", "Address of the search engine (SearXNG)", part="Add a web search"),
    Setting("server_title", "Name", "what a tool server is called", "Add a tool server"),
    Setting("server_url", "Address", "where a tool server is reached", "Add a tool server"),
    Setting("server_about", "What agents use it for", part="Add a tool server"),
    Setting("server_reads", "Tools that only read, one in each line", part="Add a tool server"),
    Setting("server_writes", "Tools that change something there, one in each line", part="Add a tool server"),
)

SIGN_IN_GROUPS = (
    Setting("sign_in_group", "Group where people sign in", "one of the groups people are in where they sign in", "The list"),
    Setting("sign_in_gives", "Gives here", "the groups here that being in it gives", "The list"),
)

CONNECTIONS = (
    Setting("connect_groups", "Groups that may connect", part="Who may connect"),
    Setting("connect_members", "Members who may connect", part="Who may connect"),
    Setting("connect_clients", "Clients (AI apps or programs) that may connect", "one per line: name | where it sends what it reads "
            "(where its model runs). No client connects until it is named here.", "Who may connect"),
    Setting("token_member", "For", "whom an MCP token is for", "Connect a client"),
    Setting("token_servers", "Servers", "the servers an MCP token opens", "Connect a client"),
    Setting("token_client", "The AI app or program", "the one client an MCP token is for", "Connect a client"),
)


def frame(name: str, description: str = "") -> Setting:
    """A Frame of the organization's registry, on the page that says which every agent is given."""
    return Setting(f"frame-{name}", name, description, "Every agent is given")


def declared(group: dict, field: dict) -> Setting:
    """A field of a group of settings a module or the overlay declares."""
    return Setting(f"{group['key']}-{field['name']}", field["label"], field.get("help") or "")


def organization_settings(hub, me: dict, signed_in_by: str) -> dict[str, Setting]:
    """The organization's settings as ``me`` meets them on their page, by key (``ORGANIZATION``): the form, the facts and the search of the
    settings hold these, and a person's chat reads them (``nova/mcp_reading.py``)."""
    gone = set() if hub.is_policy_owner(me) else {"logo", "export"}
    if not signed_in_by:     # asked only where a gateway signs people in: elsewhere an admin adds everyone
        gone.add("ask_to_join")
    if not hooks.blank_kinds(hub.pack):   # (nothing here makes one)
        gone.add("blank_kinds")
    if len(hooks.editors(hub.pack)) < 2:
        gone.add("file_editor")
    return {s.key: s for s in ORGANIZATION if s.key not in gone}


def editor_name(hub, part: str) -> str:
    return next((m.organization.get("name", m.id) for m in [*hub.pack.modules, *hub.pack.connectors] if m.id == part), part)


def organization_said(hub, has: dict, p: dict) -> dict[str, str]:
    """What the organization's settings ``has`` say now, each in words, "" for one not set."""
    names = {r["id"]: r["name"] for r in hub.roles()}
    ticked = hub.blank_kinds()
    blanks = [f"{lbl} (.{k})" for k, (lbl, _) in hooks.blank_kinds(hub.pack).items() if k in ticked]
    starts = {"start:" + w.id: f"Start {w.title or w.id}" for w in (x["workflow"] for x in hub.workflows())}
    types = {t.id: t.plural for t in hub.record_types().values()}
    shorts = [{**types, **starts}.get(x) for x in p.get("shortcuts") or []]
    said = {"code": hub.organization_code(), "escalation_role": names.get(p.get("escalation_role")),
            "ask_to_join": "yes" if p.get("ask_to_join") else "no", "office_format": hub.OFFICE_FORMATS[hub.office_format()],
            "blank_kinds": ", ".join(blanks), "search_seconds": str(hub.search_ms() // 1000),
            "file_editor": editor_name(hub, hooks.part_of(hooks.editors(hub.pack)[0][0])) if "file_editor" in has else "",
            "shortcuts": ", ".join(x for x in shorts if x)}
    return {k: str((said.get(k) if k in said else p.get(k)) or "") for k in has}
