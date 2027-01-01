"""Where files are converted has one answer (#771): an address given on the Collabora connector's page is the one reading office
files and filling templates use, as one set on the server always was. The converter is a stand-in: nothing here needs a
Collabora."""
import pytest

from conftest import M
from nova import filetext
from nova.integrations import convert
from test_collabora_connector import _remove
from test_filetext_convert import ODS, Fake

ENV = ("NOVA_COLLABORA_URL", "NOVA_COLLABORA_DISCOVERY_URL", "NOVA_COLLABORA_CONVERT_URL")


@pytest.fixture
def fakes(monkeypatch):
    for name in ENV:
        monkeypatch.delenv(name, raising=False)
    made = []

    def make():
        made.append(Fake({"ods": ODS}))
        return made[-1]
    yield make
    for f in made:
        f.close()


def _given(hub, **settings):
    """The connector installed with these settings, as given on its page."""
    hub.approve_module_code(M(hub, "amara"), "collabora")
    hub.set_connector_settings(M(hub, "rana"), "collabora", settings)
    hub.install_module(M(hub, "rana"), "collabora")


def test_the_address_on_the_connector_s_page_reads_office_files(hub, fakes):
    server = fakes()
    assert convert.convert_url() is None and not filetext.converted_to("Budget.xls")
    _given(hub, server=server.url)
    assert convert.convert_url() == server.url
    assert "Paint" in filetext.text_of(b"BIFF-bytes-of-an-xls", "Budget.xls")
    assert [r["path"] for r in server.requests] == ["/cool/convert-to/ods"]
    _remove(hub, "collabora")
    assert convert.convert_url() is None


def test_the_address_nova_asks_at_is_used_over_the_browser_s(hub, fakes):
    _given(hub, server="http://office.localhost:1", discovery=fakes().url + "/")
    assert convert.convert_url().startswith("http://127.0.0.1:") and not convert.convert_url().endswith("/")


@pytest.mark.parametrize("name", ["NOVA_COLLABORA_URL", "NOVA_COLLABORA_DISCOVERY_URL", "NOVA_COLLABORA_CONVERT_URL"])
def test_what_the_server_sets_wins(hub, fakes, monkeypatch, name):
    _given(hub, server=fakes().url)
    if name == "NOVA_COLLABORA_DISCOVERY_URL":
        monkeypatch.setenv("NOVA_COLLABORA_URL", "http://office.localhost:2")
    monkeypatch.setenv(name, "http://server.localhost:3")
    assert convert.convert_url() == "http://server.localhost:3"
