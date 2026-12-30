"""An export of a list, of a customer's file or of the whole organization, and the access report, say one line about limits (#762,
``export.limits_line``): that records limited to other people may be missing, or, to somebody who is on every limit, that none is. It goes by
who asks and never by what is asked for, and an organization in which nobody has ever set a limit has none. The repair workshop: Amara, Rana
and Jo are policy owners here, and an invented customer and another are limited."""
import json
import re
import types
import urllib.parse

import pytest

from conftest import M
from dmstree import in_force, link, ref
from nova import cli, export, importer, limits
from nova.limits import CHANGE, SEE
from nova.web.server import App
from test_limits_files import opened_up
from test_record_page import _ellen

NOVA = {"id": "hub", "kind": "automation", "name": "Nova"}
KIT = {"id": "Kit", "label": "Kit", "plural": "Kits", "key": "KIT", "scheme": "workshop-demographics", "title": "{name}",
       "field": [{"name": "name", "required": True},
                 {"name": "bom", "type": "table", "label": "Made of", "column": [
                     {"name": "part", "type": "reference", "target": ["Kit"], "rel": "made-of", "required": True, "graph": {"down": "Has", "up": "In"}}]}]}
NONE, MAY, ALL = "", "Records limited to other people may be missing from this {}.", \
    "As far as limits go, this {} is complete: no record is missing because it is limited to other people."
SAID = re.compile(r"(?:Records limited to other people|As far as limits go)[^<\"\r\n]*?\.")


@pytest.fixture
def shop(hub):
    """``(hub, Ellen's file, two other customers, a kit made of another)``."""
    ellen = _ellen(hub)
    hub.authz.write([("organization:main", "policy_owner", "member:jo")])
    in_force(hub, KIT)
    bolt = hub.create_record(M(hub, "jo"), "Kit", {"name": "A bolt"})
    kit = ref(hub.create_record(M(hub, "jo"), "Kit", {"name": "A bench", "bom": [{"part": link(bolt)}]}))
    others = [r for x in hub.records.search("Customer", limit=None) if (r := ref(x)) != ellen][:2]
    assert not limits.ever(hub) and len(others) == 2 and all(hub.is_policy_owner(M(hub, m)) for m in ("amara", "rana", "jo"))
    return hub, ellen, others, kit


def exports(hub, who: str, ellen: str, kit: str, types_=("Customer", "Kit")) -> dict[str, list[str]]:
    """What each export says of limits to ``who``, and each page that offers one."""
    app, me, out = App(hub, dev=True), M(hub, who), {}

    def asked(url: str) -> None:
        code, _, body = app.handle("GET", url, {"cookie": f"nova_as={who}"}, b"")
        assert code == 200, (url, code)
        out[url] = SAID.findall(opened_up(body))
    lists = [f"/records/{t}/export{more}" for t in types_ for more in (
        "", "?format=csv", "?format=ods", "?format=xlsx", "?format=print", "?all=1&format=csv", "?q=zzz&format=csv")]
    for url in [*lists, *(f"/api/records/{t}/$export" for t in types_), f"/records/{kit}/trace?graph=bom.*.part&way=down", f"/api/records/{ellen}/$everything",
                *(f"/customers/{ellen.partition('/')[2]}/export{f}" for f in ("", "?format=json", "?format=odt", "?format=docx", "?format=print")),
                *(f"/search/advanced/export?q={urllib.parse.quote(q)}{f}" for q in ("type = Customer", 'text ~ "zzz"')
                  for f in ("", "&format=csv", "&format=ods", "&format=xlsx", "&format=print")),
                f"/access?subject={ellen}", f"/access?subject={ellen}&format=csv"]:
        asked(url)
    for fmt in ("ndjson", "csv"):
        files, manifest = export.everything(hub, me, fmt)
        out[f"everything, {fmt}"] = [manifest["note"]] if "note" in manifest else []
        assert json.loads(files["manifest.json"]).get("note") == manifest.get("note")
        assert SAID.findall(b"\n".join(x for name, x in files.items() if name != "manifest.json").decode()) == []   # (the manifest says it for all of them)
    return out


