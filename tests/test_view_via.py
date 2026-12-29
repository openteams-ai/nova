"""A view of any record (``via``), the reader's own id in a view's condition (``me``), and a reference compared as the
record it names: each proved on the page the view renders for a real record (``nova/views.py``,
``nova/views_query.py``, ``nova/catalog.py``)."""

import html
import re

import pytest

from conftest import M
from nova import schema, workflows
from nova import views as viewmod
from nova.workflows import DefinitionError
from test_rules import JOB_FLOW
from test_web import call, server, token  # noqa: F401 - server is a fixture

CLIENT = '''id = "Client"
key = "CLN"
scheme = "workshop-service"
[[field]]
name = "name"
'''
OFFICE = '''id = "Office"
key = "OFC"
scheme = "workshop-service"
[[field]]
name = "name"
'''
ENGAGEMENT = '''id = "Engagement"
key = "ENG"
scheme = "workshop-service"
[[field]]
name = "title"
[[field]]
name = "client"
type = "reference"
target = ["Client"]
[[field]]
name = "office"
type = "reference"
target = ["Office"]
[[field]]
name = "assignee"
type = "member"
[[field]]
name = "status"
type = "choice"
choices = ["open", "doing", "done"]
[[field]]
name = "hours"
type = "number"
'''

CLIENT_WORK = '''id = "client-work"
title = "Client work"
of = "Client"

[[widget]]
kind = "table"
title = "Engagements"
type = "Engagement"
via = "client"
columns = ["title", "status"]

[[widget]]
kind = "board"
title = "By status"
type = "Engagement"
via = "client"
group_by = "status"

[[widget]]
kind = "count"
title = "Hours"
type = "Engagement"
via = "client"
measure = "sum(hours)"
'''

MINE = '''id = "my-work"
title = "My work"

[[widget]]
kind = "table"
title = "Mine"
type = "Engagement"
where = "record.assignee == me"
columns = ["title"]

[[widget]]
kind = "count"
title = "My hours"
type = "Engagement"
where = "record.assignee == me"
measure = "sum(hours)"

[[widget]]
kind = "count"
title = "Not mine"
type = "Engagement"
where = "record.assignee != me"
measure = "sum(hours)"
'''


def _type(hub, src, tid):
    hub.approve(M(hub, "amara"), "type", tid, hub.propose("type", M(hub, "rana"), src)["version"])


def _view(hub, src):
    hub.save_view(M(hub, "rana"), src)


def _types(hub):
    for src, tid in ((CLIENT, "Client"), (OFFICE, "Office"), (ENGAGEMENT, "Engagement")):
        _type(hub, src, tid)


def _work(hub):
    """Two clients; three engagements for the first (one of them its client written as plain text, not the
    reference's own form), one for the second, and one for an office."""
    amara = M(hub, "amara")
    ours, theirs = (f"Client/{hub.create_record(amara, 'Client', {'name': n})['id']}" for n in ("Okafor", "Fraser"))
    office = f"Office/{hub.create_record(amara, 'Office', {'name': 'Head office'})['id']}"

    def one(title, client, status, hours, who="amara"):
        return hub.create_record(amara, "Engagement", {
            "title": title, "client": client, "status": status, "hours": hours, "assignee": who,
            "office": {"reference": office}})
    one("Audit the Okafor books", {"reference": ours}, "open", 3)
    one("Plan the Okafor year", {"reference": ours, "display": "Okafor"}, "doing", 4, "liam")
    one("File the Okafor return", ours, "done", 5)  # the reference written as plain text
    one("Review the Fraser lease", {"reference": theirs}, "open", 7, "liam")
    return ours, theirs


def _page(server, hub, who, path):
    code, page = call(server, "GET", path, token(hub, who))
    assert code == 200, page[:300]
    return html.unescape(page)


