"""What a query (``nova/query.py``) must not show, count, order by or hint at: each asked twice, by someone who may read
all of it and by a second person who may not. The draft of a document being revised, words a directive withholds, words a
model off the premises is kept from, a closed folder on the way down, and what a pattern holds."""
import pytest

from conftest import M, tree_org
from dmstree import doc, folder, link, pdf, proposal_template, read, ref, space
from nova import listing, owners, query
from test_dms_revision import _released_then_revised
from test_listing import CHORE, _customers, _in_force, _lockbox, chores  # noqa: F401 - a fixture
from test_query import BINDER, SHEET, found, names, refused, rows


# ------------------------------------------------------------------------------------- the draft of a document being revised
@pytest.fixture
def dms(hub):
    tree_org(hub)
    return hub


@pytest.fixture
def revised(dms):
    """Sharps, released and now being revised: its draft has another title and other words. Sam writes it, Liam only reads.
    Beside it a released document and one that was never released."""
    d, _first, _draft = _released_then_revised(dms)
    dms.update_record(M(dms, "sam"), d, {"title": "Zebra gloves", "change_summary": "Quarantine the needles"})
    doc(dms, "sam", "Middle", space(dms, "Forms"), ("Middle.pdf", pdf("middle")), keeper="sam")
    dms.sharps = d
    return dms


def test_a_reader_asks_of_the_revision_in_force_and_is_told_nothing_of_the_draft(revised):
    h = revised
    for asked in ('type = Document AND title = "Zebra gloves"', 'text ~ "zebra"', 'text ~ "quarantine needles"',
                  "type = Document AND status = revising",
                  'type = Document AND revision = 2'):
        assert found(h, asked, who="sam") == ["Zebra gloves"], asked       # who writes it is asked of the draft
        got = rows(h, "liam", asked)
        assert got.rows == [] and got.total == 0, asked
    for asked in ("type = Document AND title = Sharps", 'text ~ "sharps"', "type = Document AND revision = 1 AND status = released"):
        got = rows(h, "liam", asked)
        mine = [r for r in got.rows if ref(r) == h.sharps]
        assert [r["title"] for r in mine] == ["Sharps"] and got.total == len(got.rows), asked   # shown as it is in force
        assert "Zebra" not in str(got.rows) and "Quarantine" not in str(got.rows)
    assert not [r for r in rows(h, "liam", 'text ~ "sharps"').rows if r["title"] == "Zebra gloves"]


def test_the_order_and_the_pages_a_reader_is_given_are_those_of_the_revision_in_force(revised):
    h = revised
    mine = [t for t in names(h, "sam", "type = Document ORDER BY title") if t in ("Middle", "Sharps", "Zebra gloves")]
    theirs = [t for t in names(h, "liam", "type = Document ORDER BY title DESC") if t in ("Middle", "Sharps", "Zebra gloves")]
    assert mine == ["Middle", "Zebra gloves"] and theirs == ["Sharps", "Middle"]
    all_ = rows(h, "liam", "type = Document ORDER BY title")
    paged = [rows(h, "liam", "type = Document ORDER BY title", limit=1, offset=i).rows[0]["title"] for i in range(all_.total)]
    assert paged == [r["title"] for r in all_.rows]


def test_a_document_being_revised_sorts_by_the_state_in_force_and_not_by_its_draft_s(revised):
    """By its draft's state it would stand among the drafts, before the documents in review, which says there is one."""
    h = revised
    asked = ref(doc(h, "sam", "Asked", space(h, "Policies three"), ("Asked.pdf", pdf("asked")), keeper="sam"))
    h.update_record(M(h, "sam"), asked, {"status": "review"})      # it stands between a draft and a released one
    for who in ("liam", "sam"):
        got = rows(h, who, "type = Document ORDER BY status, title").rows
        states = [("released" if ref(r) == h.sharps else r["status"]) for r in got]
        assert states == sorted(states, key=h.record_type("Document").field("status")["choices"].index), who
        assert {"draft", "review", "released"} <= set(states), who
        lst = listing.parse(h, M(h, who), h.record_type("Document"), {"sort": "status"})
        listed = [("released" if ref(r) == h.sharps else r["status"])
                  for r in h.search_records(M(h, who), "Document", limit=None, order=lst.order)]
        assert listed == states   # the list's own sort too


def test_a_draft_is_not_found_through_a_reference_to_the_document_or_by_its_name(revised):
    h = revised
    other = ref(doc(h, "sam", "Newer", space(h, "Policies two"), ("Newer.pdf", pdf("newer")), keeper="sam"))
    h.db.records.update({"_id": other}, {"$set": {"data.replaced_by": {"reference": h.sharps}}})
    assert found(h, 'type = Document AND replaced_by.title = "Zebra gloves"', who="sam") == ["Newer"]
    assert found(h, 'type = Document AND replaced_by.title = "Zebra gloves"', who="liam") == []
    assert found(h, "type = Document AND replaced_by.title = Sharps", who="liam") == ["Newer"]
    assert found(h, 'type = Document AND replaced_by = "Zebra gloves"', who="sam") == ["Newer"]
    message, _ = refused(h, 'type = Document AND replaced_by = "Zebra gloves"', who="liam")
    missing, _ = refused(h, 'type = Document AND replaced_by = "Zebra gluves"', who="liam")
    assert message == missing.replace("gluves", "gloves")          # said as a name nothing has
    assert found(h, "type = Document AND replaced_by = Sharps", who="liam") == ["Newer"]


