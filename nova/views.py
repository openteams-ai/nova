"""Views and dashboards: screens an organization or a module defines as data, under change control (a definition of kind
"view"). A view is a JSON file (``views/<id>.json``): ``id``, ``title``, ``summary``, ``nav`` (one of the organization's, not of one record),
``roles`` (the groups that may see it: with the policy owners they are the limit its record gets, ``nova/view_records.py``; left out: everyone, or for one
that is there already whoever may now; records still need read access) and ``widget``, a list of widgets::

    {
      "id": "results-today",
      "title": "Results to review",
      "nav": true,
      "roles": ["manager"],
      "summary": "What the lab sent today",
      "widget": [
        {
          "kind": "count",
          "title": "Waiting for a manager",
          "source": "items",
          "workflow": "lab-result-review",
          "status": ["open", "claimed"],
          "role": "manager"
        },
        {
          "kind": "table",
          "source": "items",
          "workflow": "lab-result-review",
          "columns": ["record", "held_by", "due_at"]
        },
        {
          "kind": "table",
          "source": "records",
          "type": "Observation",
          "where": "record.status == 'final'",
          "columns": [{"label": "Test", "path": "code.text"}, {"label": "Value", "path": "valueQuantity.value"}],
          "sort": "valueQuantity.value",
          "descending": true,
          "limit": 25,
          "grid": {"x": 0, "y": 2, "w": 8, "h": 4}
        }
      ]
    }

JSON has no comments, so the keys of a widget are listed here (a definition may carry ``"remark"`` on any object for its
own notes):

- ``kind``: ``count``, ``table``, ``list``, ``board``, ``chart``, ``line``, ``history``, ``tree`` (records of a type with
  a parent), ``timeline`` (records as bars over time), ``calendar`` (records on the day of their ``date``, a month at a time:
  ``nova/views_calendar.py``), ``links`` or ``picture`` (a picture of data, at one version of it).
- ``source``: ``items``, ``runs`` or ``records`` (``signatures``: sign-offs, below). Items and runs are of a ``workflow``;
  ``status`` is, for items, open claimed waiting held done cancelled, and for runs running completed cancelled; ``role``
  (items) limits them to work for that role.
- ``type`` (records): the record type, with those under it; ``Record`` is records of any type (a number, a table, a list, a
  board or a calendar: ``nova/any_record.py``), whose columns and condition read what every record has.
- ``columns`` (a table): for items, ``record`` (the record the work walks, by its key and title), ``held_by`` (by name,
  else "anyone in" its role) and ``due_at`` (in the organization's zone); ``work`` is the step it is at. None given:
  work, record, held_by. For records, field paths or ``{"label", "path"}`` objects.
- ``where``: a condition over ``record`` (records) or ``row`` (items and runs), and ``today`` (the organization's date:
  ``record.due <= today + 7d``).
- ``group_by``: board and chart, one column or bar per value; ``lanes`` (board): a row of columns for each value of a
  field (none last), as written. A record's state is ``status``, or ``state``: of a type that lists no states, the
  states of the workflows its records follow or a space gives it, each workflow's in its own order (``state_keys``).
- ``sort`` and ``descending`` (table and list): the field the rows are ordered by (else newest first), largest or latest
  first.
- ``order`` (list and board of records): the order people gave them by dragging (the type's field with ``rank``: true; a
  record not yet placed comes last); a row is dragged to a place by those who may edit it
  (``POST /records/<Type>/<id>/place``). A board keeps its cards in order within each column.
- ``sections`` (a list with ``order``): a reference field, a section for each record it may point at (those not in a final
  state, or with rows), and a last one for rows that point at none; dropping a row into another sets the field with its
  place. It may also be ``{"field": "crate", "where": "record.owner == of and record.status != 'closed'"}``: only the
  records that hold the condition (read as a widget's ``where`` is, over the section's record: ``of`` the record the view
  is of, ``me``) become sections, and a row is not dropped into one the list does not offer. ``unsectioned`` is what that
  last section is called.
- ``edit`` (table, list and tree of records): true lets a value be changed where it is read, by whoever may change it on the
  record's own page (``schema.in_place_fields``: one plain value; never where the record is kept), and a status open the
  record's moves (``nova/web/state_menu.py``). Left out: the list only shows.
- ``limit`` (a board: the most cards a column draws for each value it holds, and in each lane; under them it says how
  many of how many, with a link to the list of them all where a list's filters can say it: ``nova/board_rest.py``), and
  ``grid`` (where it sits on a 12-column grid: ``x`` and ``w`` are columns, ``y`` and ``h`` rows).

A board's columns are the states of the workflows its cards follow (``card_states``). It may name them itself, and add
chips above it::

    {
      "kind": "board",
      "type": "Task",
      "group_by": "status",
      "column": [
        {"label": "Doing", "states": ["in-progress", "in-review"], "wip": 3}
      ],
      "quick": [
        {"label": "Due this week", "where": "record.due <= today + 7d"}
      ]
    }

- ``column``: optional; ``label`` is what the column is called (else its state, or its states, in words), ``states`` the
  states whose cards it holds (none in two columns), ``wip`` the most cards it should hold, a positive whole number. It is
  said, never enforced: the header reads "4 of 3" and marks the column over, and a card is still dragged in. A card in a
  state no column names is under "Other".
- A column may say ``mark`` in place of ``states``: ``"open"``, ``"finished"`` or ``"in force"``, as ``record is …`` asks it. It
  holds the cards that are so, whatever their state is called and whichever workflow they follow, each in the first such
  column; a card is not dragged into it. A board of records of any type may have columns only of this kind.
- ``quick``: optional, at most 8: a toggle chip above the board for each; the chips switched on combine with AND (and
  with the widget's own ``where``), and which are on is in the address (``/views/<id>?quick1=0,2``: the widget's place in
  the view, the chips' places). Each is a ``label`` and a ``where``, a condition as a widget's reads.

Other widgets, each shown as the widget object only::

    {
      "kind": "chart", "type": "Task", "via": "parent", "group_by": "status", "stack": true,
      "column": [{"label": "Done", "states": ["done"]}]
    }

``stack`` makes one bar split into its groups (a lifecycle's in its order), each group's words and number under it;
``column`` is optional, as a board's (``label``, ``states``; no ``wip``), a lifecycle's part in its first state's tone.
::

    {
      "kind": "tree", "type": "Task", "via": "parent", "columns": ["status", "assignee"],
      "add": "Task", "empty": "No tasks yet."
    }

``columns`` are lined up on the right of each row, under their names (a state as its lozenge); ``add`` is a box at the end
of the list, a section or a column that takes a title and Enter (``nova/web/add_here.py``), the viewed record named by the
``via`` field, else where the new one is kept; ``empty`` is what a widget with nothing to show says (else "Nothing yet.")::

    {
      "kind": "timeline", "type": "Milestone", "start": "starts", "end": "due",
      "progress": {"type": "Task", "via": "milestone", "done": "record.status == 'done'", "where": "record.status != 'dropped'"}
    }

``progress`` puts on each bar how many of the records of ``type`` whose ``via`` names it (and hold ``where``) hold
``done``, "4 of 9 done", its done share drawn solid::

    {"kind": "links", "title": "Shortcuts", "links": [{"label": "Results", "href": "/records/Observation"}]}

A ``links`` widget is places to go, not records::

    {"kind": "picture", "picture": "Chart/01jd2v", "version": 3}

A ``picture`` widget is a picture of data (``nova/pictures.py``) as it was at that version, under its own title unless
``title`` gives another. Without ``version``, which only a view of a space may leave out, it follows the picture. Its data is
asked for as whoever looks. Someone who may not open it has no box for it, and a view of nothing else is not offered to them::

    {
      "kind": "line", "type": "Order", "measure": "sum(total)", "x": "placed_on:month", "series": "customer.owner"
    }

``measure`` (count, chart and line, of records) is ``sum``, ``avg``, ``min`` or ``max`` of a number or decimal field
(``min`` and ``max``: a date too); none: how many. ``x`` (line) is a date or time field by month, quarter or year;
``series`` (line, optional) gives a line per value (the 8 largest; the rest as "Other")::

    {
      "kind": "chart", "type": "Entry", "rows": "lines",
      "group_by": "lines.*.account.group",
      "measure": "sum(lines.*.amount_in - lines.*.amount_out)",
      "where": "it.memo != 'opening'"
    }

``rows`` (count, chart and line, of records) counts each row of a table once, not each record; ``group_by`` is a column
of the rows, or one reference followed from it; ``measure`` a column, or a net of two (a missing side as 0); in ``where``,
``it`` is the row and ``record`` the record it is in::

    {"kind": "table", "source": "signatures", "columns": ["at", "by", "meaning", "record", "current"]}

``signatures`` are sign-offs: who signed what, and when (with ``type``, of that type; else of every type they read); a
condition reads ``row``.

A timeline draws each record as a bar from one date field to another, in rows grouped by a field, with a line for
today across it. It only shows: nothing on it moves a record, and each bar opens its record::

    {
      "kind": "timeline", "type": "Release", "start": "starts_on", "end": "ships_on", "group_by": "team",
      "where": "record.status != 'dropped'", "limit": 500
    }

``start`` and ``end`` are date or time fields of the type, or ``meta.lastUpdated`` (when the record last changed): where
the bar begins and ends. ``group_by`` is a field of its own records, one band of bars for each value (left out: one
band). A record with one of the two dates is drawn as a point; one with neither is not drawn, and is counted in a line
under the chart. ``limit`` is the most bars drawn (the rest are counted, not drawn).

A view may be of one record (``of``), over a period: it opens as a tab on that record's page, or at
``/views/<id>?of=Client/7f3a&from=2026-01-01&through=2026-03-31``, and is in no list of views::

    {
      "id": "client-books",
      "of": "Client",
      "period": true,
      "lead": true,
      "widget": [
        {
          "kind": "chart", "type": "Entry",
          "where": "record.on >= period.from and record.on <= period.through"
        }
      ]
    }

``of`` is a type work is about (a subject type): records widgets count only the records about the one it is opened on,
sign-offs only those on them. ``period`` asks for a period (left out: the year so far). ``lead`` makes the record's page
open on this view, its first tab; the details are the next (left out: the page opens on the details; of the views that
lead, the first by title). In a condition ``period.from`` and ``period.through`` are the period, ``period.before`` the day
before it, and ``of.<field>`` the record it is of, as the member may read it.

A view of one record shows records and sign-offs, never work items or runs.

A view may be of a record of any type, not only one work is about: a widget of records says which field of them points
at it (``via``), and lists the records whose reference field names the viewed one (or that were linked to it by hand,
for a link the type allows), read from the links index, by the record's own type or one above it. It works for every kind
of records widget, a board too::

    {
      "id": "client-work",
      "of": "Client",
      "widget": [
        {"kind": "board", "type": "Engagement", "via": "client", "group_by": "status"}
      ]
    }

The view is of any type (the page of one client has a tab for it); the board lists the ``Engagement`` records whose
``client`` is the one the view is of (a reference field of Engagement that points at a Client).

A tree widget whose ``via`` is its type's own tree field (``"via": "parent"``) lists the viewed record's whole
subtree, every level below it, nested; at most its ``limit`` (it says so when there are more).

``me`` in a view's condition is the member looking at it, as their id (``record.assignee == me``), so one view is
each reader's own. A check or a workflow's condition that says ``me`` is refused: no one is reading there.

A history chart is how many records, or a total, stood under a condition on each day of a window, read from each
record's versions (``nova/views_history.py``)::

    {
      "kind": "history", "type": "Parcel", "where": "record.status != 'delivered'", "measure": "sum(weight)",
      "group_by": "status", "days": 30, "guide": true
    }

``measure`` is a sum of a number or decimal field (none: how many). ``group_by`` is optional: a band or line per value;
with ``"stack": true`` they are piled up (cumulative flow). ``days`` is the last 30 days (1 to 366), or ``window`` is
``{"from": "of.starts", "to": "of.ends"}``: a day, today, or a date of the record a view is of. ``guide`` draws a dashed
line from what stood as the window opened (else on the first day with anything) down to zero on its last day.

A window's end may be several, the first that the record has set (``"from": ["of.started", "of.starts"]``). With ``via``,
``"kept": "carried"`` names a list of the viewed record's own that says which records left it: they stay counted, as
they stood when they left, so a finished stretch of work reads as it stood when it ended.

A path (``group_by``, ``x``, ``series``, ``measure``) is a field by its name or path, or one reference followed to a
field of the record it names (``customer.owner``). A date or time grouped by ``:day``, ``:week`` (Monday to Sunday), ``:month``, ``:quarter`` or ``:year``
(``"group_by": "placed_on:quarter"``), a reference followed, a measure, a series or a line are worked out in the
database (``nova/views_query.py`` says how, and what they may hold); a board groups by a field of its own
records as they are.

Every widget is computed for the member looking at it: records only from data classes they may read, items and
runs only with what visibility allows. What a widget of records reads, and what its viewer may see of it, is one answer for
every kind of widget (``nova/views_access.py``).

The graphical editor (``nova/web/dashboard_pages.py``, on the canvas of ``canvas_pages.py``) works on the document ``doc_of`` reads from the text
and writes it back with ``to_text``; what it offers (kinds, sources, operators) is ``editor_spec``, from the lists
below, so the editor and the checks never disagree. A filter it builds with pickers is ``{"match": "all"|"any",
"rules": [{"path", "op", "value"|"today"}]}``, written as a ``where`` condition by ``where_of`` and read back by
``where_parts`` (None when a condition says more than pickers can: it stays as written).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from . import acting
from . import any_record
from . import remarks
from . import expr
from . import person_paths
from . import schema
from . import space_starts, specifications, state_keys
from . import views_access
from . import views_calendar
from . import views_query
from . import views_rows
from . import views_words
from .finished import Finished
from .natural import natural_key
from .workflows import DefinitionError
from . import decimals

ID = re.compile(r"[a-z][a-z0-9\-]*")
WIDGETS = ("count", "table", "list", "board", "chart", "line", "history", "tree", "timeline", "calendar", "links", "picture")
UNSOURCED = ("links", "picture")   # kinds that list nothing: where to go, and a picture that asks for its own data
SOURCES = ("items", "runs", "records", "signatures")
ITEM_STATUS = ("open", "claimed", "waiting", "held", "done", "cancelled")
RUN_STATUS = ("running", "completed", "cancelled")
RESERVED = {"new"}
COLUMNS = 12          # the grid's columns
MAX_ROWS = 200        # how far down a widget may sit
MAX_HEIGHT = 24       # rows one widget may span
HREF = re.compile(r"(/(?!/)[^\s\"'<>]*|https://[^\s\"'<>]+)")  # a page of the hub, or a secure address elsewhere
VIEW_PAGE = re.compile(r"/views/([a-z][a-z0-9-]*)(?:[/?#].*)?")   # and of those, a view's

# What each kind of widget shows and which keys it uses: the editor's palette and side panel are built from this.
KINDS = {
    "count": {"label": "Number", "about": "How many records or items match, or a total of their values",
              "sources": SOURCES, "options": ["filter", "rows", "measure"], "size": [3, 2]},
    "table": {"label": "Table", "about": "Rows with the columns you choose", "sources": SOURCES,
              "options": ["filter", "rows", "columns", "edit", "add", "sort", "limit"], "size": [12, 4]},
    "list": {"label": "List", "about": "A short list: each row's first column, the others beside it",
             "sources": SOURCES, "options": ["filter", "rows", "columns", "edit", "add", "sort", "limit"], "size": [6, 4]},
    "board": {"label": "Board", "about": "A column per value, with a card per row", "sources": ("items", "runs", "records"),
              "options": ["filter", "group_by", "lanes", "columns", "add", "limit"], "size": [12, 5]},
    "chart": {"label": "Bar chart", "about": "How many rows have each value, or a total for each", "sources": SOURCES,
              "options": ["filter", "rows", "group_by", "measure"], "size": [6, 4]},
    "line": {"label": "Line chart", "about": "A number by month, quarter or year", "sources": ("records", "signatures"),
             "options": ["filter", "rows", "measure", "x", "series"], "size": [12, 4]},
    # worked out in nova/views_history.py; its window (days, window) is written in the view's text, so the editor's
    # palette does not offer it (a view that has one opens in the editor and keeps its keys)
    "history": {"label": "History chart", "about": "How many records, or a total, stood under a condition on each "
                "day of a window", "sources": ("records",), "options": ["filter", "measure", "group_by"],
                "size": [12, 4], "palette": False},
    "tree": {"label": "Tree", "about": "Records of a type with a parent, as an outline", "sources": ("records",),
             "options": ["filter", "columns", "edit", "add", "limit"], "size": [6, 5]},
    "timeline": {"label": "Timeline", "about": "Records as bars from one date to another, in bands, with a line for today",
                 "sources": ("records",), "options": ["filter", "group_by", "start", "end", "limit"], "size": [12, 5]},
    "calendar": {"label": "Calendar", "about": "Records on the day a date of theirs falls on, a month at a time",
                 "sources": ("records",), "options": ["filter", "date", "columns", "limit"], "size": [12, 8]},
    "links": {"label": "Links", "about": "Places to go: other views, lists, pages", "sources": (),
              "options": ["links"], "size": [4, 3]},
    "picture": {"label": "Picture", "about": "A picture of data that was made in Nova", "sources": (),
                "options": ["picture"], "size": [6, 5]},
}
SOURCE_LABELS = {"records": "Records", "items": "Tasks", "runs": "Workflows", "signatures": "Sign-offs"}
# What a filter over work items or runs may look at (records: the fields of their type).
ROW_FIELDS = {
    "items": [{"name": "title", "path": "title", "label": "Title", "type": "string"},
              # what the work is: the step it is at (Check the draft), else its title
              {"name": "work", "path": "work", "label": "Work", "type": "string"},
              {"name": "role", "path": "role", "label": "Group", "type": "role"},
              {"name": "kind", "path": "kind", "label": "Kind", "type": "choice",
               "choices": ["task", "gate", "notice", "hold"]},
              {"name": "priority", "path": "priority", "label": "Priority", "type": "string"},
              {"name": "claimed_by", "path": "claimed_by", "label": "Claimed by", "type": "string"},
              # who holds it: who took it, else whom it was given to (shown by name; with neither, its role)
              {"name": "held_by", "path": "held_by", "label": "Assignee", "type": "string"},
              {"name": "run_title", "path": "run_title", "label": "About", "type": "string"},
              # the record the work walks (Type/id; shown by its key and title: JOB-4 Fix the autoclave)
              {"name": "record", "path": "record", "label": "Record", "type": "reference"},
              {"name": "created_at", "path": "created_at", "label": "Created", "type": "datetime"},
              {"name": "due_at", "path": "due_at", "label": "Due", "type": "datetime"}],
    "runs": [{"name": "title", "path": "title", "label": "Title", "type": "string"},
             {"name": "workflow_id", "path": "workflow_id", "label": "Workflow", "type": "string"},
             {"name": "status", "path": "status", "label": "Status", "type": "choice", "choices": list(RUN_STATUS)},
             {"name": "started_by", "path": "started_by", "label": "Started by", "type": "string"},
             {"name": "created_at", "path": "created_at", "label": "Started", "type": "datetime"}],
    # a sign-off (a person's signature on a record, or on a decision about one); current: whether it still covers
    # the record as it is, worked out for the rows a table or list shows (not filtered or counted on)
    "signatures": [{"name": "at", "path": "at", "label": "Signed", "type": "datetime"},
                   {"name": "by", "path": "by", "label": "Signed by", "type": "member"},
                   {"name": "meaning", "path": "meaning", "label": "Meaning", "type": "string"},
                   {"name": "record", "path": "record", "label": "Record", "type": "reference"},
                   {"name": "type", "path": "type", "label": "Record type", "type": "string"},
                   {"name": "title", "path": "title", "label": "Record title", "type": "string"},
                   {"name": "version", "path": "version", "label": "Version", "type": "number"},
                   {"name": "comment", "path": "comment", "label": "Comment", "type": "text"},
                   {"name": "current", "path": "current", "label": "Still current", "type": "boolean",
                    "filter": False}],
}
# What a table, list or board of work shows when it names no columns: what the work is (the step it is at), the
# record it is on (its key and title) and who holds it; never the workflow's name alone, which every row shares.
ITEM_COLUMNS = [{"label": "Work", "path": "work"}, {"label": "Record", "path": "record"},
                {"label": "Assignee", "path": "held_by"}]


def shown_columns(w: dict) -> list[dict]:
    """The columns a table, list or board widget shows: its own, else (work items) ``ITEM_COLUMNS``, else the title.
    The first names the row and opens it."""
    if w.get("columns"):
        return w["columns"]
    if any_record.is_any(w):
        return any_record.COLUMNS
    return ITEM_COLUMNS if w.get("source") == "items" else [{"label": "Title", "path": "title"}]


MEASURE_KINDS = ("count", "chart", "line")  # the kinds a measure, a bucket or a reference followed is worked out for
# Filter operators, as the editor names them, and the condition each writes.
# (a date field's editor says "is before" for <, "is on or after" for >=...)
OPS = {"under": "is anywhere under", "==": "is", "!=": "is not", "in": "is one of", "not in": "is none of", "<": "is less than",
       "<=": "is at most", ">": "is more than", ">=": "is at least", "empty": "is empty", "set": "is not empty"}


@dataclass
class View:
    id: str
    title: str
    summary: str = ""
    nav: bool = True
    roles: list[str] = field(default_factory=list)
    widgets: list[dict] = field(default_factory=list)
    source: str = ""
    of: str | None = None   # the type of the one record it is opened on (``context``)
    period: bool = False    # it is over a period: ``period.from``, ``period.through``, ``period.before``
    lead: bool = False      # of one record: its page opens on this view's tab, first of its tabs, not on its details
    default_for: list[str] = field(default_factory=list)  # the types it is the default view of: no generated one is made
    generated: bool = False  # worked out from the types (``nova/defaults.py``), not stored
    ref: str = ""            # the record it is (``nova/view_records.py``)
    space: str | None = None  # the space it belongs to; None: the whole organization's
    tab: float | None = None  # its place among its space's tabs
    version: int = 0         # its record's version


PERIOD_KEYS = ("from", "through", "before")


def editor_spec(doc: dict | None = None) -> dict:
    """What the graphical editor offers, from this module's own lists. ``doc``: the view being edited: a connector's viewer that it
    names is a kind too, one written in the view's text, so that the editor keeps it as it is."""
    from .views_query import BUCKETS, MEASURES
    viewers = {str(w.get("kind")): {"label": "Document viewer", "about": "The file a field of the record holds", "sources": [],
                                    "options": [], "size": [6, 8], "palette": False}
               for w in (doc or {}).get("widget") or [] if schema.viewer_part(str(w.get("kind")))}
    return {"kinds": {k: {**v, "sources": list(v["sources"])} for k, v in {**KINDS, **viewers}.items()},
            "sources": SOURCE_LABELS, "item_status": list(ITEM_STATUS), "run_status": list(RUN_STATUS),
            "row_fields": ROW_FIELDS, "ops": OPS, "columns": COLUMNS, "max_height": MAX_HEIGHT,
            "measures": list(MEASURES), "buckets": list(BUCKETS)}