# ---------------------------------------------------------------------------------------------------------- via
def test_a_view_of_a_client_lists_the_engagements_whose_client_it_is_on_the_clients_page(hub, server):
    _types(hub)
    ours, theirs = _work(hub)
    _view(hub, CLIENT_WORK)
    v = hub.view("client-work")
    assert v.of == "Client" and v.nav is False and [w["via"] for w in v.widgets] == ["client"] * 3
    # a tab on the client's page; Client is no record work is about
    page = _page(server, hub, "amara", f"/records/{ours}?tab=view-client-work")
    assert ">Client work</a>" in page
    for title in ("Audit the Okafor books", "Plan the Okafor year", "File the Okafor return"):
        assert title in page
    assert "Review the Fraser lease" not in page
    assert "Hours" in page and re.search(r"<p class='stat'>12</p>", page)  # 3 + 4 + 5, worked out in the database
    board = page.split("By status", 1)[1]
    assert "Open" in board and "Doing" in board and "Done" in board  # its columns: one card each
    other = _page(server, hub, "amara", f"/records/{theirs}?tab=view-client-work")
    assert "Review the Fraser lease" in other and "Audit the Okafor books" not in other
    assert re.search(r"<p class='stat'>7</p>", other)
    # and on its own page, which asks which client
    page = _page(server, hub, "amara", f"/views/client-work?of={ours}")
    assert f'<option value="{ours}" selected' in page and "Plan the Okafor year" in page
    assert "Review the Fraser lease" not in page
    # the rows are the same however they are worked out, and none is shown to someone who may not read them
    rows = viewmod.compute(hub, M(hub, "amara"), v, viewmod.context(hub, M(hub, "amara"), v, ours))
    assert rows[0]["total"] == 3 and sum(rows[1]["counts"].values()) == 3 and rows[2]["number"] == 12
    assert viewmod.compute(hub, M(hub, "amara"), v)[0]["rows"] == []  # no client chosen: nothing listed


def test_via_reads_the_links_of_a_record_found_by_a_type_above_its_own(hub):
    _types(hub)
    _type(hub, 'id = "Charity"\nextends = "Client"\n', "Charity")
    amara = M(hub, "amara")
    kind = f"Charity/{hub.create_record(amara, 'Charity', {'name': 'Food bank'})['id']}"
    hub.create_record(amara, "Engagement", {"title": "Count the stock", "client": {"reference": kind}})
    _view(hub, CLIENT_WORK)
    v = hub.view("client-work")
    for of in (kind, "Client/" + kind.split("/")[1]):  # named by its own type or the one above it
        ctx = viewmod.context(hub, amara, v, of)
        table, board, hours = viewmod.compute(hub, amara, v, ctx)
        assert [r["title"] for r in table["rows"]] == ["Count the stock"] and board["counts"] == {"none": 1}
        assert hours["number"] == 0


