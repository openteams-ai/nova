"""The vendored scripts (nova/web/vendor): the code editor of the action pages (docs/plans/actions-editor.md, Phase C1).

The bundle is built offline from a lockfile (scripts/codemirror/build.sh) and checked in; the README beside it says what
is in it and its sha256, and a page loads it only when it asks."""
import hashlib
import re
from pathlib import Path

from conftest import M
from nova.web import assets
from nova.web.server import App

VENDOR = Path(assets.__file__).parent / "vendor"
LOCK = Path(__file__).resolve().parent.parent / "scripts" / "codemirror"


def get(app, hub, path):
    return app.handle("GET", path, {"cookie": f"nova_as={M(hub, 'jo')['id']}"}, b"")


def test_the_bundle_is_the_file_the_readme_names():
    text = (VENDOR / "README.md").read_text()
    said = re.search(r"^sha256: ([0-9a-f]{64})$", text, re.M)
    assert said and said.group(1) == hashlib.sha256((VENDOR / "codemirror.js").read_bytes()).hexdigest()


def test_every_package_in_the_bundle_has_its_license_text():
    """Every package the lockfile installs for the bundle (not the build tool) has its own section, with its MIT text."""
    import json
    lock = json.loads((LOCK / "package-lock.json").read_text())["packages"]
    text = (VENDOR / "LICENSE").read_text()
    sections = dict(re.findall(r"^=== (\S+ \S+) MIT\n(.*?)(?=^=== |\Z)", text, re.M | re.S))
    wanted = {f"{path.rpartition('node_modules/')[2]} {p['version']}"
              for path, p in lock.items() if path and not p.get("dev")}
    assert wanted and wanted == set(sections)
    for name, body in sections.items():
        assert "Permission is hereby granted" in body, name


def test_the_readme_lists_the_versions_the_lockfile_pins():
    import json
    lock = json.loads((LOCK / "package-lock.json").read_text())["packages"]
    readme = (VENDOR / "README.md").read_text()
    for name in json.loads((LOCK / "package.json").read_text())["dependencies"]:
        assert f"| {name} | {lock['node_modules/' + name]['version']} |" in readme, name


def test_the_package_pins_are_exact():
    import json
    pins = json.loads((LOCK / "package.json").read_text())
    for name, version in {**pins["dependencies"], **pins["devDependencies"]}.items():
        assert re.fullmatch(r"\d+\.\d+\.\d+", version), (name, version)


def test_the_bundle_is_served_with_a_long_cache_and_is_in_the_package_data():
    import tomllib
    pyproject = tomllib.loads((Path(__file__).resolve().parent.parent / "pyproject.toml").read_text())
    assert "vendor/*" in pyproject["tool"]["setuptools"]["package-data"]["nova.web"]
    assert assets.vendor_url("codemirror.js").startswith("/static/vendor/codemirror.js?v=")


def test_the_route_serves_the_script_and_nothing_else_from_the_folder(hub):
    app = App(hub, dev=True)
    status, headers, body = get(app, hub, "/static/vendor/codemirror.js")
    assert status == 200 and body == (VENDOR / "codemirror.js").read_bytes()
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