def _grid(g, where: str, problems: list[str]) -> dict | None:
    if g is None:
        return None
    if not isinstance(g, dict) or not all(isinstance(g.get(k), int) and not isinstance(g.get(k), bool)
                                          for k in ("x", "y", "w", "h")):
        problems.append(f"{where}: grid is {{ x = column, y = row, w = columns wide, h = rows high }}, in whole numbers")
        return None
    x, y, w, h = g["x"], g["y"], g["w"], g["h"]
    if not (0 <= x < COLUMNS and 1 <= w <= COLUMNS and x + w <= COLUMNS):
        problems.append(f"{where}: grid: it must fit the {COLUMNS} columns (x from 0, x + w at most {COLUMNS})")
    if not (0 <= y <= MAX_ROWS and 1 <= h <= MAX_HEIGHT):
        problems.append(f"{where}: grid: y is 0 to {MAX_ROWS} and h 1 to {MAX_HEIGHT}")
    return {"x": x, "y": y, "w": w, "h": h}


def _viewer(w: dict, i: int, where: str) -> tuple[dict, list[str]]:
    """A connector's viewer on a view of one record (``{"kind": "<connector>.viewer", "of": "file"}``, #771): it lists nothing, and shows
    the file the named field of that record holds."""
    # (what every widget holds, as one that lists nothing has it)
    one, problems = widget({"kind": "links", "title": w.get("title", ""), "grid": w.get("grid"), "links": [{"label": "-", "href": "/"}]}, i)
    problems += [f"{where}: a document viewer shows a file, so it has no {k}" for k in w
                 if k not in ("kind", "title", "grid", "of", "remark") and w[k] not in (None, "", [], False)]
    if not isinstance(w.get("of"), str) or not w["of"]:
        problems.append(f'{where}: say which field holds the file it shows ("of": "file")')
    return {**one, "kind": w["kind"], "links": [], "of": str(w.get("of") or "")}, problems


def widget(w, i: int) -> tuple[dict | None, list[str]]:
    """One widget as the hub uses it, and what is wrong with it (in words, naming it)."""
    problems: list[str] = []
    if not isinstance(w, dict):
        return None, [f"widget {i + 1}: a widget is a table of keys ([[widget]])"]
    where = f"widget {w.get('title') or i + 1}"
    kind = w.get("kind", "table")
    if isinstance(kind, str) and schema.viewer_part(kind):
        return _viewer(w, i, where)
    src = "action" if "action" in w else None if kind in UNSOURCED else w.get("source", "records")
    if w.get("of") is not None:
        problems.append(f"{where}: of is for a document viewer: the field whose file it shows")
    for k in w:
        if k not in WIDGET_KEYS and not (k == "closed" and kind == "picture"):   # (a text as told to who may not open the picture: ``pictures.told``)
            import difflib
            near = difflib.get_close_matches(str(k), WIDGET_KEYS, n=1)
            problems.append(f"{where}: a widget has no key {k!r}" + (f" (did you mean {near[0]!r}?)" if near else
                                                                    f" (its keys: {', '.join(WIDGET_KEYS)})"))
    if kind not in WIDGETS:
        problems.append(f"{where}: kind is one of {', '.join(WIDGETS)}")
    if src == "action":   # the rows come from an action of the organization's (``nova/list_actions.py``)
        if kind != "list" or set(w) - {"kind", "title", "action", "grid", "empty"} or not isinstance(w.get("action"), str):
            problems.append(f'{where}: a list that an action gives says "kind": "list", "action", and nothing of what it shows (no source, '
                            f"type, where, columns)")
    elif kind not in UNSOURCED and src not in SOURCES:
        problems.append(f"{where}: source is one of {', '.join(SOURCES)}")
    elif kind in KINDS and kind not in UNSOURCED and src not in KINDS[kind]["sources"]:
        problems.append(f"{where}: {schema.a_an(KINDS[kind]['label'].lower())} shows "
                        + " or ".join(SOURCE_LABELS[x].lower() for x in KINDS[kind]["sources"]))
    if src == "records" and not w.get("type"):
        problems.append(f"{where}: say which record type it shows")
    status = w.get("status") or []
    status = [status] if isinstance(status, str) else list(status)
    allowed = ITEM_STATUS if src == "items" else RUN_STATUS if src == "runs" else None
    if allowed:
        for s in status:
            if s not in allowed:
                problems.append(f"{where}: status {s!r} is not one of {', '.join(allowed)}")
    if w.get("where"):
        try:
            expr.check(w["where"], reader=True, places=src == "records" and w.get("kind") != "history")
            if not w.get("rows") and any(p == "it" or p.startswith("it.") for p in expr.paths(w["where"])):
                problems.append(f"{where}: where: it is a row of the table rows names, and this widget counts no rows")
        except expr.ExprError as exc:
            problems.append(f"{where}: where: {exc}")
    via = w.get("via")
    if via is not None and (not isinstance(via, str) or not via.strip()):
        problems.append(f"{where}: via is the name of the field of the records that points at the record the view is "
                        f"of (\"via\": \"client\")")
        via = None
    elif via is not None and src != "records":
        problems.append(f"{where}: via is for a widget of records: it lists the records whose field points at the "
                        f"record the view is of")
        via = None
    rows = w.get("rows")
    if rows is not None and (not isinstance(rows, str) or not rows):
        problems.append(f"{where}: rows is the name of one of the type's tables (lines): each row is one line or counted once")
        rows = None
    elif rows is not None and (kind not in ("table", "list", "count", "chart", "line") or src != "records"):
        problems.append(f"{where}: rows is for a table, a list, a number, a bar chart or a line chart of records")
    elif rows is not None and kind in views_rows.LISTS:
        problems += [f"{where}: {k} is for a list of records, not of a table's rows" for k in
                     ("edit", "add", "order", "sections", "every_kind") if w.get(k)]
    if kind in ("board", "chart") and not w.get("group_by") and not (src == "records" and w.get("type") == schema.ROOT):
        problems.append(f"{where}: {schema.a_an(kind)} needs group_by: the path whose values make its columns")
    problems += _timeline_problems(w, kind, where)
    if kind == "calendar" and (not isinstance(w.get("date"), str) or not w["date"]):
        problems.append(f"{where}: a calendar needs date: the date field whose day each record is on")
    elif kind != "calendar" and w.get("date") is not None:
        problems.append(f"{where}: date is for a calendar")
    problems += _numbers_problems(w, kind, src, where)
    problems += _lanes_problems(w, kind, where)
    order, sections, sections_where, unsectioned = _order_problems(w, kind, src, where, problems)
    if kind == "history":
        from .views_history import window_problems
        problems += window_problems(w, where)
    else:
        for k in ("days", "window", "stack", "guide", "kept"):
            if k == "stack" and kind == "chart":  # a bar chart's one bar, split into its groups
                if not isinstance(w.get(k, False), bool):
                    problems.append(f"{where}: stack is true or false: one bar split into the chart's groups")
            elif w.get(k) is not None:
                problems.append(f"{where}: {k} is for a history chart" + (" (or stack, a bar chart)" if k == "stack"
                                                                         else ""))
    cols = []
    for c in w.get("columns", []) or []:
        if isinstance(c, str):
            c = {"path": c}
        if isinstance(c, dict) and "days_until" in c:
            to = c["days_until"]
            if not isinstance(to, str) or not to or c.get("path"):
                problems.append(f"{where}: a column of days says days_until, the date it counts to, and no path")
            elif src != "records" or kind not in ("table", "list", "board", "tree") or w.get("type") == schema.ROOT:
                problems.append(f"{where}: days_until is for a column of a table, list, board or tree of records of a type")
            else:
                cols.append({"label": c.get("label") or f"Days until {to.split('.')[-1].replace('_', ' ')}", "path": to,
                             "days_until": True, **({} if c.get("label") else {"made": True})})
            continue
        if isinstance(c, dict) and ("holder" in c or "cases" in c):
            if src != "records" or kind not in ("table", "list", "board", "tree") or w.get("type") == schema.ROOT:
                problems.append(f"{where}: holder and cases are for a column of a table, list, board or tree of records of a type")
            elif got := views_words.column(c, len(cols), where, problems):
                cols.append(got)
            continue
        if not isinstance(c, dict) or not c.get("path"):
            problems.append(f"{where}: every column needs a path")
            continue
        cols.append({"label": c.get("label") or c["path"].split(".")[-1].replace("_", " ").capitalize(),
                     "path": c["path"]})
    links = []
    for ln in w.get("links", []) or []:
        if not isinstance(ln, dict) or not ln.get("label") or not HREF.fullmatch(str(ln.get("href", ""))):
            problems.append(f"{where}: every link needs a label and an href: a page in Nova (/...) or an "
                            f"https:// address")
            continue
        links.append({"label": str(ln["label"]), "href": str(ln["href"])})
    if kind == "links" and not links:
        problems.append(f"{where}: a links widget needs at least one link")
    if kind == "picture":
        if not w.get("closed") and not schema.REF_TEXT.fullmatch(str(w.get("picture") or "")):
            problems.append(f"{where}: say which picture it shows, by its address (Type/id)")
        if w.get("version") is not None and (not isinstance(w["version"], int) or isinstance(w["version"], bool) or w["version"] < 1):
            problems.append(f"{where}: version is which version of the picture it keeps, a whole number")
        problems += [f"{where}: a picture asks for its own data, so it has no {k}" for k in w if k not in ("kind", "title", "grid", "picture", "version")
                     and k in WIDGET_KEYS and w[k] not in (None, "", [], False)]
    else:
        problems += [f"{where}: {k} is for a picture" for k in ("picture", "version") if w.get(k) is not None]
    sort = w.get("sort")
    if sort is not None and (not isinstance(sort, str) or not sort):
        problems.append(f"{where}: sort is the path of the field the rows are ordered by")
        sort = None
    try:
        limit = int(w.get("limit", 500 if kind in ("tree", "timeline", "calendar") else 25))
    except (TypeError, ValueError):
        problems.append(f"{where}: limit is a whole number")
        limit = 25
    grid = _grid(w.get("grid"), where, problems)
    own_columns = _board_columns(w.get("column"), "board" if kind == "chart" and w.get("stack") is True else kind,
                                 where, problems, wip=kind == "board")
    quick = _quick(w.get("quick"), kind, where, problems)
    add, empty, progress = _add_empty_progress(w, kind, src, via, where, problems)
    asked = w.get("query")
    if asked is not None and (not isinstance(asked, str) or not asked.strip() or src != "records" or w.get("type") != schema.ROOT):
        problems.append(f"{where}: query is an advanced search (\"type = Task AND due < now()\"), for a widget of records of any type ({schema.ROOT})")
        asked = None
    elif asked and (sort or w.get("descending")):
        problems.append(f"{where}: sort: what an advanced search finds is ordered by the search itself (ORDER BY)")
    every = w.get("every_kind", False)
    if not isinstance(every, bool):
        problems.append(f"{where}: every_kind is true or false: list every kind of page in the type's tree that the "
                        f"reader may read, not only the type's own")
        every = False
    elif every and src != "records":
        problems.append(f"{where}: every_kind is for a widget of records")
        every = False
    edit = w.get("edit", False)
    if not isinstance(edit, bool):
        problems.append(f"{where}: edit is true or false: whether a value is changed where the list shows it")
        edit = False
    elif edit and (kind not in ("table", "list", "tree") or src != "records"):
        problems.append(f"{where}: edit is for a table, a list or a tree of records")
        edit = False
    return ({"kind": kind, "source": src, "title": str(w.get("title", "")), "type": w.get("type"),
             "workflow": w.get("workflow"), "status": status, "role": w.get("role"), "where": w.get("where"),
             "via": via.strip() if via else None, "under_of": src == "records" and _under_of(w.get("where")), "columns": cols, "group_by": w.get("group_by"), "sort": sort,
             "descending": bool(w.get("descending")), "limit": limit, "links": links, "grid": grid,
             "measure": w.get("measure"), "x": w.get("x"), "series": w.get("series"), "rows_of": rows,
             "lanes": w.get("lanes") if isinstance(w.get("lanes"), str) else None,
             "board_columns": own_columns, "order": order, "sections": sections,
             "sections_where": sections_where, "unsectioned": unsectioned, "quick": quick, "days": w.get("days"), "window": w.get("window"),
             "stack": bool(w.get("stack")), "guide": bool(w.get("guide")), "kept": w.get("kept"),
             "start": w.get("start"), "end": w.get("end"), "date": w.get("date"),
             "picture": w.get("picture"), "version": w.get("version"), "closed": bool(w.get("closed")), "add": add, "empty": empty, "progress": progress,
             "every_kind": every, "edit": edit, "query": asked, "action": w.get("action")}, problems)