def test_via_says_what_is_wrong_with_it_in_words(hub):
    _types(hub)
    head = 'id = "x"\ntitle = "X"\nof = "Client"\n\n[[widget]]\nkind = "table"\ntype = "Engagement"\n'
    cases = [
        (head + 'via = "title"\n',
         "via: Engagement's title is a string field, not a reference to a record (its references: client, office)"),
        (head + 'via = "office"\n', "via: Engagement's office points at Office, not at a client (the view is of one)"),
        (head + 'via = "nobody"\n', "via: Engagement has no field 'nobody' (its references: client, office)"),
        (head + 'via = 3\n', "via is the name of the field of the records that points at the record the view is of"),
        (head.replace('of = "Client"\n', "") + 'via = "client"\n',
         "via: this view is of no record, and via names the field that points at the one it is of"),
        (head.replace('"table"', '"table"\nsource = "items"') + 'via = "client"\n',
         "via is for a widget of records"),
        (head.replace('of = "Client"', 'of = "Office"') + 'via = "client"\n',
         "via: Engagement's client points at Client, not at a office (the view is of one)"),
        (head.replace('of = "Client"', 'of = "Office"'),
         "of: a view is of a record work is about (Customer); Office is not one (or say via in a widget"),
        (head.replace('of = "Client"', 'of = "Office"') + 'via = "office"\n\n[[widget]]\nkind = "count"\n'
         'type = "Engagement"\n',
         "an office is not a record work is about, so a widget of records reaches them through a field that points "
         "at it: say via = that field"),
        (head.replace('of = "Client"', 'of = "Office"') + 'via = "office"\n\n[[widget]]\nkind = "table"\n'
         'source = "signatures"\n',
         "an office is not a record work is about, so it has no sign-offs of its own to show"),
    ]
    for src, says in cases:
        with pytest.raises(DefinitionError) as exc:
            viewmod.parse(src, hub)
        assert any(says in p for p in exc.value.problems), (says, exc.value.problems)
    # a view of a record work is about may use it too, and says as much of a field that points elsewhere
    src = head.replace('of = "Client"', 'of = "Customer"') + 'via = "client"\n'
    with pytest.raises(DefinitionError) as exc:
        viewmod.parse(src, hub)
    assert any("via: Engagement's client points at Client, not at a customer" in p for p in exc.value.problems)
    # read and written back, it reads the same
    written = viewmod.to_text(viewmod.doc_of(CLIENT_WORK))
    assert viewmod.doc_of(written) == viewmod.doc_of(CLIENT_WORK) and viewmod.to_text(viewmod.doc_of(written)) == written


def test_via_shows_nothing_the_reader_may_not_read(hub, server):
    _types(hub)
    ours, _ = _work(hub)
    _view(hub, CLIENT_WORK)
    # the front desk reads no service record: the view says what it needs instead of listing
    jo = M(hub, "jo")
    assert not hub.may_read(jo, "Engagement")
    v = hub.view("client-work")
    table = viewmod.compute(hub, jo, v, {"of": {"id": ours}, "ref": ours, "about": [ours], "me": "jo"})[0]
    assert table["rows"] == [] and "needs access" in table["note"]


# ---------------------------------------------------------------------------------------------------------- me
def test_me_in_a_view_s_condition_is_whoever_is_looking_at_it(hub, server):
    _types(hub)
    _work(hub)
    _view(hub, MINE)
    assert hub.view("my-work").nav is True  # in the sidebar, for each reader their own
    amara = _page(server, hub, "amara", "/views/my-work")
    assert "Audit the Okafor books" in amara and "File the Okafor return" in amara
    assert "Plan the Okafor year" not in amara and "Review the Fraser lease" not in amara
    liam = _page(server, hub, "liam", "/views/my-work")
    assert "Plan the Okafor year" in liam and "Review the Fraser lease" in liam and "Audit the Okafor books" not in liam
    # a number worked out in the database says the same: 3 + 5 hours are Amara's, 4 + 7 Liam's
    hours = lambda page, label: re.search(rf"<h2>{label}[^<]*</h2><p class='stat'>([\d.]+)</p>", page).group(1)  # noqa: E731
    assert (hours(amara, "My hours"), hours(amara, "Not mine"), hours(liam, "My hours"),
            hours(liam, "Not mine")) == ("8", "11", "11", "8")