def says(line: str, got: dict[str, list[str]]) -> dict[str, list[str]]:
    """The exports that say something else than ``line``, once."""
    return {url: found for url, found in got.items() if found != ([line.format("report" if url.startswith("/access") else "export")] if line else [])}


def test_every_export_and_the_access_report_say_one_line_by_who_is_on_which_limits(shop):
    hub, ellen, (one, other), kit = shop
    at = (ellen, kit)
    assert says(NONE, exports(hub, "jo", *at)) == {}
    hub.write_limit(NOVA, one, SEE, ["amara", "rana"], [])
    hub.write_limit(NOVA, other, SEE, ["amara"], [])
    assert {who: says(line, exports(hub, who, *at)) for who, line in (("amara", ALL), ("rana", MAY), ("jo", MAY))} == {"amara": {}, "rana": {}, "jo": {}}


def test_the_line_is_the_same_whether_or_not_something_that_was_asked_for_is_limited(shop):
    """It is about nothing that is asked for: with one kit limited, or another customer, or Ellen's own file, or a record that is not there."""
    hub, ellen, (one, _), kit = shop
    for r in (hub.create_record(M(hub, "jo"), "Kit", {"name": "A lock"}), one):
        hub.write_limit(NOVA, r if isinstance(r, str) else ref(r), SEE, ["amara"], [])
        assert says(MAY, exports(hub, "jo", ellen, kit)) == {}
        hub.take_limit_off(NOVA, r if isinstance(r, str) else ref(r), SEE)
    hub.write_limit(NOVA, ellen, SEE, ["amara"], [])
    page = lambda r: App(hub, dev=True).handle("GET", f"/access?subject={r}", {"cookie": "nova_as=jo"}, b"")[2].decode().replace(r, "IT")   # noqa: E731
    got = [re.sub(r'name="_(?:form|submit)" value="[^"]*"', "", page(r)) for r in (ellen, "Customer/none-by-this-id")]
    assert [SAID.findall(x) for x in got] == [[MAY.format("report")]] * 2 and ["No one has opened or changed this file" in x for x in got] == [True] * 2


def test_no_number_beside_a_file_counts_what_a_limit_keeps_from_its_reader(shop):
    """``X-Left-Out`` says that there is something the reader may not read for another reason, and it is the same once some of the rest is limited: a customer's
    file, a list of all there is, and what a kit is made of. So is what the track keeps of the export, and the manifest of all there is."""
    hub, ellen, _, kit = shop
    app, jo = App(hub, dev=True), M(hub, "jo")
    asks = {"file": f"/api/records/{ellen}/$everything", "list": "/records/Kit/export?all=1&format=csv", "trace": f"/records/{kit}/trace?graph=bom.*.part&way=down"}

    def numbers() -> tuple[dict, dict, list]:
        out, left = {}, {}
        for what, url in asks.items():
            code, headers, _ = app.handle("GET", url, {"cookie": "nova_as=jo"}, b"")
            assert code == 200
            out[what] = int(headers["X-Records"])
            left[what] = hub.db.events.find_one({"action": "records.exported"}, sort=[("seq", -1)])["data"]["left_out"]
            assert headers["X-Left-Out"] == ("1" if left[what] else "0")   # that there are some, not how many
        return out, left, export.everything(hub, jo)[1]["left_out"]
    had, left, manifest = numbers()
    assert left["file"] > 0 and left["list"] == left["trace"] == 0 and manifest
    mine = next(ref(x) for x in export.gather(hub, jo, ellen)[0] if ref(x) != ellen)
    for r in (mine, hub.records.read(*kit.split("/", 1))["bom"][0]["part"]["reference"]):
        hub.write_limit(NOVA, r, SEE, ["amara"], [])
    now, still, same = numbers()
    assert (still, same) == (left, manifest) and all(now[k] < had[k] for k in asks), (had, now, left, still)