# what is wrong with ``"add": "Record"`` where no record keeps what is added
ANY_KEPT = f"add: {schema.ROOT} is any kind of record that the record of the view keeps, so it is for a view of one, with no via: name the type"


def _add_empty_progress(w: dict, kind: str, src, via, where: str, problems: list[str]):
    """A widget's ``add`` (the type of record it offers to add: the viewed record is named by its ``via`` field, else is where
    it is kept), its
    ``empty`` (what it says when it shows nothing) and a timeline's ``progress`` (how much of what is under each bar is
    done), as written; ``catalog.check_view`` resolves the types and fields."""
    add = w.get("add")
    if add is not None and (not isinstance(add, str) or not add):
        problems.append(f"{where}: add is the record type it offers to add (\"add\": \"Task\")")
        add = None
    elif add is not None and (src != "records" or kind not in ("table", "list", "board", "tree")):
        problems.append(f"{where}: add is for a table, a list, a board or a tree of records")
        add = None
    empty = w.get("empty")
    if empty is not None and (not isinstance(empty, str) or not empty.strip()):
        problems.append(f"{where}: empty is the words it says when it has nothing to show")
        empty = None
    elif empty is not None and kind == "links":
        problems.append(f"{where}: empty is for a widget that can have nothing to show (a links widget has its links)")
        empty = None
    raw = w.get("progress")
    progress = None
    if raw is not None and kind != "timeline":
        problems.append(f"{where}: progress is for a timeline: how much of what is under each bar is done")
    elif raw is not None:
        say = f"{where}: progress"
        if not isinstance(raw, dict):
            problems.append(f"{say} is an object: type, via, done and where (\"progress\": {{ \"type\": \"Task\", \"via\": "
                            f"\"project\", \"done\": \"record.status == 'done'\" }})")
        else:
            for k in raw:
                if k not in ("type", "via", "done", "where"):
                    problems.append(f"{say}: it has no key {k!r} (its keys: type, via, done, where)")
            for k in ("type", "via", "done"):
                if not isinstance(raw.get(k), str) or not raw[k].strip():
                    problems.append(f"{say}: it needs {k}" + {
                        "type": ": the record type counted under each bar",
                        "via": ": that type's field that points at a bar's record",
                        "done": ": the condition a counted record is done by"}[k])
            for k in ("done", "where"):
                if isinstance(raw.get(k), str) and raw[k].strip():
                    try:
                        expr.check(raw[k], reader=True)
                    except expr.ExprError as exc:
                        problems.append(f"{say}: {k}: {exc}")
                elif k == "where" and raw.get(k) is not None:
                    problems.append(f"{say}: where is a condition, as text")
            if not any(p.startswith(say) for p in problems):
                progress = {"type": raw["type"].strip(), "via": raw["via"].strip(), "done": raw["done"].strip(),
                            "where": (raw.get("where") or "").strip() or None}
    return add, empty, progress


MARKED = {"open": "Open", "finished": "Finished", "in force": "In force"}   # a column's ``mark``, and its name


def marked_columns(columns: list[dict]) -> list[dict]:
    """A board's columns with each one that says a ``mark`` holding the cards put under it (``mark_key``)."""
    return [{**c, "states": [f"mark:{c['mark']}"]} if c.get("mark") else c for c in columns]


def mark_key(hub, member: dict, columns: list[dict], rows: list, plain):
    """What puts a record in its column where some columns say a ``mark``: the first of them that it is, else what puts it there
    without (``plain``)."""
    marks = [c["mark"] for c in columns if c.get("mark")]
    work = Finished(hub, member, {r["resourceType"]: 1 for r in rows if r.get("resourceType")})

    def key(r):
        said = set(work.said(r).values())
        return next((f"mark:{m}" for m in marks if m in said), None) or plain(r)
    return key


def _board_columns(raw, kind: str, where: str, problems: list[str], wip: bool = True) -> list[dict]:
    """A board's own columns (``[[widget.column]]``) as written: a label, the states it holds and its limit; or a
    stacked bar chart's parts (``wip``: False, a part has no limit). Which states there are, that none is in two
    columns and that a limit is a positive whole number are ``catalog.check_view``'s, which knows the type."""
    if raw is None:
        return []
    if kind != "board":
        problems.append(f"{where}: column is for a board (its columns, each holding some states) or a stacked bar "
                        f"chart (its parts)")
        return []
    if not isinstance(raw, list) or not raw or not all(isinstance(c, dict) for c in raw):
        problems.append(f"{where}: column is a list of tables ([[widget.column]]), each with label, states and wip")
        return []
    out = []
    for i, c in enumerate(raw):
        named = f"{where}: column {c['label']!r}" if isinstance(c.get("label"), str) and c["label"] else \
            f"{where}: column {i + 1}"
        for k in c:
            if k not in ("label", "states", "wip", "mark") or (k in ("wip", "mark") and not wip):
                problems.append(f"{named}: a column has no key {k!r} (its keys: label, states"
                                + (", wip)" if wip else "; wip is a board's)"))
        states = c.get("states")
        if (mark := c.get("mark")) is not None:
            if states is not None or mark not in MARKED:
                problems.append(f"{named}: mark is one of {', '.join(MARKED)}, in place of states")
            mark, states = mark if mark in MARKED else None, []
        elif not isinstance(states, list) or not states or not all(isinstance(x, str) and x for x in states):
            problems.append(f"{named}: states is a list of the states it holds, like [\"in-progress\"]")
            states = []
        if c.get("label") is not None and not isinstance(c["label"], str):
            problems.append(f"{named}: label is text")
        label = c["label"] if isinstance(c.get("label"), str) else ""
        out.append({"label": label or (MARKED[mark] if mark else ""), "states": list(states), "wip": c.get("wip"),
                    **({"mark": mark} if mark else {})})
    return out


def card_states(hub, rt, cards, scope: dict | None = None, *, outcomes: bool = False) -> list[str]:
    """The states a board's ``cards`` (records of ``rt``) can be in or be moved to, in the lifecycle's order: those
    of the workflow each card follows (``Hub.type_for``: a card goes on with the one it was made with, and a board
    shows the union), those a person moves a record to by hand, and the ones the cards are in; not every value the state field takes (a value only the type lists, which nothing moves a record to). A
    type with no workflow gives every state of its lifecycle. ``scope``: the record the cards are of, when it is the
    one whose choice names their workflow (``workflow.from``): a board of it with no card yet has the states of the
    workflow its cards will follow, not the type's default. ``outcomes``: a board's columns, where each end of those
    workflows that is no status, which a record rests at in one (``states.resting_stops``: Accepted, in
    Released), comes after the status it rests in, so a card is where its page says it is (``board_key``). The one
    place that says it."""
    order = state_keys.type_states(hub, rt)
    # the cards a workflow with states of its own holds are in its states, told by their keys; the rest in their type's
    own: dict[str, dict] = {}   # workflow -> its states: the version in force's, then each one a card is still in
    theirs, left = [], []   # left: a state the type's own workflow has no longer, which a card is still in
    hub.prefetch_run_versions(cards)
    for r in cards:
        krt = hub.record_type(r.get("resourceType") or rt.id) or rt
        wid = (r.get("meta") or {}).get("workflow")
        now = hub._as_followed(krt, {"resourceType": krt.id, "meta": {"workflow": wid}}) if wid else krt
        flow = now is not krt and now.states_by and not state_keys.shares(hub, krt, now)
        held = hub.as_held(krt, r)
        st = schema.first(r, held.lifecycle["path"]) if held.states_by else None
        if flow:
            states = own.setdefault(wid, dict.fromkeys(now.states()))
            if st:
                states[st] = None
        else:
            theirs.append(r)
            if st and st not in state_keys.type_states(hub, krt):
                left.append(st)
    keys = [f"{wid}/{s}" for wid, states in sorted(own.items()) for s in states]
    keys = list(dict.fromkeys(left)) + keys
    if own and not theirs:  # no card is in the type's own states: they are no columns here
        return keys
    cards = theirs
    if not getattr(rt, "workflow", None):
        return order + keys
    lc = rt.lifecycle
    chosen = bool(rt.workflow.get("from"))
    by_flow: dict = {}  # each workflow the cards follow, with the type as its first card has it
    if chosen:
        for r in cards:
            trt = hub.type_for(rt, r)
            by_flow.setdefault((trt.workflow or {}).get("id"), trt)
    else:  # what a new card follows, and each other one a card goes on with (its type, or its kind, named it before)
        by_flow[rt.workflow["id"]] = rt
        for r in cards:
            wid, krt = (r.get("meta") or {}).get("workflow"), hub.record_type(r.get("resourceType") or rt.id) or rt
            if wid and wid not in by_flow and wid != (krt.workflow or {}).get("id"):
                by_flow[wid] = hub.type_for(krt, r)
    if chosen and scope is not None:  # the workflow the record they are of chooses, as a card of it would follow it
        srt = hub.record_type(scope.get("resourceType") or "")
        f = srt.field(schema.scope_of(rt)[1]) if srt else None
        pick = schema.first(scope, f["path"]) if f else None
        if isinstance(pick, str) and pick in (f.get("choices") or []):
            trt = hub.type_for(rt, {"meta": {"workflow": pick}})
            by_flow.setdefault((trt.workflow or {}).get("id"), trt)
    if not by_flow:
        by_flow[(rt.workflow or {}).get("id")] = rt  # no card: the type's own
    keep = {str(v) for v in (_value(r, lc["path"]) for r in cards) if v}
    keep |= {s for s in (lc.get("initial"), *(lc.get("starts") or [])) if s}  # where a new card starts
    walked = False
    rests: dict[str, list[str]] = {}  # status -> the outcomes a record rests at in it, in its workflow's order
    for trt in by_flow.values():
        wf = hub._own_workflow(trt)
        if wf is None:
            continue
        walked = True
        keep |= {st["id"] for st in wf.shape["states"]}
        keep |= {t["to"] for t in trt.lifecycle.get("transition") or [] if t.get("by") != "workflow"
                 and not t.get("abandon")}
        if outcomes:
            from .states import resting_stops
            for stop, status in resting_stops(wf.shape, trt.states()).items():
                if stop not in rests.setdefault(status, []):
                    rests[status].append(stop)
    if not walked:
        return order + keys
    return [x for s in order if s in keep for x in (s, *rests.get(s, ()))] + keys


def board_key(hub, member: dict, w: dict, rows: list, stops: dict | None = None):
    """What puts a record on a board of its type's states in its column: its state, or, when its own work is at a stop
    that is no state (Collecting items, while the batch is a Draft) or ended at an outcome that is none (``Hub.stops_of``:
    Accepted, while it stays Released), that stage, so the card is where its page and every list say it is. A board by any other field groups by the field as it is."""
    plain = _grouped(hub, member, w, w["group_by"], rows)
    rt = state_keys.viewed(hub, w["type"]) if w.get("source") == "records" and w.get("type") else None
    flows = state_keys.of(hub, member, rt) if rt else None
    if not (rt and rt.lifecycle and w["group_by"] in (rt.lifecycle["path"], rt.lifecycle.get("field"))):
        return plain
    stops = hub.stops_of(member, rows) if stops is None else stops  # worked out once for a board (``compute``)
    ended = {ref: s["at"] for ref, s in stops.items() if s["ended"]}
    waiting = {ref: s["at"] for ref, s in stops.items() if not s["ended"]}  # a stop it waits at, as the strip names it
    # a record being revised while a version of it is in use (a released document with a draft revision) is counted
    # where it is in use, as its page says it is: the revision in force, not the draft beside it
    in_force = hub.in_force_states(rows) if rt.lifecycle.get("in_use") else {}
    if not (ended or in_force or waiting):
        return plain

    def key(r):
        ref = f"{r.get('resourceType') or w['type']}/{r.get('id')}"
        at = ended.get(ref) or in_force.get(ref) or waiting.get(ref)
        return flows.key(r, at, w["type"]) if at else plain(r)
    return key


def list_states(hub, rt, member) -> list[str]:
    """The states a list of ``rt``'s records can show (the filter bar's status picker), in the lifecycle's order, and
    only ever states of the lifecycle: those of each workflow its records follow or will follow (``card_states``),
    never what a record happens to hold. That is the one its type names and each other one a record of it goes on with
    (its type named it before: ``records.workflow``, found by the ``(type, workflow)`` index, not by reading records).
    For a type whose workflow its scope record chooses (``workflow.from``) that is each workflow a record of the type
    follows and each one a scope record names (a project on the review workflow offers In review before it has an issue), the type's default for a record or scope record that names none; so an organization whose projects
    all use the simple workflow is never offered a state only another workflow has. A type with no workflow gives
    every state of its lifecycle. Only the types ``member`` may read are asked about: what a reader may not read
    says nothing in their picker."""
    order = state_keys.type_states(hub, rt)
    flows = state_keys.of(hub, member, rt)   # the states of workflows with their own that records the member sees are in
    dropped = flows.dropped()
    own = [k for k, *_ in flows.options() if "/" in k or k in dropped and k not in order]
    if not (getattr(rt, "workflow", None) and rt.lifecycle):
        return order + own
    db = getattr(hub.records, "db", None)  # a store that cannot be asked has the type's own workflow
    cards: list[dict] = []
    if db is not None and rt.workflow.get("from"):
        kin = [t for t in hub.family(rt.id) if hub.may_read(member, t)]
        if kin:
            match = {"$and": [{"type": {"$in": kin}}, hub.there_filter(member, kin)]}  # the workflows of the records they reach, not of all
            cards = [{"meta": {"workflow": w}} for w in db.records.distinct("workflow", match) if isinstance(w, str)]
            if db.records.aggregate([{"$match": {**match, "workflow": None}}, {"$limit": 1}, {"$project": {"_id": 1}}]):
                cards.append({"meta": {}})  # a record with none follows the type's default
        ref_name, choice = schema.scope_of(rt)
        for t in hub.workflow_scope_types(rt):
            srt = hub.record_type(t) if t != "*" else None
            f = srt.field(choice) if srt else None
            held = [x for x in hub.family(t) if hub.may_read(member, x)] if f else []
            if not held:
                continue
            # one pass over the scope type's records (a project count, not the records that follow them)
            for row in db.records.aggregate([{"$match": {"$and": [{"type": {"$in": held}}, hub.there_filter(member, held)]}},
                                             {"$group": {"_id": "$data." + f["path"]}}]):
                w = row["_id"]
                if w is None:
                    cards.append({"meta": {}})
                elif isinstance(w, str) and w in (f.get("choices") or []):
                    cards.append({"meta": {"workflow": w}})
    elif db is not None:
        for t in hub.family(rt.id):  # what the reader's records go on with, where one goes on with what its type named before
            krt = hub.record_type(t)
            if krt is not None and hub.may_read(member, t) and hub.carried_workflows(krt) - {(krt.workflow or {}).get("id")}:
                match = {"$and": [{"type": t}, hub.there_filter(member, [t])]}
                cards += [{"resourceType": t, "meta": {"workflow": w}} for w in db.records.distinct("workflow", match) if w]
    theirs = {w for by in flows.of.values() for w in by}
    reach = set(card_states(hub, rt, [c for c in cards if c["meta"].get("workflow") not in theirs]))
    for kind in hub.family(rt.id):  # a kind that walks a workflow of its own has its states too
        krt = hub.record_type(kind)
        if kind != rt.id and krt is not None and krt.workflow and krt.workflow.get("id") != rt.workflow.get("id") \
                and hub.may_read(member, kind):
            reach |= set(card_states(hub, krt, []))
    reach |= {s for wid, s in flows.left.get(rt.id, {}) if not wid}   # (those a workflow still shares with the type)
    return [s for s in order if s in reach] + own