def test_me_is_refused_where_nothing_is_reading_and_has_no_fields(hub):
    _types(hub)
    me = "record.assignee == me"
    # in a type's check
    with pytest.raises(DefinitionError) as exc:
        schema.parse(ENGAGEMENT + f'[[check]]\nmessage = "Yours alone"\nmust = "{me}"\n')
    assert any("me: me is the member looking at a view (record.assignee == me), and nothing here is worked out for a "
               "reader: a check or a condition of a workflow is the same for whoever writes the record or whatever "
               "starts the run" in p for p in exc.value.problems), exc.value.problems
    # in a workflow's condition
    flow = JOB_FLOW.replace('title = "Do the work"', 'title = "Do the work"\nwhen = "record.title == me"', 1)
    with pytest.raises(DefinitionError) as exc:
        workflows.parse(flow)
    says = [p for p in exc.value.problems if "me is the member looking at a view" in p]
    assert says and not any("there is no step 'me'" in p for p in exc.value.problems), exc.value.problems
    # and what it has no fields of
    src = 'id = "x"\ntitle = "X"\n\n[[widget]]\nkind = "table"\ntype = "Engagement"\nwhere = "record.title == me.name"\n'
    with pytest.raises(DefinitionError) as exc:
        viewmod.parse(src, hub)
    assert any("me is the member looking at the view, as their id (record.assignee == me): it has no fields" in p
               for p in exc.value.problems)
    viewmod.parse(src.replace("me.name", "me"), hub)  # but a view's own condition may say it


MINE_BOARD = '''id = "my-board"
title = "My board"

[[widget]]
kind = "board"
type = "Engagement"
group_by = "status"
columns = ["title"]

[[widget.quick]]
label = "Mine"
where = "record.assignee == me"

[[widget.quick]]
label = "Not mine"
where = "record.assignee != me"
'''


def test_a_quick_filter_may_say_me_and_is_the_reader_s_own(hub, server):
    _types(hub)
    _work(hub)
    _view(hub, MINE_BOARD)
    titles = lambda w: sorted(r["title"] for rows in w["groups"].values() for r in rows)  # noqa: E731
    for who, mine in (("amara", ["Audit the Okafor books", "File the Okafor return"]),
                      ("liam", ["Plan the Okafor year", "Review the Fraser lease"])):
        v = hub.view("my-board")
        got = viewmod.compute(hub, M(hub, who), v, quick={1: [0]})[0]
        assert titles(got) == mine and got["quick_on"] == [0]
        other = viewmod.compute(hub, M(hub, who), v, quick={1: [1]})[0]
        assert not set(titles(other)) & set(mine) and len(titles(other)) == 2
        assert len(titles(viewmod.compute(hub, M(hub, who), v)[0])) == 4  # no chip on: all four
    # the page: the chip is a link, and what it keeps is the reader's own
    amara = _page(server, hub, "amara", "/views/my-board?quick1=0")
    assert "Audit the Okafor books" in amara and "File the Okafor return" in amara
    assert "Plan the Okafor year" not in amara and "Review the Fraser lease" not in amara
    liam = _page(server, hub, "liam", "/views/my-board?quick1=0")
    assert "Plan the Okafor year" in liam and "Audit the Okafor books" not in liam
    # me has no fields here too
    with pytest.raises(DefinitionError) as exc:
        viewmod.parse(MINE_BOARD.replace('record.assignee != me', 'record.title == me.name'), hub)
    assert any("me is the member looking at the view, as their id (record.assignee == me): it has no fields" in p
               for p in exc.value.problems), exc.value.problems


CLIENT_MINE = '''id = "client-mine"
title = "Client mine"
of = "Client"

[[widget]]
kind = "table"
title = "Mine"
type = "Engagement"
via = "client"
where = "record.assignee == me"
columns = ["title"]

[[widget]]
kind = "count"
title = "My hours"
type = "Engagement"
via = "client"
where = "record.assignee == me"
measure = "sum(hours)"

[[widget]]
kind = "board"
title = "By status"
type = "Engagement"
via = "client"
group_by = "status"
columns = ["title"]

[[widget.quick]]
label = "Mine"
where = "record.assignee == me"
'''