# ------------------------------------------------------------------------------------- what a directive withholds
def test_words_a_directive_withholds_are_not_counted(chores):
    amara = M(chores, "amara")
    p1, p2 = _customers(chores)
    for i in range(3):
        chores.create_record(amara, "Chore", {"title": f"P1-{i}", "memo": "flywheel", "customer": {"reference": p1}})
    chores.create_record(amara, "Chore", {"title": "P2", "memo": "flywheel", "customer": {"reference": p2}})
    assert rows(chores, "liam", 'text ~ "flywheel"').total == 4
    _lockbox(chores, p1, withhold_classes=["workshop-visits"], allow_members=[{"reference": "Practitioner/amara"}])
    assert rows(chores, "amara", 'text ~ "flywheel"').total == 4
    got = rows(chores, "liam", 'text ~ "flywheel"')
    assert [r["title"] for r in got.rows] == ["P2"] and got.total == 1    # a total of 4 would say three are kept from him
    first = rows(chores, "liam", 'text ~ "flywheel"', limit=1)
    assert [r["title"] for r in first.rows] == ["P2"]                      # and no page is short for what it leaves out


def test_a_field_a_directive_withholds_is_not_found_by_its_words_nor_counted(chores, field_lists_of_old):
    # a directive withholds by class, and a field has one of those only where its type gave it a list of its own, as before #782
    cost = 'name = "cost"\ntype = "decimal"\nscale = 2\n'
    _in_force(chores, CHORE.replace(cost, cost + 'scheme = "workshop-service"\n'), "Chore")
    amara = M(chores, "amara")
    p1, _ = _customers(chores)
    chores.create_record(amara, "Chore", {"title": "Dear", "cost": "7341.00", "customer": {"reference": p1}})
    assert found(chores, 'text ~ "7341"', who="noor") == ["Dear"]
    _lockbox(chores, p1, withhold_classes=["workshop-service"], allow_members=[{"reference": "Practitioner/amara"}])
    got = rows(chores, "noor", 'text ~ "7341"')
    assert got.rows == [] and got.total == 0
    assert rows(chores, "noor", "type = Chore AND cost > 7000").total == 0
    assert rows(chores, "noor", 'text ~ "dear"').total == 1                # the rest of it is theirs to find
    assert rows(chores, "amara", 'text ~ "7341"').total == 1


# ------------------------------------------------------------------------------------- a file's words
def test_a_file_s_words_are_not_there_to_an_agent_kept_from_them(chores, monkeypatch):
    src = 'id = "Letter"\nscheme = "workshop-visits"\ntitle = "{title}"\n[[field]]\nname = "title"\nrequired = true\n' \
          '[[field]]\nname = "file"\ntype = "attachment"\n[[field]]\nname = "said"\ntype = "text"\nfrom_file = "file"\n'
    _in_force(chores, src, "Letter")
    chores.create_record(M(chores, "amara"), "Letter", {"title": "Told", "said": "overdue balance"})
    agent = {**M(chores, "amara"), "kind": "agent"}
    monkeypatch.setattr(type(chores), "holds_work_on", lambda *a: False)
    for kept in (False, True):
        monkeypatch.setattr(type(chores), "kept_from_files", lambda self, m, kept=kept: kept and (m or {}).get("kind") == "agent")
        got = query.run(chores, agent, 'text ~ "overdue"')
        assert (len(got.rows), got.total) == ((0, 0) if kept else (1, 1))
        with pytest.raises(query.QueryError) as exc:
            query.run(chores, agent, 'type = Letter AND said = "overdue balance"')
        assert exc.value.message == ("no field `said` on Letter" if kept else
                                     '`said` on Letter holds writing: search its words with text ~ "words"')


# ------------------------------------------------------------------------------------- folders and patterns
VAULTED = 'id = "Drawer"\nlabel = "Drawer"\nplural = "Drawers"\nscheme = "workshop-service"\nowner = ["Binder", "Drawer"]\n' \
          'title = "{title}"\n[[field]]\nname = "title"\nrequired = true\n'