def board_columns(spec: list[dict], groups: dict, counts: dict, reach: list[str] | None = None) -> list[dict]:
    """The columns of a board: ``{"label", "states", "wip", "rows", "n", "other"}``. Without ``spec`` one for each
    group, as ``groups`` gives them (label "": named by its state). With it, those the widget names, in its order,
    each holding the cards of its states (``n``: how many, as ``counts`` has them, which a limit on the cards shown
    does not cut), and a last "Other" for the cards in a state none names (a column of nothing is left out).
    ``reach``: the states the cards can be in or be moved to (``card_states``): a named column none of whose states
    is among them, with no card in it, is left out, as a column a board makes for itself would never be."""
    if not spec:
        return [{"label": "", "states": [k], "wip": None, "rows": rows, "n": counts.get(k, len(rows)), "other": False}
                for k, rows in groups.items()]
    if reach is not None:
        spec = [c for c in spec if c.get("mark") or any(s in reach or groups.get(s) or counts.get(s) for s in c["states"])] or spec
    cols = [{"label": c["label"], "states": c["states"],
             "wip": c["wip"] if isinstance(c.get("wip"), int) and not isinstance(c["wip"], bool) and c["wip"] > 0
             else None,
             "rows": [r for s in c["states"] for r in groups.get(s, [])],
             "n": sum(counts.get(s, len(groups.get(s, []))) for s in c["states"]), "other": False} for c in spec]
    named = {s for c in spec for s in c["states"]}
    rest = [k for k, rows in groups.items() if k not in named and (rows or counts.get(k))]
    if rest:
        cols.append({"label": "Other", "states": rest, "wip": None, "rows": [r for k in rest for r in groups[k]],
                     "n": sum(counts.get(k, len(groups[k])) for k in rest), "other": True})
    return cols


def _lanes_problems(w: dict, kind: str, where: str) -> list[str]:
    """What is wrong with a board's ``lanes`` as written: it is the path of a field as it is, other than the one
    that makes its columns (``catalog.check_view`` resolves it against the type)."""
    lanes = w.get("lanes")
    if lanes is None:
        return []
    if kind != "board":
        return [f"{where}: lanes is for a board: a row of columns for each value of a field"]
    if not isinstance(lanes, str) or not lanes.strip():
        return [f"{where}: lanes is the path of the field that makes a row of columns for each of its values"]
    if ":" in lanes:
        return [f"{where}: lanes: a board has a row for each value of a field as it is, not a date by "
                f"{lanes.partition(':')[2]}"]
    if lanes == w.get("group_by"):
        return [f"{where}: lanes: the rows and the columns are both {lanes!r}; choose another field for the rows"]
    return []


def _order_problems(w: dict, kind: str, src, where: str, problems: list[str]) -> tuple:
    """A widget's manual order and sections, as written: ``order = "rank"`` for a list or board of records,
    ``sections = "<field>"`` (or ``{ field = "<field>", where = "<condition>" }``: only the records that hold it
    become sections) and ``unsectioned = "<label>"`` for a list in that order (``catalog.check_view`` resolves the
    fields against the type). Returns (order, sections, sections_where, unsectioned), each None when not given or
    wrong; ``sections`` is the field's name either way."""
    order, sections, unsectioned = w.get("order"), w.get("sections"), w.get("unsectioned")
    sections_where = None
    if isinstance(sections, dict):
        extra = sorted(k for k in sections if k not in ("field", "where"))
        sections_where = sections.get("where")
        if extra:
            problems.append(f"{where}: sections has no key {extra[0]!r} (it has field and where)")
        if sections_where is not None and (not isinstance(sections_where, str) or not sections_where.strip()):
            problems.append(f"{where}: sections: where is a condition on the record a section is, e.g. "
                            f"\"where\": \"record.owner == of\"")
            sections_where = None
        elif sections_where is not None:
            try:
                expr.check(sections_where, reader=True)
                if any(p == "it" or p.startswith("it.") for p in expr.paths(sections_where)):
                    problems.append(f"{where}: sections: where: it is a row of a table, and a section is a record")
            except expr.ExprError as exc:
                problems.append(f"{where}: sections: where: {exc}")
        sections = sections.get("field")
    if order is not None and order != "rank":
        problems.append(f"{where}: order is \"rank\": the order people gave the records by dragging them")
        order = None
    elif order is not None and (kind not in ("list", "board") or src != "records"):
        problems.append(f"{where}: order is for a list or a board of records")
        order = None
    if order and w.get("sort"):
        problems.append(f"{where}: a widget in manual order (order) is not also sorted (sort): give one")
    if sections is not None and (not isinstance(sections, str) or not sections):
        problems.append(f"{where}: sections is the name of a reference field (a section for each record it points "
                        f"at), or {{ field = \"<field>\", where = \"<condition>\" }}")
        sections = None
    elif sections is not None and (kind != "list" or src != "records"):
        problems.append(f"{where}: sections is for a list of records")
        sections = None
    elif sections is not None and not order:
        problems.append(f"{where}: sections are for a list in manual order: say order = \"rank\" too")
    if unsectioned is not None and (not isinstance(unsectioned, str) or not unsectioned.strip()
                                    or len(unsectioned) > 60):
        problems.append(f"{where}: unsectioned is the words for the section of rows that point at none, "
                        f"e.g. \"Loose\" (at most 60 characters)")
        unsectioned = None
    elif unsectioned is not None and not sections:
        problems.append(f"{where}: unsectioned names the last section of a list split by sections: say sections too")
        unsectioned = None
    return order, sections, (sections_where.strip() if sections and sections_where else None), \
        unsectioned.strip() if unsectioned else None


MAX_QUICK = 8  # quick filters on one board


def _quick(raw, kind: str, where: str, problems: list[str]) -> list[dict]:
    """A board's quick filters (``[[widget.quick]]``): each a ``label`` and a ``where``, as written, checked as a
    widget's own ``where`` is (``catalog.check_view`` resolves its paths against the type)."""
    if raw is None:
        return []
    if kind != "board":
        problems.append(f"{where}: quick filters are for a board ([[widget.quick]] is the chips above it)")
        return []
    if not isinstance(raw, list) or not all(isinstance(q, dict) for q in raw):
        problems.append(f"{where}: quick is a list of tables, each with a label and a where ([[widget.quick]])")
        return []
    if len(raw) > MAX_QUICK:
        problems.append(f"{where}: a board has at most {MAX_QUICK} quick filters")
    out, seen = [], set()
    for i, q in enumerate(raw[:MAX_QUICK], 1):
        label, cond = q.get("label"), q.get("where")
        say = f"{where}: quick filter {i}"
        for k in q:
            if k not in ("label", "where"):
                problems.append(f"{say}: a quick filter has no key {k!r} (its keys: label, where)")
        if not isinstance(label, str) or not label.strip():
            problems.append(f"{say}: give it a label, the words on its chip")
        elif label.strip() in seen:
            problems.append(f"{say}: another quick filter is labelled {label.strip()!r}; each chip needs its own words")
        if not isinstance(cond, str) or not cond.strip():
            problems.append(f"{say}: give it a where, the condition it keeps as a widget's own where reads")
            continue
        try:
            expr.check(cond, reader=True, places=True)  # a chip is read for whoever looks at the board: it may say ``me``
            if any(p == "it" or p.startswith("it.") for p in expr.paths(cond)):
                problems.append(f"{say}: where: it is a row of a table, and a board counts no rows")
        except expr.ExprError as exc:
            problems.append(f"{say}: where: {exc}")
        if isinstance(label, str) and label.strip():
            seen.add(label.strip())
            out.append({"label": label.strip(), "where": cond.strip()})
    return out


def _timeline_problems(w: dict, kind: str, where: str) -> list[str]:
    """What is wrong with a timeline's ``start`` and ``end``, as written (``catalog.check_view`` resolves them against
    the type), and with those keys on any other kind."""
    out = []
    for k in ("start", "end"):
        if kind != "timeline":
            if w.get(k) is not None:
                out.append(f"{where}: {k} is for a timeline")
        elif not isinstance(w.get(k), str) or not w[k]:
            out.append(f"{where}: a timeline needs {k}: the date field its bars {'begin' if k == 'start' else 'end'} at")
    return out


def _numbers_problems(w: dict, kind: str, src, where: str) -> list[str]:
    """What is wrong with a widget's measure, x axis, series and buckets, as written (``catalog.check_view``
    resolves the paths against the type)."""
    from .views_query import parse_measure, parse_path
    out = []
    for k in ("measure", "x", "series", "group_by"):
        if w.get(k) is not None and not isinstance(w[k], str):
            out.append(f"{where}: {k} is a field's path, as text")
    if out:
        return out
    if w.get("measure"):
        if kind not in MEASURE_KINDS + ("history",):
            out.append(f"{where}: measure is for a number, a bar chart or a line chart (or a history chart)")
        elif src != "records":
            out.append(f"{where}: measure reads the fields of records (a sign-off, a work item or a run is counted)")
        else:
            try:
                fn, body = parse_measure(w["measure"])
                if kind == "history" and (fn != "sum" or len(views_query.measure_paths(body)) != 1):
                    out.append(f"{where}: measure: a history chart adds up one field: sum(weight)")
            except ValueError as exc:
                out.append(f"{where}: {exc}")
    if kind == "line":
        if not w.get("x"):
            out.append(f"{where}: a line chart needs x: a date or time by month, quarter or year, or by day or week (issued_on:month)")
        if w.get("group_by"):
            out.append(f"{where}: a line chart has no group_by: its x is the date, and series a line per value")
    else:
        for k in ("x", "series"):
            if w.get(k):
                out.append(f"{where}: {k} is for a line chart")
    for k in ("x", "series", "group_by"):
        if not w.get(k) or (k in ("x", "series") and kind != "line"):
            continue
        try:
            _, bucket = parse_path(w[k])
        except ValueError as exc:
            out.append(f"{where}: {k}: {exc}")
            continue
        if k == "x" and not bucket:
            out.append(f"{where}: x is a date or time by month, quarter or year, or by day or week ({w[k]}:month)")
        if k == "series" and bucket:
            out.append(f"{where}: series is a line per value: a date by {bucket} is the x axis")
        if k == "group_by" and bucket and kind == "history":
            out.append(f"{where}: group_by: a history chart groups by a field's value; a date by {bucket} is not one")
        elif k == "group_by" and bucket and (kind in ("board", "timeline") or src not in ("records", "signatures")):
            out.append(f"{where}: group_by: {schema.a_an('timeline' if kind == 'timeline' else 'board')} groups by a field as it is; a date by {bucket} is for a number, "
                       f"a bar chart or a line chart of records or sign-offs")
    return out


def parse(source: str, catalog=None) -> View:
    try:
        doc = remarks.loads(source)
    except remarks.TextError as exc:
        raise DefinitionError([f"The view is {exc}"]) from None
    problems = []
    vid = str(doc.get("id", ""))
    if not ID.fullmatch(vid) or vid in RESERVED:
        problems.append("id: give the view an id of lower-case letters, digits and dashes (not 'new')")
    if not doc.get("title"):
        problems.append("title: give the view a title")
    widgets = []
    for i, w in enumerate(doc.get("widget", []) or []):
        one, wrong = widget(w, i)
        problems += wrong
        if one:
            widgets.append(one)
    if not widgets:
        problems.append("widget: a view needs at least one widget")
    of, period, lead = doc.get("of"), doc.get("period", False), doc.get("lead", False)
    if of is not None and (not isinstance(of, str) or not of):
        problems.append('of: the record type the view is of, as text ("of": "Binder"): it opens on one of them')
        of = None
    if not isinstance(period, bool):
        problems.append("period: true or false: whether the view asks for a period (from, through)")
        period = False
    if not isinstance(lead, bool):
        problems.append("lead: true or false: whether the record's page opens on this view")
        lead = False
    elif lead and not doc.get("of"):
        problems.append("lead: a view that leads is of one record (\"of\": \"<type>\"): it is the first tab of that "
                        "record's page")
        lead = False
    if of and doc.get("nav") is True:
        problems.append("nav: a view of one record opens on that record's page (leave nav out)")
    problems += _scope_problems(widgets, of, period)
    default_for = doc.get("default_for", [])
    default_for = [default_for] if isinstance(default_for, str) else default_for
    if not isinstance(default_for, list) or not all(isinstance(t, str) and t for t in default_for):
        problems.append('default_for: the record type this view is the default view of ("default_for": "Binder"), or a list')
        default_for = []
    v = View(id=vid, title=str(doc.get("title", "")), summary=str(doc.get("summary", "")).strip(),
             nav=bool(doc.get("nav", not of)), roles=list(doc.get("roles", []) or []), widgets=widgets, source=source,
             of=of or None, period=period, lead=lead, default_for=default_for)
    if catalog is not None:
        try:
            problems += [p for p in catalog.check_view(v) if p not in problems]
        except Exception:  # noqa: BLE001
            pass
    if problems:
        raise DefinitionError(problems)
    return v


def _scope_problems(widgets: list[dict], of: str | None, period: bool) -> list[str]:
    """What is wrong with a view's widgets for what it is of and over: a view of one record shows records and
    sign-offs, and a condition reads ``of`` and ``period`` only in a view that has them."""
    out = []
    for i, w in enumerate(widgets):
        where = f"widget {w['title'] or i + 1}"
        if of and w["source"] == "action":
            out.append(f"{where}: a list that an action gives is for a view of no record: on a record's page, put it on the record's screen")
        if of and w["source"] in ("items", "runs"):
            out.append(f"{where}: a view of one {of} shows records and sign-offs about it, not work items or runs")
        try:
            read = [p for c in [w.get("where"), *[q["where"] for q in w.get("quick") or []]] if c
                    for p in expr.paths(c)]
        except expr.ExprError:
            continue  # said already
        if w["kind"] == "history" and not of:
            from .views_history import reads_of
            if reads_of(w):
                out.append(f"{where}: window: of.<field> is a date of the record a view is of, and this view is of "
                           f"none (say of = the type)")
        try:
            sec = [p for p in expr.paths(w["sections_where"])] if w.get("sections_where") else []
        except expr.ExprError:
            sec = []
        if any(p.startswith("me.") for p in sec):
            out.append(f"{where}: sections: where: me is the member looking at the view, as their id: it has no "
                       f"fields")
        if any(p.split(".")[0] == "of" for p in sec) and not of:
            out.append(f"{where}: sections: where: of is the record a view is of, and this view is of none (say "
                       f"of = the type)")
        if any(p.split(".")[0] == "period" for p in sec) and not period:
            out.append(f"{where}: sections: where: period is the view's period, and this view has none (say "
                       f"\"period\": true)")
        roots = {p.split(".")[0] for p in read}
        if any(p.startswith("me.") for p in read):
            out.append(f"{where}: where: me is the member looking at the view, as their id (record.assignee == me): "
                       f"it has no fields")
        if w.get("via") and not of:
            out.append(f"{where}: via: this view is of no record, and via names the field that points at the one it "
                       f"is of (say of = the type)")
        if "of" in roots and not of:
            out.append(f"{where}: where: of is the record a view is of, and this view is of none (say of = the type)")
        if "period" in roots and not period:
            out.append(f"{where}: where: period is the view's period, and this view has none (say period = true)")
        elif "period" in roots and any(p not in {f"period.{k}" for k in PERIOD_KEYS}
                                       for p in read if p.split(".")[0] == "period"):
            out.append(f"{where}: where: a period is read as period.from, period.through or period.before")
    return out


def placed(widgets: list[dict]) -> list[dict]:
    """Each widget's place on the grid: its own, else the next free spot below the placed ones, side by side while
    they fit a row, in their kind's usual size."""
    bottom = max([g["y"] + g["h"] for g in (w.get("grid") for w in widgets) if g] or [0])
    out, x, y, row_h = [], 0, bottom, 0
    for w in widgets:
        if w.get("grid"):
            out.append(dict(w["grid"]))
            continue
        gw, gh = KINDS.get(w.get("kind", "table"), KINDS["table"])["size"]
        if x + gw > COLUMNS:
            x, y, row_h = 0, y + row_h, 0
        out.append({"x": x, "y": y, "w": gw, "h": gh})
        x, row_h = x + gw, max(row_h, gh)
    return out


# ============================================================================================ the editor's document
TOP = ("id", "title", "summary", "of", "period", "lead", "nav", "roles", "default_for")
WIDGET_KEYS = ("kind", "title", "source", "type", "via", "workflow", "role", "status", "where", "rows", "measure", "x",
               "series", "columns", "group_by", "lanes", "stack", "days", "window", "kept", "guide", "sort", "descending", "limit",
               "links", "grid", "column", "order", "sections", "unsectioned", "quick", "start", "end", "date", "add", "empty",
               "progress", "every_kind", "edit", "picture", "version", "query", "action", "of")
def _prefix(source: str | None) -> str:
    return "row." if source in ("items", "runs", "signatures") else "record."


def doc_of(source: str) -> dict:
    """The editor's document from a view's text (the organization's own part): its keys as written, each widget's
    filter as pickers when its condition is one they can show. Invalid text raises DefinitionError."""
    try:
        doc = remarks.raw(schema.own_text(source)) if source.strip() else {}
    except remarks.TextError as exc:
        raise DefinitionError([f"The view is {exc}"]) from None
    doc.pop(remarks.SCHEMA, None)
    out = {k: doc[k] for k in doc if k != "widget"}
    widgets = []
    for w in doc.get("widget", []) or []:
        if not isinstance(w, dict):
            continue
        w = dict(w)
        if isinstance(w.get("status"), str):
            w["status"] = [w["status"]]
        cols = []
        for c in w.get("columns", []) or []:
            cols.append({"path": c} if isinstance(c, str) else dict(c) if isinstance(c, dict) else c)
        if "columns" in w:
            w["columns"] = cols
        if w.get("where"):
            parts = where_parts(str(w["where"]), w.get("source", "records"), bool(w.get("rows")))
            if parts:
                w["filter"] = parts
        widgets.append(w)
    out["widget"] = widgets
    return out


