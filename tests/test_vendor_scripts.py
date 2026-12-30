"""The vendored scripts (nova/web/vendor): the code editor of the action pages (docs/plans/actions-editor.md, Phase C1) and
the node graph of the workflow pages.

Each bundle is built offline from a lockfile (scripts/<name>/build.sh) and checked in; the README beside them says what
is in each and its sha256, and a page loads one only when it asks."""
import hashlib
import json
import re
import tomllib
from pathlib import Path

import pytest

from conftest import M
from nova.web import assets
from nova.web.server import App

VENDOR = Path(assets.__file__).parent / "vendor"
SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
BUNDLES = {"codemirror.js": SCRIPTS / "codemirror", "drawing.js": SCRIPTS / "drawing", "nodegraph.js": SCRIPTS / "nodegraph"}
# the licenses a bundled package may have, each with words its text must hold
LICENSES = {"MIT": "Permission is hereby granted", "ISC": "Permission to use, copy, modify",
            "BSD-3-Clause": "Redistribution and use", "Unlicense": "free and unencumbered software released into the public domain"}


def locked(folder: Path) -> dict:
    return json.loads((folder / "package-lock.json").read_text())["packages"]


def get(app, hub, path):
    return app.handle("GET", path, {"cookie": f"nova_as={M(hub, 'jo')['id']}"}, b"")


def test_every_vendored_script_is_one_of_those_checked_here():
    assert set(assets.VENDOR_SCRIPTS) == set(BUNDLES) == {p.name for p in VENDOR.glob("*.js")}


@pytest.mark.parametrize("name", BUNDLES)
def test_the_bundle_is_the_file_the_readme_names(name):
    text = (VENDOR / "README.md").read_text()
    said = re.findall(rf"^sha256 \({re.escape(name)}\): ([0-9a-f]{{64}})$", text, re.M)
    assert said == [hashlib.sha256((VENDOR / name).read_bytes()).hexdigest()]


def test_every_package_in_a_bundle_has_its_license_text():
    """Every package a lockfile installs for its bundle (not the build tool) has its own section, with its license's text."""
    text = (VENDOR / "LICENSE").read_text()
    found = re.findall(r"^=== (\S+ \S+) (\S+)\n(.*?)(?=^=== |\Z)", text, re.M | re.S)
    wanted = {f"{path.rpartition('node_modules/')[2]} {p['version']}"
              for folder in BUNDLES.values() for path, p in locked(folder).items() if path and not p.get("dev")}
    assert wanted and wanted == {name for name, _, _ in found}
    for name, kind, body in found:
        assert LICENSES[kind] in body, (name, kind)
    said = {f"{path.rpartition('node_modules/')[2]} {p['version']}": p["license"]
            for folder in BUNDLES.values() for path, p in locked(folder).items() if path and p.get("license")}
    for name, kind, _ in found:
        assert said.get(name, kind) == kind, (name, kind)  # the section says the license the package says


@pytest.mark.parametrize("name", BUNDLES)
def test_the_readme_lists_the_versions_the_lockfile_pins(name):
    readme = (VENDOR / "README.md").read_text()
    lock = locked(BUNDLES[name])
    for package in json.loads((BUNDLES[name] / "package.json").read_text())["dependencies"]:
        assert f"| {package} | {lock['node_modules/' + package]['version']} |" in readme, package


@pytest.mark.parametrize("name", BUNDLES)
def test_the_package_pins_are_exact(name):
    pins = json.loads((BUNDLES[name] / "package.json").read_text())
    for package, version in {**pins["dependencies"], **pins["devDependencies"]}.items():
        assert re.fullmatch(r"\d+\.\d+\.\d+", version), (package, version)


@pytest.mark.parametrize("name", BUNDLES)
def test_the_bundle_is_served_with_a_long_cache_and_is_in_the_package_data(name):
    pyproject = tomllib.loads((Path(__file__).resolve().parent.parent / "pyproject.toml").read_text())
    assert "vendor/*" in pyproject["tool"]["setuptools"]["package-data"]["nova.web"]
    assert assets.vendor_url(name).startswith(f"/static/vendor/{name}?v=")


def test_the_route_serves_the_scripts_and_nothing_else_from_the_folder(hub):
    app = App(hub, dev=True)
    for name in BUNDLES:
        status, headers, body = get(app, hub, f"/static/vendor/{name}")
        assert status == 200 and body == (VENDOR / name).read_bytes()
        assert headers["Content-Type"].startswith("text/javascript") and "max-age=31536000" in headers["Cache-Control"]
    assert get(app, hub, "/static/vendor/LICENSE")[0] == 404
    assert b"NovaCodeMirror" not in get(app, hub, "/static/vendor/..%2fcodemirror.js")[2]


def test_a_page_loads_a_vendored_script_only_when_it_asks(hub):
    app = App(hub, dev=True)
    plain = get(app, hub, "/board")[2].decode()
    assert "/static/vendor/" not in plain
    asked = app.layout({"me": None}, "Editor", "<p>x</p>", scripts=("codemirror.js",))
    assert asked.count("/static/vendor/codemirror.js?v=") == 1
    assert "/static/vendor/" not in app.layout({"me": None}, "Editor", "<p>x</p>")


def test_the_workflow_s_page_and_its_editor_load_the_node_graph_and_other_pages_do_not(hub):
    app = App(hub, dev=True)
    owner = next(m["id"] for m in hub.members("person") if hub.is_policy_owner(m))
    wf = hub.workflows()[0]["workflow"].id

    def page(path):
        status, _, body = app.handle("GET", path, {"cookie": f"nova_as={owner}"}, b"")
        assert status == 200, path
        return body.decode()

    for path in (f"/workflows/{wf}", f"/workflows/{wf}/edit", "/workflows/new"):
        assert page(path).count("/static/vendor/nodegraph.js?v=") == 1, path
    for path in ("/records/WorkflowDefinition", "/board"):
        assert "nodegraph.js" not in page(path), path