def test_a_folder_the_reader_may_not_open_is_not_walked_past(hub):
    """Jo reads binders and sheets, not drawers: what lies in a drawer is not said to be under its binder."""
    for src, t in ((BINDER, "Binder"), (VAULTED, "Drawer"),
                   (SHEET.replace('owner = ["Binder", "Sheet"]', 'owner = ["Binder", "Drawer", "Sheet"]'), "Sheet")):
        _in_force(hub, src, t)
    amara = M(hub, "amara")
    b = ref(hub.create_record(amara, "Binder", {"name": "Papers"}))
    d = ref(hub.create_record(amara, "Drawer", {"title": "Locked drawer", "owned_by": link(b)}))
    hub.create_record(amara, "Sheet", {"title": "open", "owned_by": link(b)})
    hub.create_record(amara, "Sheet", {"title": "in the drawer", "owned_by": link(d)})
    assert found(hub, "under Papers") == ["Locked drawer", "in the drawer", "open"]
    assert found(hub, "under Papers", who="jo") == ["open"] and rows(hub, "jo", "under Papers").total == 1
    hidden, missing = refused(hub, 'in folder "Locked drawer"', who="jo"), refused(hub, 'in folder "Locked drover"', who="jo")
    assert hidden[0] == missing[0].replace("drover", "drawer")


def test_a_folder_too_large_is_said_so_by_what_the_reader_may_open_only(hub, monkeypatch):
    for src, t in ((BINDER, "Binder"), (VAULTED, "Drawer")):
        _in_force(hub, src, t)
    amara = M(hub, "amara")
    b = ref(hub.create_record(amara, "Binder", {"name": "Papers"}))
    for i in range(3):
        hub.create_record(amara, "Drawer", {"title": f"d{i}", "owned_by": link(b)})
    monkeypatch.setattr(owners, "MAX_PLACES", 2)
    assert refused(hub, "under Papers")[0] == "'Papers' has more than 2 places below it: say a folder further down"
    assert rows(hub, "jo", "under Papers").total == 0   # told nothing of what is closed to them


def test_what_a_template_holds_is_found_only_by_asking_for_it(dms):
    h = dms
    t = proposal_template(h)
    where = space(h, "Bids")
    doc(h, "sam", "Cover letter for Bid 7", where, keeper="sam")
    listed = names(h, "sam", 'type = Document AND text ~ "cover"')
    assert listed == ["Cover letter for Bid 7"] and rows(h, "sam", 'type = Document AND text ~ "cover"').total == 1
    held = names(h, "sam", f'type = Document AND under "{t["template"]}"')
    assert sorted(held) == ["Annex A", "Cost volume", "Cover letter", "Notes", "Technical volume"]
    assert set(h.held_by_patterns()) >= {t["cover"], t["annex"], t["deep"], t["vol1"]}
    whole = h.search_records(M(h, "sam"), "Document", limit=None)
    assert len(h.without_patterns(whole)) == rows(h, "sam", "type = Document").total   # as the list leaves them out


# ------------------------------------------------------------------------------------- the time a query may take
def test_the_longest_a_query_may_take_is_the_organization_s_setting(chores, monkeypatch):
    from nova.hub import Invalid
    asked = []
    Cursor = type(chores.db.records.c.find())
    real = Cursor.max_time_ms
    monkeypatch.setattr(Cursor, "max_time_ms", lambda self, ms: (asked.append(ms), real(self, ms))[1])
    rana = M(chores, "rana")
    rows(chores, "amara", "type = Chore")
    assert asked[-1] == 2000 and chores.search_ms() == 2000
    chores.set_organization(rana, {"search_seconds": "5"})
    rows(chores, "amara", "type = Chore AND points = 3")
    assert asked[-1] == 5000
    for bad in ("0", "31", "soon", "-2", "1.5"):
        with pytest.raises(Invalid, match="a whole number from 1 to 30"):
            chores.set_organization(rana, {"search_seconds": bad})
    chores.set_organization(rana, {"search_seconds": ""})
    assert chores.search_ms() == 2000


def test_a_total_that_takes_too_long_leaves_the_rows_and_says_so(chores, monkeypatch):
    def slow(self, *a, **k):
        raise query.TooCostly(k.get("max_ms"))
    monkeypatch.setattr(type(chores.records), "count", slow)
    got = rows(chores, "amara", "type = Chore")
    assert len(got.rows) == 6 and got.total is None
    assert got.notes == ["Counting every record this query finds took longer than 2 seconds, so there is no total. "
                         "Narrow the query to have one."]


def test_the_members_of_a_folder_are_read_a_level_at_a_time(dms, monkeypatch):
    """One question for the links of a level, however many folders are in it."""
    h = dms
    t = proposal_template(h)
    asked = []
    real = type(h.db.links).find
    monkeypatch.setattr(type(h.db.links), "find", lambda self, *a, **k: (asked.append(self.name), real(self, *a, **k))[1])
    got = set(h.owned_by_any([t["vol1"], t["vol2"]]))
    assert got == {t["deep"], t["tech"], t["cost"], t["notes"]} and asked.count("links") == 1
    monkeypatch.undo()
    assert got == set(h.owned_directly(t["vol1"])) | set(h.owned_directly(t["vol2"]))
    assert read(h, t["deep"])["title"] == "Annexes" and folder and h.owned_by_any([]) == []