def to_text(doc: dict) -> str:
    """The view's text (JSON, the one layout of ``remarks.dumps``) from the editor's document. A widget's ``filter``
    (pickers) is written as its ``where``; defaults are left out, so a view read and written back reads the same. A
    ``remark`` on the view or on a widget is kept, first in its table."""
    out: dict = {}
    if isinstance(doc.get("remark"), str) and doc["remark"]:
        out["remark"] = doc["remark"]
    for k in TOP:
        v = doc.get(k)
        if k == "nav":
            if v is False and not doc.get("of"):
                out["nav"] = False
        elif k in ("period", "lead"):
            if v is True:
                out[k] = True
        elif k == "roles":
            if v:
                out["roles"] = list(v)
        elif v not in (None, ""):
            out[k] = v
    for k, v in doc.items():
        if k not in TOP and k not in ("widget", "remark") and v is not None:
            out[k] = v
    widgets = []
    for w in doc.get("widget", []) or []:
        w = dict(w)
        if "filter" in w:
            f = w.pop("filter")
            w["where"] = where_of(f, w.get("source", "records")) if f else ""
        kind = w.get("kind", "table")
        one: dict = {}
        if isinstance(w.get("remark"), str) and w["remark"]:
            one["remark"] = w["remark"]
        for k in WIDGET_KEYS + tuple(x for x in w if x not in WIDGET_KEYS and x != "remark"):
            v = w.get(k)
            if v is None or v == "" or v == [] or (k in ("descending", "stack", "guide", "every_kind", "edit") and not v):
                continue
            if kind == "picture" and k in WIDGET_KEYS and k not in ("kind", "title", "grid", "picture", "version"):
                continue
            if k == "source" and (v == "records" or v == "action" or kind == "links"):
                continue
            if kind == "links" and k in ("type", "workflow", "role", "status", "where", "rows", "measure", "x",
                                         "series", "columns", "group_by", "lanes", "sort", "descending", "limit", "quick", "start", "end", "date",
                                         "edit"):
                continue
            if k == "columns":  # a column with no label of its own is just its path
                v = [c["path"] if isinstance(c, dict) and set(c) == {"path"} or
                     isinstance(c, dict) and set(c) == {"path", "label"} and not c["label"] else c for c in v]
            if k == "grid" and isinstance(v, dict):
                v = {g: v[g] for g in ("x", "y", "w", "h") if g in v}
            one[k] = v
        widgets.append(one)
    if widgets:
        out["widget"] = widgets
    return remarks.dumps(_plain(out))


def _plain(v):
    """The data with a ``Decimal`` as the number it reads as (JSON has no other), any other value as its text."""
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if isinstance(v, decimals.Decimal):
        return float(v) if "." in decimals.text(v) else int(v)
    return v


# ============================================================================================ filters as pickers
def _lit(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, decimals.Decimal):  # a number written with a point reads back as one (1.50 is 1.50)
        return decimals.text(v)
    s = str(v)
    if "'" not in s:
        return f"'{s}'"
    if '"' not in s:
        return f'"{s}"'
    raise DefinitionError([f"a filter value cannot hold both kinds of quote: {s}"])


SHIFT = re.compile(r"([+-])\s*(\d{1,4})\s*([dwmy])")
PATH = re.compile(r"[A-Za-z_][A-Za-z0-9_\-]*(\.[A-Za-z0-9_\-]+)*")


def where_of(f: dict, source: str | None = "records") -> str:
    """The condition a filter of pickers stands for: ``record.status == 'final' and record.due <= today + 7d``."""
    pre, parts = _prefix(source), []
    for r in (f or {}).get("rules") or []:
        path, op = str(r.get("path") or ""), r.get("op", "==")
        if not path:
            continue
        if path == expr.WORK and op == "==" and r.get("value") in ("open", "finished", expr.IN_FORCE):
            parts.append(f"{pre[:-1]} is {r['value']}")
            continue
        if not PATH.fullmatch(path) or op not in OPS:
            raise DefinitionError([f"a filter cannot use {path!r} {op!r}"])
        left = path if pre == "record." and path.startswith("row.") else pre + path   # (a table row's column)
        if op == "empty":
            parts.append(f"{left} == null")
            continue
        if op == "set":
            parts.append(f"{left} != null")
            continue
        if r.get("me") and op in ("==", "!="):  # the member reading the view, not the text 'me'
            right = "me"
        elif r.get("of") and op in ("==", "!=", "under"):  # the record the view is of, not the text 'of'
            right = "of"
        elif "today" in r:
            shift = str(r.get("today") or "").replace(" ", "")
            m = SHIFT.fullmatch(shift)
            if shift and not m:
                raise DefinitionError([f"a filter's date is today, or today moved by days, weeks, months or years "
                                       f"(+7d, -2w): not {shift!r}"])
            right = "today" + (f" {m.group(1)} {m.group(2)}{m.group(3)}" if m else "")
        elif op in ("in", "not in"):
            vals = r.get("value")
            vals = vals if isinstance(vals, list) else [x.strip() for x in str(vals or "").split(",") if x.strip()]
            right = "[" + ", ".join(_lit(x) for x in vals) + "]"
        else:
            right = _lit(r.get("value"))
        if op == "not in":
            parts.append(f"not {left} in {right}")
        else:
            parts.append(f"{left} {op} {right}")
    join = " or " if (f or {}).get("match") == "any" else " and "
    return join.join(parts)


def _rule(node, pre: str, rows: bool = False) -> dict | None:
    neg = False
    if node[0] == "not":
        neg, node = True, node[1]
        if node[0] != "cmp" or node[1] != "in":
            return None
    if node[0] != "cmp" or node[2][0] != "path" or not (node[2][1].startswith(pre)
                                                        or rows and node[2][1].startswith("row.")):
        return None
    op, path, right = node[1], node[2][1] if rows and node[2][1].startswith("row.") else node[2][1][len(pre):], node[3]
    if path == expr.FORCE:   # picked as the open and the finished are, from the one list
        path = expr.WORK
    if right == ("path", "me") and op in ("==", "!="):  # the reader's own: it is written back as ``me``
        return {"path": path, "op": op, "me": True}
    if right == ("path", "of") and op in ("==", "!=", "under"):
        return {"path": path, "op": op, "of": True}
    if right[0] == "lit":
        if right[1] is None and op in ("==", "!="):
            return {"path": path, "op": "empty" if op == "==" else "set"}
        if op == "in":
            return None
        return {"path": path, "op": op, "value": right[1]}
    if right[0] == "list" and op == "in" and all(x[0] == "lit" and x[1] is not None for x in right[1]):
        return {"path": path, "op": "not in" if neg else "in", "value": [x[1] for x in right[1]]}
    if op == "in":
        return None
    shift = ""
    if right[0] == "shift" and right[1] == ("path", "today"):
        shift = f"{right[2]}{right[3]}{right[4]}"
    elif right != ("path", "today"):
        return None
    return {"path": path, "op": op, "today": shift}


def where_parts(where: str, source: str | None = "records", rows: bool = False) -> dict | None:
    """A condition as a filter of pickers, when it is one: comparisons of a field with a value (or with today,
    moved or not) joined all by ``and`` or all by ``or``. None for anything else. ``rows``: the widget is over a table's
    rows, so ``row.<column>`` is a column of one."""
    try:
        node = expr.Parser(where).parse()
    except expr.ExprError:
        return None
    pre = _prefix(source)
    match = "any" if node[0] == "or" else "all"
    leaves: list = []

    def walk(n):
        if n[0] in ("and", "or"):
            if n[0] != ("or" if match == "any" else "and"):
                raise ValueError
            walk(n[1])
            walk(n[2])
        else:
            leaves.append(n)
    try:
        walk(node)
    except ValueError:
        return None
    rules = [_rule(n, pre, rows) for n in leaves]
    if any(r is None for r in rules):
        return None
    out = {"match": match, "rules": rules}
    try:  # only what writes back meaning the same
        if expr.Parser(where_of(out, source)).parse() != node:
            return None
    except (DefinitionError, expr.ExprError):
        return None
    return out


def _value(row: dict, path: str):
    v = schema.first(row, path) if "." in path or path in row else None
    if isinstance(v, dict):
        v = v.get("text") or v.get("display") or v.get("reference") or v.get("value")
    if isinstance(v, list):
        v = ", ".join(str(x.get("text") if isinstance(x, dict) else x) for x in v)
    return v


def ref_words(hub, member: dict, raw, reach=None):
    """A reference in a cell: a member by name; a record by its key and title (REQ-3 Weighs under 120 g) when the
    member may open it (``views_access.may_open``; ``reach``: theirs, when the caller has it), else "Not shown"; one that
    is gone as it is."""
    ref = schema.ref_of(raw)
    if not ref or "/" not in ref:
        return raw
    t, _, rid = ref.partition("/")
    if t in hub.member_types():
        try:
            return hub.member(rid)["name"]
        except Exception:  # noqa: BLE001 - gone: its reference
            return ref
    if not views_access.may_open(hub, member, ref, reach):
        return views_access.NOT_SHOWN
    rec = hub.records.read(t, rid) if hub.record_type(t) else None
    return hub.labelled(rec, short=True) if rec else ref


def _words_value(hub, member: dict, rtype: str | None, every_kind: bool = False, people=None):
    """A records widget's cell: a reference by its record's key and title (when the member may read it), a member by
    name, a choice or state in words, each of a list so; any other value as ``_value`` gives it. A widget that lists
    every kind of a tree (``every_kind``) reads each row as its own kind: a batch's status in the batch's words. ``people``: what
    reads the members' records, when the caller has read some."""
    if every_kind and rtype:
        own: dict = {}

        def of_kind(row: dict, path: str):
            t = row.get("resourceType") or rtype
            if t not in own:
                own[t] = _words_value(hub, member, t, people=people)
            return own[t](row, path)
        return of_kind
    rt = state_keys.viewed(hub, rtype) if rtype else None
    reach = hub.reach(member)
    cells = {c["path"]: c for c in rt.cells()} if rt else {}
    people = people or person_paths.People(hub, member)

    def one(f: dict, v, own: bool = True):
        """One value of ``f`` in words (``own``: a field of the record itself, not of a person it names)."""
        if v in (None, ""):
            return v
        if f["type"] == "choice":  # a code in words (AMB: "In office")
            if own and rt.lifecycle and f["path"] == rt.lifecycle["path"] and hasattr(rt, "state_label"):
                return rt.state_label(v)  # a state in the lifecycle's words
            words = schema.choice_words(f, v)  # a code without a label as words: new-concern -> New concern
            return schema.state_words(words) if words == str(v) and re.fullmatch(r"[a-z][a-z0-9_-]*", words) else words
        if f["type"] == "member":
            mid = str(v).removeprefix("member:")
            try:
                return hub.member(mid)["name"]
            except Exception:  # noqa: BLE001 - gone: its id
                return mid
        if f["type"] == "reference":
            return ref_words(hub, member, v, reach)
        if f.get("people") and isinstance(v, str):  # a role or a member, by name
            kind, words = hub.named_by(v)
            return f"{words} (group)" if kind == "role" else words
        return v

    flows = state_keys.of(hub, member, rt) if rt else None
    said = flows.words() if flows else {}

    def value(row: dict, path: str):
        if (c := cells.get(path)) and views_rows.LINE in row:   # a column of the row that a line is (``views_rows``)
            line = row[views_rows.LINE]
            return one(c, schema.first(line, c["name"]) if c["type"] == "reference" or c.get("people")
                       else _value(line, c["name"]), own=False)
        f = rt.field(path) if rt else None
        if f is not None and flows and f["path"] == flows.path(rt):   # a state in its workflow's words, told apart where two share them
            got = _value(row, f["path"])
            if (key := flows.key(row, got, rtype)) in said:
                return said[key]
        if f is None and rt:
            f = next((g for g in rt.fields if g["path"] == path), None)
        if f is None and rt and person_paths.reaches(rt, path):  # whom it names, and what is known of them
            try:
                last = person_paths.steps(hub, rt, path, apart=True)[-1]
                return one(last, people.value(rt, row, path), own=False)
            except ValueError:   # a field of a member since removed
                return None
        if f is None:
            if path == "title" and rt and row.get("resourceType") in (None, rt.id):  # how the record is named
                return hub.title(row)
            ref = views_access.pointed_at(rt, row, path) if rt else None  # what is kept beside a reference (its display)
            return _value(row, path) if not ref or views_access.may_open(hub, member, ref, reach) else views_access.NOT_SHOWN
        # a list: each of its values as its item's field says (``requirements`` of ``requirements.*``, or a list field)
        item = f if f.get("list") or f.get("people") else next((g for g in rt.fields
                                                                 if g["path"] == f["path"] + ".*"), None)
        raw = schema.first(row, f["path"])
        if item is not None and isinstance(raw, list):
            each = [one(item, x) for x in raw]
            return ", ".join(str(x) for x in views_access.once(each) if x not in (None, "")) or None
        if f["type"] not in ("reference", "member", "choice") and not f.get("people"):
            return _value(row, f["path"])
        return one(f, _value(row, f["path"]) if f["type"] == "choice" else raw)
    return value


def _stopped_value(hub, value, stops: dict, held: dict, rtype: str):
    """``value`` (a board's cell) reading where a card is when its own work is at a stop its status has no value for, or
    ended at an outcome that is none (``Hub.stops_of``), wherever its status is asked for: the status, then the stop
    (``Hub.stop_words``), as the record's page says it. A card being revised while a version of it is in use (``held``)
    is where it is in use, unless its work ended at an outcome, as the board's columns say."""
    def stopped(row: dict, path: str):
        ref = f"{row.get('resourceType') or rtype}/{row.get('id')}"
        s = stops.get(ref)
        if s and (s["ended"] or ref not in held):
            rt = hub.type_for(hub.record_type(row.get("resourceType") or rtype), row)
            if rt is not None and rt.lifecycle and path in (rt.lifecycle["path"], rt.lifecycle.get("field")):
                return hub.stop_words(rt, s)
        return value(row, path)
    return stopped


def _in_force_value(hub, value, held: dict[str, str], rtype: str, faces: dict | None = None, member: dict | None = None):
    """``value`` (a records widget's cell) reading the state a record is in force in (``Hub.in_force_states``: ``held``,
    by ref) wherever its status is asked for, and as it stands for every other field. ``faces`` (a board's cards,
    ``Hub.in_force_rows``): a card in the column of the revision in force reads that revision's values (its number, its
    title), as the member may read them, not the draft's beside it."""
    def in_force(row: dict, path: str):
        ref = f"{row.get('resourceType') or rtype}/{row.get('id')}"
        st = held.get(ref)
        rt = hub.record_type(row.get("resourceType") or rtype) if st else None
        if st and faces and faces.get(ref):
            from . import visibility
            row = visibility.redact(hub, member, {**faces[ref]["data"], "meta": row.get("meta")})
        if st and rt is not None and rt.lifecycle and path in (rt.lifecycle["path"], rt.lifecycle.get("field")):
            row = schema.put(row, rt.lifecycle["path"], st)
        return value(row, path)
    return in_force


SIGNED_LIMIT = 5000  # the newest sign-offs a widget reads


def signature_rows(hub, member: dict, w: dict, ctx: dict | None = None) -> tuple[list[dict], str | None, dict]:
    """The sign-offs a member may see, newest first: a person's signature on a record (``record.signed``), or on a
    decision about one (a gate's or a hold's), of a type they read (``type``: of that type). A record withheld from
    them at its subject's request is not shown, and the note says how many were not. In a view of one record
    (``ctx``, from ``context``), only those on records about it. Returns the rows, the note and the records they
    name, as the member may see them (by reference)."""
    from .visibility import withheld
    if w.get("type"):
        if not hub.may_read(member, w["type"]):
            return [], f"needs access to {hub.class_of(w['type'])} records", {}
        types = set(hub.readable_family(member, w["type"]))
    else:
        types = {t for t in hub.record_types() if hub.may_read(member, t)}
    flt = {"$or": [{"action": "record.signed"},
                   {"action": {"$in": ["gate.decided", "hold.decided"]}, "data.signed.record": {"$exists": True}}]}
    events = hub.db.events.find(flt, sort=[("seq", -1)], limit=SIGNED_LIMIT)
    today = hub.engine.now().date().isoformat()
    rows, recs, people, hidden = [], {}, {}, 0
    about, of = set((ctx or {}).get("about") or ()), {}
    for e in events:
        d = e.get("data") or {}
        sg = d.get("signed") or {}
        ref = sg.get("record")
        if not isinstance(ref, str) or "/" not in ref or not e.get("signature"):  # an agent's decision is no signature
            continue
        t, rid = ref.split("/", 1)
        if t not in types:
            continue
        if e["actor"] not in people:
            people[e["actor"]] = hub.db.members.get(e["actor"])
        who = people[e["actor"]]
        if not who or who.get("kind") != "person":
            continue
        if ref not in recs:
            raw = hub.records.read(t, rid)
            recs[ref] = hub.face_of(member, raw) if raw else None
            of[ref] = hub.subject_of(raw) if raw and about else None
        if about and of[ref] not in about:
            continue
        rec = recs[ref]
        gone = withheld(rec)
        if gone and gone.get("scope"):  # out of their reach: not listed, not counted, not said
            continue
        if gone and gone.get("whole"):
            hidden += 1
            continue
        row = {"id": e["seq"], "seq": e["seq"], "at": e["at"], "by": e["actor"], "name": who.get("name") or e["actor"],
               "meaning": sg.get("meaning"), "record": ref, "type": t,
               "title": hub.short_title(rec) if rec else ref, "version": sg.get("version"),
               "comment": d.get("comment", "")}
        if w.get("where") and not expr.holds(w["where"], {"row": row, "today": today, **scope(ctx)}):
            continue
        rows.append(row)
    notes = []
    if hidden:
        notes.append(f"{hidden} on records withheld from you at their subject's request")
    if len(events) >= SIGNED_LIMIT:
        notes.append(f"only the newest {SIGNED_LIMIT} sign-offs are read")
    return rows, "; ".join(notes) or None, {k: v for k, v in recs.items() if v}