def test_who_is_on_every_limit_there_is(shop):
    hub, ellen, (one, other), _ = shop
    on = lambda who, **more: hub.reach({**M(hub, who), **more}).on_every_limit()   # noqa: E731
    hub.write_limit(NOVA, one, CHANGE, ["amara"], [])   # (it keeps nobody from seeing anything)
    assert on("jo") and export.limits_line(hub, M(hub, "jo")) == ALL.format("export")
    hub.write_limit(NOVA, one, SEE, ["amara"], ["workshop-front-desk"])
    assert on("jo") and on("amara") and not on("rana")   # by a group, by name, by neither
    assert not on("jo", status="off") and not on("amara", status="off")   # nobody is who can't sign in, by a group or by name
    assert not hub.reach(None).on_every_limit() and hub.reach(NOVA).on_every_limit()
    hub.write_limit(NOVA, other, SEE, ["amara"], [])
    assert on("amara") and not on("jo")                  # on one of the two
    hub.take_limit_off(NOVA, other, SEE)
    assert on("jo") and not on("rana")


def test_nothing_is_said_of_limits_until_there_is_one_also_where_that_is_not_known_yet(shop):
    """Nova looks as it opens whether a limit was ever set, and until then asks of each. Once there was one the line stays, also with none left."""
    hub, _, (one, _), _ = shop
    line = lambda: export.limits_line(hub, M(hub, "jo"))   # noqa: E731
    hub.db.set_setting(limits.EVER, None)
    hub._defs_reset()
    assert limits.ever(hub) and line() == ""
    hub.write_limit(NOVA, one, SEE, ["amara"], [])
    assert line() == MAY.format("export")
    hub.take_limit_off(NOVA, one, SEE)
    assert line() == ALL.format("export")


def test_the_row_about_limits_is_no_record_to_an_import(shop):
    hub, _, (one, _), _ = shop
    hub.write_limit(NOVA, one, SEE, ["amara"], [])
    sheet = types.SimpleNamespace(format="csv", header=["id"])
    for who, line in (("jo", MAY), ("amara", ALL)):
        made = export.records_list(hub, M(hub, who), "Customer", "csv")
        rows = importer.read_rows(sheet, made.body)
        assert made.body.decode().splitlines()[-1].strip('"') == line.format("export")
        assert len(rows) == made.count and all(cells["id"] for _, cells in rows)


@pytest.mark.parametrize("line", sorted(export.LIMITS_LINES))
def test_an_import_leaves_that_row_out_wherever_a_spreadsheet_put_it(line):
    """Sorted among the others, and with the empty cells a spreadsheet saves beside it. A record that is called so has more than that in its row."""
    rows = importer.read_rows(types.SimpleNamespace(format="csv", header=["name", "id"]), f'name,id\nA crate,1\n"{line}",\n,\nA box,2\n"{line}",3\n'.encode())
    assert rows == [("2", {"name": "A crate", "id": "1"}), ("5", {"name": "A box", "id": "2"}), ("6", {"name": line, "id": "3"})]


@pytest.mark.parametrize("asked", [["--all"], ["--type", "Customer"]], ids=["everything", "a type"])
def test_the_command_that_exports_says_the_line_after_what_it_wrote(shop, monkeypatch, capsys, tmp_path, asked):
    hub, _, (one, _), _ = shop
    monkeypatch.setattr(cli, "build_hub", lambda args: hub)

    def said(who: str, to: str) -> list[str]:
        cli.main(["export", "--as", who, *asked, "--out", str(tmp_path / to)])
        out = capsys.readouterr().out.splitlines()
        assert out[0].startswith("exported ")
        return out[1:]
    assert said("jo", "before.csv") == []
    hub.write_limit(NOVA, one, SEE, ["amara"], [])
    assert (said("jo", "jo.csv"), said("amara", "amara.csv")) == ([MAY.format("export")], [ALL.format("export")])