def test_on_a_view_of_one_record_a_condition_and_a_quick_filter_that_say_me_give_each_reader_their_own(hub):
    _types(hub)
    ours, _ = _work(hub)
    _view(hub, CLIENT_MINE)
    v = hub.view("client-mine")
    titles = lambda w: sorted(r["title"] for rows in w["groups"].values() for r in rows)  # noqa: E731
    for who, rows, hours, chip in (
            ("amara", ["Audit the Okafor books", "File the Okafor return"], 8, ["Audit the Okafor books",
                                                                                   "File the Okafor return"]),
            ("liam", ["Plan the Okafor year"], 4, ["Plan the Okafor year"])):
        member = M(hub, who)
        ctx = viewmod.context(hub, member, v, ours)
        assert ctx["me"] == member["id"] and ctx["ref"] == ours  # the record is named, and so is the reader
        table, count, board = viewmod.compute(hub, member, v, ctx, quick={3: [0]})
        assert sorted(r["title"] for r in table["rows"]) == rows
        assert count["number"] == hours
        assert titles(board) == chip and board["quick_on"] == [0]
        assert len(titles(viewmod.compute(hub, member, v, ctx)[2])) == 3  # no chip on: all three of this client's


# ---------------------------------------------------------------------------------------------------------- the fix
def test_a_reference_in_a_view_s_condition_is_the_record_it_names_however_it_is_written(hub, server):
    _types(hub)
    ours, theirs = _work(hub)
    id_of = ours.split("/")[1]
    plain = ('id = "okafor"\ntitle = "Okafor"\n\n[[widget]]\nkind = "count"\ntitle = "Hours"\ntype = "Engagement"\n'
             f'measure = "sum(hours)"\nwhere = "record.client == \'{ours}\'"\n\n[[widget]]\nkind = "table"\n'
             f'title = "Listed"\ntype = "Engagement"\nwhere = "record.client == \'{ours}\'"\ncolumns = ["title"]\n\n'
             f'[[widget]]\nkind = "count"\ntitle = "Others"\ntype = "Engagement"\nmeasure = "sum(hours)"\n'
             f'where = "record.client != \'{ours}\'"\n')
    _view(hub, plain)
    page = _page(server, hub, "amara", "/views/okafor")
    # the three engagements, whether the client is stored as a reference, a reference with its display or plain text
    assert re.search(r"<h2>Hours[^<]*</h2><p class='stat'>12</p>", page)
    assert re.search(r"<h2>Others[^<]*</h2><p class='stat'>7</p>", page)
    for title in ("Audit the Okafor books", "Plan the Okafor year", "File the Okafor return"):
        assert title in page
    assert "Review the Fraser lease" not in page  # the table, worked out in Python, says the same
    assert id_of in ours


# ------------------------------------------------------------------------------------------ a tree by its tree field
FOLDER = '''id = "Binder"
key = "FLD"
scheme = "workshop-visits"
title = "{name}"
parent = "up"
[[field]]
name = "name"
required = true
[[field]]
name = "up"
type = "reference"
target = ["Binder", "Sheet"]
rel = "up"
'''
SHEET = FOLDER.replace('"Binder"\nkey = "FLD"\nscheme = "workshop-visits"', '"Sheet"\nkey = "SHT"\nscheme = "workshop-service"', 1)

BELOW = '''id = "below"
title = "Below"
of = "Binder"

[[widget]]
kind = "tree"
title = "All below it"
type = "Binder"
via = "up"
limit = {limit}
columns = ["name"]

[[widget]]
kind = "table"
title = "Directly under it"
type = "Binder"
via = "up"
columns = ["name"]
'''


def _folders(hub):
    """Binders and sheets that share one tree (a sheet is service, a folder is visits: the front desk reads only
    folders). Root > Alpha > Beta (a sheet) > Gamma > Delta, and Elsewhere > Outside, which are no part of Root's."""
    _type(hub, FOLDER.replace('["Binder", "Sheet"]', '["Binder"]'), "Binder")  # a sheet is not yet a type to name
    _type(hub, SHEET, "Sheet")
    _type(hub, FOLDER, "Binder")  # and now a folder may sit under a sheet
    amara = M(hub, "amara")
    made = {}
    for kind, name, under in (("Binder", "Root", None), ("Binder", "Alpha", "Root"), ("Sheet", "Beta", "Alpha"),
                              ("Binder", "Gamma", "Beta"), ("Binder", "Delta", "Gamma"),
                              ("Binder", "Elsewhere", None), ("Binder", "Outside", "Elsewhere")):
        rec = hub.create_record(amara, kind, {"name": name, **({"up": {"reference": made[under]}} if under else {})})
        made[name] = f"{kind}/{rec['id']}"
    return made