ITEM_MEMBERS = ("held_by", "claimed_by", "assignee", "done_by")   # an item's fields that name a member
ITEM_TIMES = ("created_at", "due_at", "claimed_at", "done_at")      # and that are instants


def _item_value(hub, member: dict):
    """A work item's cell: who holds it (``held_by``, as every page says it: who took it, else whom it was given to,
    else "anyone in" its role) and any other member by name, the record it is about (``record``) by its key and
    title when the member may open it (else "Not shown"), a time in the organization's zone; anything else as
    ``_value`` gives it."""
    from . import clock
    try:
        zone = hub.engine.zone()
    except Exception:  # noqa: BLE001 - a zone this machine cannot read: the time as it is stored
        zone = None
    names: dict = {}
    reach = hub.reach(member)

    def name(mid: str) -> str:
        if mid not in names:
            try:
                names[mid] = hub.member(mid)["name"]
            except Exception:  # noqa: BLE001 - gone: its id
                names[mid] = mid
        return names[mid]

    def value(row: dict, path: str):
        if path in ITEM_MEMBERS:
            if row.get(path):
                return name(str(row[path]).removeprefix("member:"))
            if path == "held_by" and row.get("role") and row.get("status") not in ("done", "cancelled"):
                try:
                    return f"anyone in {hub.role(row['role']).get('name') or row['role']}"
                except Exception:  # noqa: BLE001 - a role since removed
                    return f"anyone in {row['role']}"
            return None
        if path == "record":
            ref = row.get("record") or ""
            if "/" not in ref:
                return None
            t, _, rid = ref.partition("/")
            rt = hub.record_type(t)
            if rt is None:
                return ref
            if not views_access.may_open(hub, member, ref, reach):
                return views_access.NOT_SHOWN
            try:
                rec = hub.records.read(t, rid)
            except Exception:  # noqa: BLE001 - since deleted
                rec = None
            if not rec:
                return rt.label
            return hub.labelled(rec, short=True)  # by its key and title, as a reference in a records widget is
        if path in ITEM_TIMES:
            v = row.get(path)
            return clock.shown(v, zone) if v and zone else v
        return _value(row, path)
    return value


def _run_value(hub, member: dict, rows: list[dict]):
    """A run's cell: as ``_value`` gives it, its record only when the member may open it."""
    named = views_access.group_of(hub, member, {"source": "runs"}, "record", rows, lambda r: _value(r, "record"))
    return lambda row, path: named(row) if path == "record" else _value(row, path)


def _signature_value(hub):
    """A sign-off's cell: who signed by name, the record by its title, its type in words, current as Yes or No."""
    def value(row: dict, path: str):
        if path == "by":
            return row.get("name") or row.get("by")
        if path == "record":
            return row.get("title") or row.get("record")
        if path == "type":
            rt = hub.record_type(row.get("type") or "")
            return rt.label if rt else row.get("type")
        if path == "current":  # not current: which version it was given on and what changed after it
            v = row.get("current")
            since = row.get("covers") or ""
            return None if v is None else "Yes" if v else f"No: {since[:1].lower()}{since[1:]}" if since else "No"
        return _value(row, path)
    return value


def kinds_base(hub, rtype: str) -> str:
    """What a widget that lists every kind of its type's tree (``every_kind``) searches: the core base the type's tree
    is made of (Page), whose search takes in only the kinds the member may read; the type itself when it has none."""
    rt = hub.record_type(rtype)
    base = schema.tree_base(rt) if rt is not None else None
    return base.id if base is not None else rtype


def walks(hub, ref: str | None, wid: str, tid: str) -> bool:
    """Whether the workflow ``wid`` is the one that the record ``ref``, of the type ``tid`` or one under it, follows: the work on where the
    record stands, whichever workflow its space gave it, and not other work about it. Never one a pattern package holds: it is not among
    the records in use."""
    kind, _, rid = (ref or "").partition("/")
    rt = hub.record_type(kind)
    rec = hub.records.read(kind, rid) if rt is not None and hub.is_a(kind, tid) else None
    return rec is not None and (hub.type_for(rt, rec).workflow or {}).get("id") == wid and bool(hub.without_patterns([rec]))


def rows_for(hub, member: dict, w: dict, ctx: dict | None = None, seen=None, left: set | None = None) -> tuple[list[dict], str | None]:
    """The widget's rows for this member, and a note when some were not shown (``views_query.NoPlace``: it asks what is under a
    place they don't have). In a view of one record (``ctx``,
    from ``context``): records about it. ``seen``: what they see of it (``views_access.seen_by``), when the caller has it.
    ``left``: as ``views_access.open_rows`` has it."""
    note = None
    if w["source"] == "signatures":
        rows, note, _ = signature_rows(hub, member, w, ctx)
        return rows, note
    if w["source"] == "records":
        seen = seen or views_access.seen_by(hub, member, w, ctx)
        if seen.note:
            return [], seen.note
        aside = hub.asks_for_gone(hub.record_type(w["type"]), w["where"])   # what is put aside is in no view but one that asks for it
        if views_query.subtree_via(hub, w):  # a tree by its own tree field: all that is below the one it is of
            rows, note = views_query.subtree_rows(hub, member, w, ctx)
        elif w.get("via"):  # the records whose field names the one the view is of
            rows, note = views_query.via_rows(hub, member, w, ctx, seen)
        elif (ctx or {}).get("about") and not w.get("under_of"):  # its subject named by its own type or one above it: each a search
            rows = [r for ref in ctx["about"] for r in hub.search_records(member, w["type"], limit=None, subject=ref, aside=aside)]
        elif w.get("every_kind"):  # every kind of page in its tree that the member may read, not the type's own alone
            rows = hub.search_records(member, kinds_base(hub, w["type"]), limit=None, aside=aside)
        else:
            rows = hub.search_records(member, w["type"], limit=None, aside=aside)  # a filter sees only what the member sees
        rows = hub.without_patterns(rows)  # what a pattern package holds is its own: not among the records in use
        rows = views_access.open_rows(hub, member, rows, left)
        today = hub.engine.now().date().isoformat()
        rt = state_keys.viewed(hub, w["type"])
        table = views_rows.table(hub, w) if w["kind"] in views_rows.LISTS else None
        if table:   # a line for each row, so the condition, the order and the number are the lines'
            rows.sort(key=lambda r: schema.record_date(rt, r), reverse=True)
            rows = views_rows.lines(hub, member, table, rows, [c["path"] for c in w["columns"]], left)
        if w["where"]:  # a reference compared with a key or a title (``owner == 'ENX-12'``) matches the record it names
            node = expr.Parser(w["where"]).parse()
            node = views_query.reference_words(hub, member, rt, node, scope(ctx)) if rt else node
            work = Finished(hub, member, {r["resourceType"]: 1 for r in rows if r.get("resourceType")}) if expr.asks_work(node) else None
            people = person_paths.People(hub, member)
            through = [p.partition(".")[2] for p in expr.paths(w["where"]) if p.partition(".")[0] in ("record", "row")]
            through = [p for p in through if rt and person_paths.reaches(rt, p)]
            people.ahead(rt, rows, through)

            flows = state_keys.of(hub, member, rt) if rt else None

            def held(r: dict) -> dict:
                if flows and (wid := flows.flow(r, rt.id)) and (st := schema.first(r, flows.path(rt))):
                    r = schema.put(r, flows.path(rt), f"{wid}/{st}")
                r = {**r, **work.said(r)} if work else r
                r = people.reading(r, rt) if through else r
                return {"record": r, "row": r, "today": today, **scope(ctx),
                        **({"it": r[views_rows.LINE]} if table else {})}
            rows = [r for r in rows if expr.evaluate(node, held(r))]
        if table:
            return views_rows.framed(hub, member, table, rows), note
        rows.sort(key=lambda r: schema.record_date(rt, r), reverse=True)
        if acting.reads_as_model(member):  # an agent is given a kept-outside page's text framed, in a list as on the page
            from . import keep
            rows = keep.framed_all(hub, member, rows)
        return rows, note
    if w["source"] == "items":
        from .engine import handed_at
        from .visibility import Viewer, kept_by_reach, of_kind_unread
        statuses = w["status"] or ["open", "claimed"]
        rows, viewer, hidden = [], Viewer(hub, member), 0
        reach = viewer.reach()
        # work, not what someone was told about it (a reassignment, an escalation): a notice is listed only by a
        # widget that asks for notices by name (its where reads row.kind)
        kinds = {"kind": {"$ne": "notice"}} if "row.kind" not in (expr.paths(w["where"]) if w["where"] else []) \
            else {}
        found = hub.db.items.find({"status": {"$in": list(statuses)}, **kinds}, sort=[("created_at", -1), ("n", -1)],
                                  limit=1000, fields=["id", "run_id"])
        # each item, run and record these name, and what is asked of their Notes: one read each, not one a row
        hub.engine.notes_ahead([x for x in hub.db.items.prefetch(r["id"] for r in found) or () if x])
        hub.db.runs.prefetch(r["run_id"] for r in found)
        hub.db.records.prefetch(x["record"] for x in (hub.db.runs.get(i) for i in dict.fromkeys(r["run_id"] for r in found))
                                if x and x.get("record"))
        for r in found:
            it = hub.engine.wait_given(member, hub.engine.item_told(member, hub.engine.item(r["id"]), reach, viewer), viewer)
            run = hub.engine.run(it["run_id"])
            if kept_by_reach(hub, member, run.get("record"), reach):
                continue  # out of reach: not listed, not counted, whoever it is addressed to
            if of_kind_unread(hub, member, it, run, reach) or space_starts.kept(hub, member, run, reach):
                continue
            on = hub.ref_told(member, run["record"], reach)
            if w["workflow"] and run["workflow_id"] != w["workflow"] or w["type"] and not walks(hub, on, run["workflow_id"], w["type"]):
                continue
            if w["role"] and it["role"] != w["role"]:
                continue
            if acting.is_model(member) and acting.hides_item(hub, member, it, run):
                continue
            # that an item exists is the audit; what a step wrote is shown as the item's page shows it: only to a
            # member who may read every class it carries, and never past a person's directive
            if it["kind"] == "notice":
                ok = it.get("assignee") == member.get("id") or it.get("role") in (member.get("roles") or [])
            else:
                wf = viewer.workflow_of_run(run["id"])
                ok = bool(wf) and (viewer.step_visible(wf, it["step_id"], unanswered=it.get("status") in ("open", "claimed"))[0]
                                   if it.get("step_id") else True)
            if ok and not (it["kind"] == "notice" and it.get("assignee") == member.get("id")) \
                    and hub.kept_from(member, run.get("record"), reach=reach):
                ok = False
            if not ok:
                hidden += 1
                it = {k: v for k, v in it.items() if k not in ("output", "inputs", "note", "context")}
                if it["kind"] == "notice":
                    it["title"], it["step_title"] = "A notice for someone else", None
            from .web.holder import holder  # who holds it, as every page says it
            # Created: when the work came to the step it is at, as Your work says it (``handed_at``), not its run's start
            row = {**it, "workflow": run["workflow_id"], "run_title": hub.run_title(member, run, reach), "record": on,
                   "held_by": holder(it)["member"], "work": hub.engine.what(it), "created_at": handed_at(it)}
            if w["where"] and not expr.holds(w["where"], {"row": row, "today": hub.engine.now().date().isoformat(),
                                                          **scope(ctx)}):
                continue
            rows.append(row)
        if hidden:
            note = f"what {hidden} of these hold is not shown: it needs access you do not have"
        return rows, note
    statuses, reach = w["status"] or list(RUN_STATUS), hub.reach(member)
    on = lambda r: hub.ref_told(member, r["record"], reach)  # noqa: E731
    runs = [r for r in hub.engine.runs_ahead(hub.engine.runs(limit=1000, member=member)) if r["status"] in statuses
            and (not w["workflow"] or r["workflow_id"] == w["workflow"])
            and (not w["type"] or walks(hub, on(r), r["workflow_id"], w["type"]))
            and not (acting.is_model(member) and acting.hides_run(hub, member, r))]
    rows = [{**{k: r[k] for k in ("id", "workflow_id", "version", "status", "started_by", "created_at")},
             "record": on(r), "title": hub.run_title(member, r, reach)} for r in runs]
    today = hub.engine.now().date().isoformat()
    rows = [r for r in rows if not w["where"] or expr.holds(w["where"], {"row": r, "today": today, **scope(ctx)})]
    return rows, note


def _day(v) -> date | None:
    """The day a date or a time field holds (a time's first ten characters), None for none or what is no date."""
    try:
        return date.fromisoformat(str(v)[:10]) if v not in (None, "") else None
    except ValueError:
        return None


def timeline_of(hub, member: dict, w: dict, rows: list[dict], value, ctx: dict | None = None) -> dict:
    """What a timeline widget draws from its rows: ``bars``, each ``{ref, title, start, end, group}`` (``start`` and
    ``end`` days; one of them None for a record that holds only the other, which is drawn as a point), the most the
    widget's limit says, ``cut`` (dated records past it), ``undated`` (records holding neither date, counted and not
    drawn) and ``rows`` (the records drawn, for the member's access trail). With ``progress`` each bar also has
    ``done`` and ``of`` (``progress_of``). When a record last changed is kept in UTC, and drawn on its day in the
    organization's zone, as the line for today is."""
    from . import clock
    rt = hub.record_type(w["type"])
    changed = views_query.CHANGED
    paths = [changed if w[k] == changed else (rt.field(w[k]) or {}).get("path")  # a field since removed holds no date
             for k in ("start", "end")]
    zone = hub.engine.zone() if changed in paths else None

    def day(r, p):
        v = schema.first(r, p) if p else None
        return _day(clock.shown(v, zone) if p == changed else v)
    both = [(r, *(day(r, p) for p in paths)) for r in rows]
    dated = [x for x in both if x[1] or x[2]]
    bars = []
    for r, a, b in dated[: w["limit"]]:
        group = value(r, w["group_by"]) if w.get("group_by") else None
        bars.append({"ref": f"{r.get('resourceType') or w['type']}/{r['id']}", "title": hub.title(r),
                     "start": a, "end": b, "group": str(group) if group not in (None, "") else ""})
        if w.get("progress"):
            bars[-1].update(progress_of(hub, member, w["progress"], bars[-1]["ref"], r, ctx))
    return {"bars": bars, "cut": max(0, len(dated) - len(bars)), "undated": len(both) - len(dated),
            "rows": [r for r, _, _ in dated[: w["limit"]]]}


def progress_of(hub, member: dict, spec: dict, ref: str, rec: dict, ctx: dict | None = None) -> dict:
    """How much of what is under one record is done (a timeline's ``progress``): ``of``, the records of
    ``spec["type"]`` whose ``via`` field names it (its whole subtree when that is the type's own tree field, as a
    widget's ``via`` reads it) that hold ``where``, and ``done``, those of them that hold ``done``; only what the
    member may read is counted (``rows_for``)."""
    rt = hub.record_type(ref.split("/", 1)[0])
    rid = ref.split("/", 1)[1]
    sub = {**(ctx or {}), "of": rec, "ref": ref,
           "about": [f"{x}/{rid}" for x in (rt.id, *rt.ancestors)] if rt else [ref]}
    rows, _ = rows_for(hub, member, {"source": "records", "kind": "count", "type": spec["type"], "via": spec["via"],
                                     "where": spec.get("where"), "limit": 0}, sub)
    today = hub.engine.now().date().isoformat()
    done = sum(1 for r in rows if expr.holds(spec["done"], {"record": r, "row": r, "today": today, **scope(sub)}))
    return {"done": done, "of": len(rows)}


def _mark_current(hub, rows: list[dict], member: dict) -> None:
    """Whether each sign-off shown still covers its record as it is (``Hub._signatures_of``), for these rows only:
    a later write leaves an earlier signature not current, as the record's page says; and, when not, what it
    covers in words (``Hub.signed_covers``: the version signed and what changed after it, as the member sees it)."""
    by: dict = {}
    for r in rows:
        if r["record"] not in by:
            t, rid = r["record"].split("/", 1)
            raw = hub.records.read(t, rid)
            by[r["record"]] = {x["seq"]: x for x in hub._signatures_of(r["record"], raw)} if raw else {}
        sig = by[r["record"]].get(r["seq"])
        r["current"] = sig["current"] if sig else None
        if sig and not sig["current"]:
            r["covers"] = hub.signed_covers(member, r["record"], sig)


def choice_rank(hub, rtype: str | None, path: str | None) -> dict | None:
    """The place of each value of a choice field in its own order (the order its field lists them, a lifecycle's states in
    the lifecycle's order), by the field's ``path`` or name; None when the path is no choice of the type. A board's columns,
    a list's sort and a chart's bars follow it, not the alphabet."""
    rt = state_keys.viewed(hub, rtype) if rtype and path else None
    f = (rt.field(path) or next((g for g in rt.fields if g["path"] == path), None)) if rt else None
    if f is None or f["type"] != "choice" or f.get("list"):
        return None
    seq = state_keys.all_keys(hub, rt) if rt.lifecycle and f["path"] == rt.lifecycle["path"] else f.get("choices") or []
    return {str(c): i for i, c in enumerate(seq)} or None


def _by_rank(rank: dict | None):
    """The sort key of a group's name: its place in the choice's order, a value the field does not list (and "none") after
    them, by name."""
    return (lambda k: ((rank.get(k, len(rank)) if k != "none" else len(rank) + 1), k)) if rank else (lambda k: (0, k))


def _sort_key(v):
    """Rows by a value: numbers as numbers, the rest as text (the numbers in it by value: Stage 2 before Stage 10), the
    empty ones last."""
    if v is None or v == "":
        return (2, 0, "")
    if isinstance(v, (int, float, decimals.Decimal)) and not isinstance(v, bool):
        return (0, v, "")
    return (1, 0, natural_key(v))


def context(hub, member: dict, view: View, of: str | None = None, start: str | None = None,
            through: str | None = None) -> dict:
    """What a view of one record over a period is computed for (``compute``'s ``ctx``): ``of``, the record as the
    member may read it (named by its own type or one above it: ``ref`` is by its own), and ``about``, its reference
    under its own type and each type above it, what records about it may hold; ``period``: its days ``from`` and
    ``through`` and the day ``before`` it (left out: the year so far); ``me``, the member's id (in a view of one
    record as in any other: a condition that says ``me`` reads the reader's own). A view of one record
    given none has no ``of``
    (each widget says to choose one). Raises ValueError, in words, for a record it is not of or a day that is no
    date; reading the record may be refused (``Denied``)."""
    from .visibility import withheld
    out: dict = {"me": member.get("id")}
    of = view.space or of   # a space's view is of that space, whatever its address asks for
    if view.of and of:
        vt = hub.record_type(view.of)
        label = schema.mid_sentence(vt.label if vt else view.of)
        own = hub.resolve_ref(of)
        if not own:
            raise ValueError(f"there is no {of}")
        t, rid = own.split("/", 1)
        if not hub.is_a(t, view.of):
            raise ValueError(f"this view is of one {label}, and {of} is not one")
        rec = hub.read_record(member, own)
        gone = withheld(rec)
        if gone and gone.get("whole"):
            raise ValueError(f"{of} is withheld from you at its subject's request")
        rt = hub.record_type(t)
        out |= {"of": rec, "ref": own, "about": [f"{x}/{rid}" for x in (t, *(rt.ancestors if rt else ()))]}
    if view.period:
        today = hub.engine.now().date()
        try:
            a = date.fromisoformat(start) if start else today.replace(month=1, day=1)
            b = date.fromisoformat(through) if through else today
        except (TypeError, ValueError):
            raise ValueError("a period's days are dates (2026-01-31)") from None
        if a > b:
            raise ValueError(f"a period runs from a day to one on or after it ({a.isoformat()} is after "
                             f"{b.isoformat()})")
        out["period"] = {"from": a.isoformat(), "through": b.isoformat(), "before": (a - timedelta(days=1)).isoformat()}
    return out


def _labelled(hub, w: dict) -> dict:
    """The widget with each column that has no label of its own headed by its field's label (``Item count`` of
    ``item_count`` is the field's "Items found"), not by its path put into words. A path the type has no field for keeps
    the words made of it."""
    rt = state_keys.viewed(hub, w["type"]) if w.get("source") == "records" and w.get("type") else None
    if rt is None or not w.get("columns"):
        return w
    out = []
    for c in w["columns"]:
        f = rt.field(c["path"]) or next((g for g in (*rt.fields, *rt.cells()) if g["path"] == c["path"]), None)
        if f is None and person_paths.reaches(rt, c["path"]):
            try:
                f = {"label": views_query.resolve(hub.record_type, rt, c["path"]).label}
            except ValueError:
                pass
        made = c["path"].split(".")[-1].replace("_", " ").capitalize()
        if c.get("made"):   # a column of days, headed by the date's label
            made, f = c["label"], {"label": f"Days until {schema.mid_sentence(f['label'])}"} if f and f.get("label") else f
        out.append({**c, "label": f["label"]} if f and f.get("label") and c["label"] == made else c)
    return {**w, "columns": out}


def _rank_of(hub, w: dict) -> dict | None:
    """The field that keeps a widget's manual order (``order = "rank"``): its records' type's rank field."""
    if not w.get("order") or w.get("source") != "records" or not w.get("type"):
        return None
    return schema.rank_field(hub.record_type(w["type"]))


def _sections(hub, member: dict, w: dict, rows: list[dict], ctx: dict | None = None) -> dict | None:
    """A list split by a reference field: ``{"field", "sections": [{"ref", "title", "rows"}], "unsectioned"}``. A
    section is each record the field may point at that the member reads (one in a final state only when it has
    rows), then each one the rows name that is not among them; the rows that point at none are the last section,
    ``unsectioned`` in the words of the widget. The rows that point at a record the member can't open are one section,
    "Not shown", with no ``ref`` (``views_access.closed``). A widget that gives ``sections_where`` has only the records that hold
    it as sections (a record the rows name that does not is still shown, with its rows, but is not one to drop a row
    into: ``section_refusal``). None when the field is not a reference (``check_view`` says so)."""
    rt = hub.record_type(w["type"])
    f = rt.field(w["sections"]) if rt else None
    if f is None or f["type"] != "reference" or f.get("list") or "*" in f["path"]:
        return None
    by: dict[str | None, list[dict]] = {}
    for r in rows:
        by.setdefault(schema.ref_of(schema.first(r, f["path"])), []).append(r)
    shut = views_access.closed(hub, member, by)
    unseen = [r for ref in [k for k in by if k in shut] for r in by.pop(ref)]
    out, seen = [], set()
    for t in f["target"]:
        if not hub.may_read(member, t):
            continue
        kin = hub.record_type(t)
        for rec in hub.search_records(member, t, limit=200):
            ref = f"{rec['resourceType']}/{rec['id']}"
            if not _section_holds(hub, w, rec, ctx):
                continue
            rtype = hub.record_type(rec["resourceType"]) or kin
            final = bool(rtype and rtype.lifecycle and schema.sealed(rtype, schema.first(rec, rtype.lifecycle["path"])))
            if ref in seen or (final and not by.get(ref)):
                continue
            seen.add(ref)
            out.append({"ref": ref, "title": hub.title(rec), "rows": by.get(ref, []), "final": final})
    for ref in sorted(k for k in by if k and k not in seen):  # one it names that is not among them
        try:
            name = hub.title(hub.read_record(member, ref))
        except Exception:  # noqa: BLE001 - not theirs to read: said so, never shown
            name = "A record you may not read"
        out.append({"ref": ref, "title": name, "rows": by[ref], "final": False, "offered": _offered(hub, member, w, ref,
                                                                                                   ctx)})
    if unseen:
        out.append({"ref": "", "title": views_access.NOT_SHOWN, "rows": unseen, "final": False, "offered": False})
    return {"field": f["name"], "sections": out, "unsectioned": by.get(None, []),
            "label": w.get("unsectioned") or "Not in " + (f["label"] or f["name"]).lower()}


def _offered(hub, member: dict, w: dict, ref: str, ctx: dict | None) -> bool:
    """Whether a record a list's rows name is one it offers as a section (a row is dropped into it)."""
    if not w.get("sections_where"):
        return True
    try:
        return _section_holds(hub, w, hub.read_record(member, ref), ctx)
    except Exception:  # noqa: BLE001 - not theirs to read: shown by the rows, never dropped into
        return False


def _section_holds(hub, w: dict, rec: dict, ctx: dict | None) -> bool:
    """Whether a record may be a section of the widget: it holds ``sections_where`` (read as a widget's ``where`` is,
    with the record as ``record``), or the widget gives none."""
    if not w.get("sections_where"):
        return True
    return expr.holds(state_keys.of_record(hub, rec, state_keys.spelled(
        hub, {"type": rec.get("resourceType"), "where": w["sections_where"]})["where"]), {"record": rec, "row": rec, "today": hub.engine.now().date().isoformat(),
                                            **scope(ctx)})


def section_refusal(hub, member: dict, view_id: str, widget: int, of: str | None, section: str) -> str | None:
    """Why a row is not dropped into ``section`` (a record's ``Type/id``) of a list widget (its place in the view,
    from 1), in words: the list does not offer it, because it does not hold the widget's ``sections_where`` (``of``:
    the record the view is of, as it is read there). None when the list offers it, when it has no such condition,
    and when there is no such list (the field's own rules are then all that apply)."""
    from .hub import Denied, Invalid, NotFound
    view = hub.view(view_id)
    if view is None or not 1 <= widget <= len(view.widgets) or not view.widgets[widget - 1].get("sections_where"):
        return None
    w = view.widgets[widget - 1]
    try:
        ctx = context(hub, member, view, of or None)
        rec = hub.read_record(member, section)
        held = _section_holds(hub, w, rec, ctx)
        name = hub.title(rec)
    except (ValueError, Denied, NotFound, Invalid):
        return "the list this was dragged on cannot be worked out any more: reload it and drop the row again"
    if held:
        return None
    return f"{name} is not one of the sections this list offers, so a row is not dropped into it"


def _under_of(where) -> bool:
    """Whether a widget's own condition ties its records to the one the view is of by where they are kept (a part of it that must
    hold says ``under of``, or that the space lists them): they are then those, not the ones about it."""
    def ties(n) -> bool:
        if n[0] in ("and", "or"):
            return (any if n[0] == "and" else all)(ties(x) for x in n[1:3])
        if n[0] == "truthy" and n[1][0] in ("and", "or", "cmp"):
            return ties(n[1])
        return n[:2] == ("cmp", "under") and n[3] == ("path", "of") or n == ("cmp", "==", ("path", "record.listed"), ("path", "of"))
    try:
        return isinstance(where, str) and bool(where) and ties(expr.Parser(where).parse())
    except expr.ExprError:
        return False


def scope(ctx: dict | None) -> dict:
    """What a view's condition reads besides its records and today: ``of`` and ``period``, when it has them, and
    ``me``, the member looking at it (their id)."""
    return {k: ctx[k] for k in ("of", "period", "me") if k in (ctx or {})}


def _reach(hub, member: dict, w: dict, rows: list, ctx: dict | None, stops: dict | None = None) -> list[str] | None:
    """The states a board's cards can be in or be moved to (``card_states``), when it is of a lifecycle's states; its
    own columns for states none of them can reach are not drawn. A board of the records of the one a view is of, by
    the field that chooses their workflow, has that record's choice too, with no card yet."""
    rt = state_keys.viewed(hub, w["type"]) if w.get("type") else None
    if not (rt and rt.lifecycle and w["group_by"] in (rt.lifecycle["path"], rt.lifecycle.get("field"))):
        return None
    scope_field = schema.scope_of(rt) if rt.workflow else None
    scope = (ctx or {}).get("of") if scope_field and w.get("via") == scope_field[0] else None
    states = card_states(hub, rt, rows, scope, outcomes=True)
    if not hub.record_type(rt.id).lifecycle:   # a type that lists no states: those of the workflows its records will follow too
        states = list(dict.fromkeys([*_spaces_states(hub, member, rt, rows, ctx), *states]))
    placed: dict[str, list[str]] = {}
    for stop in _running_stops(hub, member, rt, rows, stops):  # a stage a card waits at: after the status it is in
        if stop["at"] in states:
            continue
        near = [states.index(x) for x in ([stop["status"]] if stop["status"] in states else []) + placed.get(stop["status"], [])]
        states.insert(max(near, default=len(states) - 1) + 1, stop["at"])
        placed.setdefault(stop["status"], []).append(stop["at"])
    return states


def _spaces_states(hub, member: dict, rt, rows: list, ctx: dict | None) -> list[str]:
    """The keys of the states of the workflows that records of ``rt`` follow, or a space the member may open gives it, in each
    workflow's order (``state_keys``). A view of something in one space: that space's, and those its ``rows`` follow."""
    flows = state_keys.of(hub, member, rt)
    space = specifications.space_of(hub, (ctx or {}).get("of"))
    held = {(r.get("meta") or {}).get("workflow") for r in rows}
    out: list[str] = []
    for t in hub.family(rt.id):
        near = specifications.workflow_of(hub, flows.types[t], space) if space and t in flows.types else None
        for wid, own in sorted(flows.of.get(t, {}).items()):
            if not space or wid in held or wid == near:
                out += [f"{wid}/{s}" for s in own.states()]
    return out


def _running_stops(hub, member: dict, rt, rows: list, stops: dict | None = None) -> list[dict]:
    """The stops (``Hub.stops_of``) the cards of a board wait at while their own work is at one its status has no value
    for (Collecting items, while the batch is a Draft), each once, in the workflow's order: ``at`` and the ``status``
    they are in."""
    out: dict = {}
    for s in (hub.stops_of(member, rows) if stops is None else stops).values():
        if not s["ended"]:
            out.setdefault(s["at"], {"at": s["at"], "status": s["status"], "order": [
                x["id"] for x in (s["wf"].shape or {}).get("states") or []]})
    return sorted(out.values(), key=lambda x: x["order"].index(x["at"]) if x["at"] in x["order"] else len(x["order"]))


def _stage_words(hub, member: dict, w: dict, rows: list, stops: dict | None = None) -> dict:
    """The words of each stop a board's cards are at, as the workflow strip names them (the stop's label)."""
    out: dict = {}
    for s in (hub.stops_of(member, rows) if stops is None else stops).values():
        here = next((x for x in (s["wf"].shape or {}).get("states") or [] if x["id"] == s["at"]), None)
        out[s["at"]] = (here or {}).get("label") or s["at"]
    return out


def _grouped(hub, member: dict, w: dict, path: str, rows: list):
    """What puts each of ``rows`` in its group by ``path``: its value as written ("none" for none), and those that point at a
    record the member can't open together (``views_access.group_of``)."""
    rt = state_keys.viewed(hub, w["type"]) if hub is not None and w.get("source", "records") == "records" and w.get("type") else None
    path = person_paths.BY_NAME[path]["path"] if rt and path in person_paths.BY_NAME and person_paths.reaches(rt, path) else path

    flows = state_keys.of(hub, member, rt) if rt else None
    keyed = bool(flows) and (path == flows.path(rt) or bool(rt.lifecycle) and path == rt.lifecycle.get("field"))

    def plain(r):
        v = _value(r, flows.path(rt) if keyed else path)
        return str(flows.key(r, v, w["type"]) if keyed and v else v or "none")
    return views_access.group_of(hub, member, w, path, rows, plain) if hub is not None else plain


def _field_at(hub, w: dict, path: str) -> dict | None:
    """The field a widget groups its records by, named or by its path; None for none it has."""
    rt = state_keys.viewed(hub, w["type"]) if hub is not None and w.get("type") else None
    return (rt.field(path) or next((g for g in rt.fields if g["path"] == path), None) or person_paths.person_field(rt, path)) if rt else None


def _named(hub, member: dict | None, w: dict, path: str, one: dict) -> dict:
    """The groups by ``path`` in words, as a card shows the field's value: a reference by its record's title. ``one``: a row of each."""
    f = _field_at(hub, w, path)
    if f is None or f.get("list"):
        return {}
    words = _words_value(hub, member or {}, w["type"])
    said = {k: words(r, path) for k, r in one.items() if k != "none"}
    return {k: v for k, v in said.items() if isinstance(v, str) and v}