def _below(hub, limit, who, of):
    _view(hub, BELOW.format(limit=limit))
    v = hub.view("below")
    member = M(hub, who)
    return viewmod.compute(hub, member, v, viewmod.context(hub, member, v, of))


def test_a_trees_via_its_own_tree_field_shows_every_level_below_the_record_it_is_of(hub, server):
    made = _folders(hub)
    tree, table = _below(hub, 500, "amara", made["Root"])
    assert [(d, r["name"]) for d, r in tree["tree"]] == [(0, "Alpha"), (1, "Beta"), (2, "Gamma"), (3, "Delta")]
    assert not any(r["name"] in ("Root", "Elsewhere", "Outside") for _, r in tree["tree"])  # not outside its subtree
    assert tree["total"] == 4 and not tree.get("aside")
    assert sorted(r["name"] for r in table["rows"]) == ["Alpha", "Beta", "Delta", "Gamma"]  # any kind of widget: the subtree
    # opened from a record in the middle: only what is below that one
    assert [(d, r["name"]) for d, r in _below(hub, 500, "amara", made["Alpha"])[0]["tree"]] == [
        (0, "Beta"), (1, "Gamma"), (2, "Delta")]
    assert _below(hub, 500, "amara", made["Delta"])[0]["tree"] == []
    # and the page shows the levels nested, one under the other
    page = _page(server, hub, "amara", f"/records/{made['Root']}?tab=view-below")
    levels = re.findall(r'<li style="--depth:(\d+)">(?:<span class="key">[^<]*</span> )?<a href="[^"]*">([^<]+)</a>', page)
    assert levels == [("0", "Alpha"), ("1", "Beta"), ("2", "Gamma"), ("3", "Delta")], levels
    assert "Outside" not in page


def test_a_record_the_reader_may_not_read_is_left_out_of_the_subtree_and_what_is_below_it_comes_to_the_top(hub, server):
    """As ``Hub.tree`` does for any record it leaves out: what sat under it is shown at the top, not dropped."""
    made = _folders(hub)
    jo = M(hub, "jo")
    assert hub.may_read(jo, "Binder") and not hub.may_read(jo, "Sheet")
    tree, table = _below(hub, 500, "jo", made["Root"])
    assert [(d, r["name"]) for d, r in tree["tree"]] == [(0, "Alpha"), (0, "Gamma"), (1, "Delta")]
    assert tree["total"] == 3
    page = _page(server, hub, "jo", f"/records/{made['Root']}?tab=view-below")
    assert "Gamma" in page and "Delta" in page and "Beta" not in page


def test_a_tree_below_a_record_stops_at_its_limit_and_says_so_in_words(hub, server):
    made = _folders(hub)
    tree = _below(hub, 3, "amara", made["Root"])[0]
    assert [(d, r["name"]) for d, r in tree["tree"]] == [(0, "Alpha"), (1, "Beta"), (2, "Gamma")]
    assert tree["total"] == 3 and tree["aside"] == (
        "only the first 3 records below it are shown, and there are more (the widget's limit is 3)")
    page = _page(server, hub, "amara", f"/records/{made['Root']}?tab=view-below")
    assert "Only the first 3 records below it are shown, and there are more (the widget's limit is 3)." in page
    exact = _below(hub, 4, "amara", made["Root"])[0]  # as many as the limit is no more than it
    assert len(exact["tree"]) == 4 and not exact.get("aside")