def _lanes(d: dict, rows: list, w: dict, hub=None, member: dict | None = None, key=None, places=None) -> None:
    """A board's lanes: ``d["lanes_of"]`` is each value of the ``lanes`` field (none last) with its own columns, a
    column's rows at most ``limit``, ``d["lane_counts"]`` how many rows each holds and ``d["lane_columns"]`` how many each
    of its columns does (``limit`` does not cut them); ``d["groups"]`` is then what
    is shown, a column's rows from every lane, as one column without lanes shows them. ``d["lane_names"]``: each
    lane's title in words, as a card shows the field's value: a member by name, a reference by its record's title
    (the lanes are ordered by it); the lane of rows with no value is "Unassigned" for a member, else "None".
    ``key``: the column a row is in (``board_key``), else the ``group_by`` field's value."""
    key = key or (lambda r: str(_value(r, w["group_by"]) or "none"))
    by: dict = {}
    in_lane = _grouped(hub, member or {}, w, w["lanes"], rows)
    for r in rows:
        lane = by.setdefault(in_lane(r), {})
        lane.setdefault(key(r), []).append(r)
    f = _field_at(hub, w, w["lanes"])
    names = _named(hub, member, w, w["lanes"], {k: next(iter(lane.values()))[0] for k, lane in by.items()}) \
        if f is not None and f["type"] in ("member", "reference", "choice") else {}
    if f is not None and f["type"] == "member":
        names["none"] = "Unassigned"
    order = sorted((k for k in by if k != "none"), key=lambda k: (names.get(k, k).casefold(), k)) + \
        (["none"] if "none" in by else [])
    d["lane_names"] = names
    by_place = _by_rank(places)  # the columns in the board's order (a choice's own, a lifecycle's)
    d["lanes_of"] = {k: {c: v[: w["limit"]] for c, v in sorted(by[k].items(), key=lambda kv: by_place(kv[0]))}
                     for k in order}
    d["lane_counts"] = {k: sum(len(v) for v in by[k].values()) for k in order}
    d["lane_columns"] = {k: {c: len(v) for c, v in by[k].items()} for k in order}
    shown: dict = {}
    for lane in d["lanes_of"].values():
        for c, v in lane.items():
            shown.setdefault(c, []).extend(v)
    d["groups"] = dict(sorted(shown.items(), key=lambda kv: by_place(kv[0])))


def _column_list(hub, member: dict, w: dict, ctx: dict, groups: dict, key):
    """What gives the address of the list of all a board's column holds (``board_rest.link``; None: no list says it),
    asked only of a column that draws fewer: ``(its states, its lane or None, whether it is Other)``. A record is in the
    lane it is drawn in (``_grouped``); a column or a lane "Not shown" has no list."""
    def address(states: list, lane: str | None = None, others: bool = False) -> str | None:
        from . import board_rest
        rows = [r for s in states for r in groups.get(s, [])]
        if lane is not None:
            in_lane = _grouped(hub, member, w, w["lanes"], rows)
            rows = [r for r in rows if in_lane(r) == lane]
        return board_rest.link(hub, member, w, ctx, rows, column=states, lane=None if lane is None else [lane],
                               places=key, others=others)
    return address


def quick_chosen(query: dict | None, view: View) -> dict[int, list[int]]:
    """The quick filters switched on in an address: ``quick<n>=0,2`` (the board's place among the view's widgets, from
    1, and its chips' places, from 0). A place that names no board or chip is nobody's, and ignored."""
    out: dict[int, list[int]] = {}
    for n, w in enumerate(view.widgets, 1):
        got = (query or {}).get(f"quick{n}")
        got = got[0] if isinstance(got, list) and got else got
        if not w.get("quick") or not isinstance(got, str):
            continue
        on = sorted({int(x) for x in got.split(",") if x.strip().isdigit() and int(x) < len(w["quick"])})
        if on:
            out[n] = on
    return out


def _with_quick(w: dict, n: int, chosen: dict[int, list[int]] | None) -> dict:
    """The widget as the chips switched on read it: the chips' conditions and its own, all of them true. It says which
    are on (``quick_on``) and where it sits (``place``), which its chips' links are made from."""
    on = (chosen or {}).get(n, [])
    if not w.get("quick"):
        return w
    parts = [w["where"]] if w.get("where") else []
    parts += [w["quick"][i]["where"] for i in on]
    return {**w, "place": n, "quick_on": on, "where": " and ".join(f"({p})" for p in parts) if len(parts) > 1 else
            parts[0] if parts else w.get("where")}


def _nothing_of(w: dict, why: str) -> dict:
    """A widget that isn't worked out for its viewer: no rows, no number, and the line that says why."""
    nothing = views_query.empty(why) if w["kind"] not in ("table", "list", "tree", "timeline", "calendar") else {"note": why, "total": 0, "rows": []}
    return {**w, **nothing, "groups": {}, "value": _value, "refused": True}


def _picture(hub, member: dict, w: dict, space: str | None) -> dict:
    """A picture on a view: the record as it was at the widget's version (``rec``), its data to be answered for the viewer by whoever shows it.
    ``absent``: they may not open it, or ``space``, whose view this is, neither holds nor lists it; then nothing is shown in its place, not even that there is something."""
    from . import pictures
    rec = None if w["closed"] else pictures.at_version(hub, member, w["picture"], w["version"], space)
    return {**w, "title": w["title"] or (hub.title(rec) if rec else ""), "note": None, "total": 0, "rows": [], "value": _value, "rec": rec,
            "absent": rec is None}


def shows_nothing(hub, member: dict, view: View) -> bool:
    """Whether a view is pictures alone, none of which ``member`` may open: it is not offered to them, as a tab or in the left panel."""
    from . import pictures
    return bool(view.widgets) and all(w["kind"] == "picture" for w in view.widgets) and not any(
        pictures.is_there(hub, member, w["picture"], w["version"], view.space) for w in view.widgets)


def _links(hub, member: dict, w: dict) -> dict:
    """A widget of links, for the member: one to a view they may not open isn't there."""
    to = {ln["href"]: hub.view(m.group(1)) for ln in w["links"] if (m := VIEW_PAGE.fullmatch(ln["href"]))}
    mine = {v.id for v in hub.views_open_to(member, to.values())}
    links = [ln for ln in w["links"] if to.get(ln["href"]) is None or to[ln["href"]].id in mine]
    return {**w, "links": links, "note": None, "total": len(links), "rows": [], "value": _value}


def _say_unmatched(hub, member: dict, view: View, drawn: list[dict]) -> None:
    """Said under a widget, to whoever may change the view: a state its condition compares with that no record can be in
    (``state_keys.word_problems``). A view in force is read as it is."""
    if hub.view_change_refusal(member, view.space, "edit") is not None:
        return
    for w, d in zip(view.widgets, drawn):
        said = [x.partition(": where: ")[2] for x in hub.state_word_problems(member, [w])]
        if said:
            d["aside"] = "; ".join(x for x in (d.get("aside"), *said) if x)


def compute(hub, member: dict, view: View, ctx: dict | None = None, quick: dict[int, list[int]] | None = None,
            months: dict[int, date] | None = None) -> list[dict]:
    """Each widget computed for the member. A view of one record over a period is computed for ``ctx``
    (``context``); without one, for no record (each widget says to choose one) and the year so far. ``quick``: the
    quick filters switched on (``quick_chosen``); ``months``: the month each calendar shows (``views_calendar.chosen``), else
    this one."""
    ctx = context(hub, member, view) if ctx is None else ctx
    if view.of and not ctx.get("of"):
        vt = hub.record_type(view.of)
        label = schema.mid_sentence(vt.label if vt else view.of)
        return [_picture(hub, member, w, view.space) if w["kind"] == "picture" else
                {**w, "note": f"it is of one {label}: open it from that {label}'s page", "total": 0, "rows": [],
                 "value": _value} if w["kind"] != "links" else
                _links(hub, member, w) for w in view.widgets]
    out = []
    for n, w in enumerate(view.widgets, 1):
        w = _labelled(hub, views_rows.resolved(hub, _with_quick(w, n, quick)))
        if w["kind"] == "calendar":
            w = {**w, "place": n, "first": (months or {}).get(n) or hub.engine.now().date().replace(day=1)}
        if w["kind"] == "links":
            out.append(_links(hub, member, w))
            continue
        if w["kind"] == "picture":
            out.append(_picture(hub, member, w, view.space))
            continue
        if schema.viewer_part(w["kind"]):   # the file of the record the view is of, drawn by whoever shows it
            out.append({**w, "note": None, "total": 0, "rows": [], "value": _value, "rec": ctx["of"]})
            continue
        if w["source"] == "action":   # worked out where it is read, after the page (``nova/web/list_pages.py``)
            out.append({**w, "of_view": view.id, "note": "it is a list an action works out, which is read on the view's page", "total": 0,
                        "rows": [], "value": _value})
            continue
        seen = views_access.seen_by(hub, member, w, ctx)
        if seen.note:
            out.append(_nothing_of(w, seen.note))
            continue
        w = seen.widget
        if any_record.is_any(w):  # records of any type: found, ordered and counted in the database
            d = any_record.compute(hub, member, w, ctx, seen)
            hub.note_list(member, d["rows"] if "rows" in d else [r for g in d["groups"].values() for r in g], how="view", what=f"view:{view.id}")
            out.append(d)
            continue
        recs: dict = {}
        if w["source"] == "signatures":
            rows, note, recs = signature_rows(hub, member, w, ctx)
        if w["kind"] == "history":  # each day's number, read from the record's versions
            from .views_history import history_numbers
            d, listed = history_numbers(hub, member, w, ctx, seen)
            if listed:
                hub.note_list(member, listed, how="view", what=f"view:{view.id}")
            out.append({**w, **d, "value": _value})
            continue
        if views_query.computed(hub, w):  # its numbers are worked out, not counted from rows it lists
            if w["source"] == "signatures":
                d, listed = views_query.signature_numbers(hub, member, w, rows, note)
            else:
                try:
                    d, listed = views_query.records_numbers(hub, member, w, ctx, seen)
                except views_query.NoPlace as exc:
                    out.append(_nothing_of(w, str(exc)))
                    continue
            if listed:
                hub.note_list(member, listed, how="view", what=f"view:{view.id}")
            out.append({**w, **d, "value": _value})
            continue
        left: set[str] = set()
        if w["source"] != "signatures":
            try:
                rows, note = rows_for(hub, member, w, ctx, seen, left)
            except views_query.NoPlace as exc:
                out.append(_nothing_of(w, str(exc)))
                continue
        people = person_paths.People(hub, member)
        if w["source"] == "records" and w.get("type"):  # whom its cells go on to, in one read
            shown = [p for p in (*(c["path"] for c in w.get("columns") or []), w.get("sort"), w.get("group_by")) if p]
            people.ahead(hub.record_type(w["type"]), rows, [p for p in shown if person_paths.reaches(hub.record_type(w["type"]), p)])
        value = (_words_value(hub, member, w["type"], w.get("every_kind", False), people) if w["source"] == "records"
                 else _signature_value(hub) if w["source"] == "signatures"
                 else _item_value(hub, member) if w["source"] == "items" else _run_value(hub, member, rows))
        # a record being revised while a version of it is in use (a released document with a draft revision) reads in
        # the state in use, in a table's status column, a sort by it and a tree's lozenge, as its page and board say
        faces = hub.in_force_rows(rows) if w["source"] == "records" and w.get("type") else {}
        held = {ref: hub.record_type(ref.split("/", 1)[0]).lifecycle["in_use"] for ref in faces}
        if held:
            value = _in_force_value(hub, value, held, w["type"], faces if w["kind"] == "board" else None, member)
        stops = hub.stops_of(member, rows) if w["kind"] == "board" and w["source"] == "records" else None  # once
        if stops:  # a card at a stop its status has no value for says the stop, as its page does
            value = _stopped_value(hub, value, stops, held, w["type"])
        rank = _rank_of(hub, w)
        if rank:  # in the order people dragged them to: those not yet placed last, as they were
            placed = [r for r in rows if schema.first(r, rank["path"]) not in (None, "")]
            rows = sorted(placed, key=lambda r: schema.first(r, rank["path"])) + \
                [r for r in rows if schema.first(r, rank["path"]) in (None, "")]
        if w.get("sort"):
            filled = [r for r in rows if value(r, w["sort"]) not in (None, "")]
            empty = [r for r in rows if value(r, w["sort"]) in (None, "")]
            order_of = choice_rank(hub, w.get("type"), w["sort"]) if w["source"] == "records" else None
            if order_of:  # a choice sorts in its own order, not by the words
                rt = state_keys.viewed(hub, w["type"])
                at = (rt.field(w["sort"]) or {"path": w["sort"]})["path"]
                flows = state_keys.of(hub, member, rt)
                raw = (lambda r: flows.key(r, _value(r, at), w["type"])) if at == flows.path(rt) else (
                    lambda r: _value(r, at))
                rows = sorted(filled, key=lambda r: order_of.get(str(raw(r)), len(order_of)),
                              reverse=w.get("descending", False))
            else:
                rows = sorted(filled, key=lambda r: _sort_key(value(r, w["sort"])), reverse=w.get("descending", False))
            rows += empty
        d = {**w, "note": note, "total": len(rows), **({"in_force": held} if held else {}), **({"aside": said} if (said := views_access.rows_said(w, left) or views_rows.rows_left(w, left)) else {})}
        if w["kind"] == "tree":
            keep = {r["id"] for r in rows}
            if len(rows) > w["limit"] and views_query.subtree_via(hub, w):  # the walk stops one past it
                d["total"] = w["limit"]
                more = f"only the first {w['limit']} records below it are shown, and there are more (the widget's limit is {w['limit']})"
                d["aside"] = "; ".join(x for x in (more, d.get("aside")) if x)
            d["tree"] = [(dep, r) for dep, r in hub.tree(member, w["type"], where=lambda r: r["id"] in keep)][: w["limit"]]
            if acting.reads_as_model(member):  # a tree reads its rows apart from the list's: framed alike
                from . import keep as kept_words
                d["tree"] = [(dep, kept_words.framed_for(hub, member, r)) for dep, r in d["tree"]]
            d["rows"] = [r for _, r in d["tree"]]
        elif w["kind"] == "timeline":
            d.update(timeline_of(hub, member, w, rows, value, ctx))
        elif w["kind"] == "calendar":
            d.update(views_calendar.month(hub, w, rows))
        elif w["kind"] in ("board", "chart"):
            groups: dict = {}
            key = board_key(hub, member, w, rows, stops) if w["kind"] == "board" else \
                _grouped(hub, member, w, w["group_by"], rows)
            if any(c.get("mark") for c in w.get("board_columns") or []):
                key = mark_key(hub, member, w["board_columns"], rows, key)
                d["board_columns"] = marked_columns(w["board_columns"])
            for r in rows:
                groups.setdefault(key(r), []).append(r)
            reach = _reach(hub, member, w, rows, ctx, stops) if w["kind"] == "board" and w["source"] == "records" else None
            places = {s: i for i, s in enumerate(reach)} if reach else \
                choice_rank(hub, w.get("type"), w["group_by"]) if w["source"] == "records" else None
            by = _by_rank(places)  # a choice in its own order
            if w["source"] == "records" and (_field_at(hub, w, w["group_by"]) or {}).get("type") == "reference":
                d["group_names"] = said = _named(hub, member, w, w["group_by"], {k: v[0] for k, v in groups.items()})
                by = lambda k: ({views_access.NOT_SHOWN: 1, "none": 2}.get(k, 0), said.get(k, k).casefold())  # noqa: B023, E731 (used at once: records by their titles)
            ordered = sorted(groups.items(), key=lambda kv: by(kv[0]))  # noqa: B023
            d["groups"] = {k: v[: w["limit"]] for k, v in ordered}
            d["counts"] = {k: len(v) for k, v in ordered}
            if w["kind"] == "board" and w.get("lanes"):
                _lanes(d, rows, w, hub, member, key, places)
            if w["kind"] == "board" and w["source"] == "records":
                d["list_of"] = _column_list(hub, member, w, ctx, groups, key)
                d["reach"] = reach
                d["stage_words"] = _stage_words(hub, member, w, rows, stops)
            if w["source"] == "records" and w.get("type") and (flows := state_keys.of(hub, member, hub.record_type(w["type"]))):
                d["stage_words"] = {**flows.words(), **d.get("stage_words", {})}
        else:
            d["rows"] = rows[: w["limit"]]
            if w.get("sections") and rank:
                d["split"] = _sections(hub, member, w, d["rows"], ctx)
                if w.get("sections_where"):  # a drop says which list it was on, so the place can be checked
                    d["offers"] = {"view": view.id, "widget": n, "of": ctx.get("ref") or ""}
        d["value"] = value = views_words.values(hub, member, w, views_rows.table(hub, w),
                                              d.get("rows") if "rows" in d else [r for v in d.get("groups", {}).values() for r in v],
                                              value, left, scope(ctx)) if w["source"] == "records" and hub is not None else value
        if rank:
            d["rank"] = rank["name"]
        if w["source"] == "records" and w["kind"] != "chart":  # a chart shows counts; the rest show the records
            shown = d.get("rows") if "rows" in d else [r for v in d.get("groups", {}).values() for r in v]
            hub.note_list(member, shown, how="view", what=f"view:{view.id}")
        if w["source"] == "signatures":
            shown = d.get("rows") if "rows" in d else [r for v in d.get("groups", {}).values() for r in v]
            if w["kind"] in ("table", "list"):
                _mark_current(hub, d["rows"], member)
            named = [recs[r["record"]] for r in shown if r["record"] in recs]
            if named:  # each row shows the title of the record it is on
                hub.note_list(member, list({id(x): x for x in named}.values()), how="view", what=f"view:{view.id}")
        out.append(d)
    _say_unmatched(hub, member, view, out)
    for d in out:  # a widget that offers to add a record says which one its new record's via field names
        if d.get("add") and ctx.get("ref"):
            d["add_of"] = ctx["ref"]
    return out
