"""A chat shows a person its answer as it stands, so where Nova has an address of its own (``NOVA_PUBLIC_URL``) every address it gives a
chat is whole (#790), and it takes such an address back. Without one, addresses are paths, as before."""
import pytest

from nova import mcp, mcp_address
from conftest import M
from test_mcp import enable
from test_mcp_listing import rpc

AT = "https://nova.example.test/u/pat/nova"


@pytest.fixture
def public(monkeypatch):
    monkeypatch.setenv("NOVA_PUBLIC_URL", AT + "/")


def tool(hub, name: str, args: dict, sid: str = "core") -> dict:
    return rpc(hub, "tools/call", {"name": name, "arguments": args}, sid)


def read_page(hub, what: str, of: str = "") -> dict:
    return tool(hub, "read_page", {"what": what, **({"of": of} if of else {})})


def test_an_answer_gives_whole_addresses_and_takes_them_back(hub, public):
    enable(hub, "core")
    got = read_page(hub, "settings")["structuredContent"]
    assert got["link"] == AT + "/settings"
    said = read_page(hub, "settings")["content"][0]["text"]
    assert AT + "/settings." in said and " /settings" not in said
    pages = read_page(hub, "address")["structuredContent"]["rows"]
    assert all(r["address"].startswith(AT + "/") for r in pages)
    page = read_page(hub, "address", AT + "/settings/setup")["structuredContent"]
    assert page["link"] == AT + "/settings/setup" and f"({AT}/team)" in page["rows"][0]["page"]


def test_an_address_of_another_host_is_not_taken(hub, public):
    enable(hub, "core")
    for of in ("https://elsewhere.example.test/team", "//elsewhere.example.test/team", AT + ".elsewhere.example.test/team"):
        got = read_page(hub, "address", of)
        assert got["isError"] and "not this Nova's" in got["content"][0]["text"], of
    assert mcp_address.record_of("https://elsewhere.example.test/records/Customer/c-1").startswith("https://")


def test_a_record_is_asked_for_by_its_whole_address(hub, public):
    enable(hub, "organization")
    enable(hub, "core")
    ref = tool(hub, "search_customer", {}, "organization")["structuredContent"]["records"][0]["ref"]
    at = f"{AT}/records/{ref}"
    for of in (ref, at, at + "?tab=history#v1"):
        assert not tool(hub, "read_customer", {"id": of}, "organization")["isError"], of
        assert not read_page(hub, "version", of)["isError"], of
    other = tool(hub, "read_customer", {"id": f"https://elsewhere.example.test/records/{ref}"}, "organization")
    assert other["isError"]


def test_what_a_record_holds_stays_as_written(public):
    result = {"content": [{"type": "text", "text": "waits on /define/together/set-1; see /define/together/set-10"}],
              "structuredContent": {"link": "/define/together/set-1", "record": {"link": "/settings"},
                                    "to_approve": {"link": "/records/Drawing/d-1"}, "results": [{"link": "//elsewhere.example.test/x"}]},
              "isError": False}
    got = mcp_address.answered(result)
    data = got["structuredContent"]
    assert data["link"] == AT + "/define/together/set-1" and data["to_approve"]["link"] == AT + "/records/Drawing/d-1"
    assert data["record"] == {"link": "/settings"} and data["results"] == [{"link": "//elsewhere.example.test/x"}]
    assert got["content"][0]["text"] == f"waits on {AT}/define/together/set-1; see /define/together/set-10"
    assert result["structuredContent"]["link"] == "/define/together/set-1"   # the result given is not changed


def test_without_a_public_address_they_are_paths(hub, monkeypatch):
    monkeypatch.delenv("NOVA_PUBLIC_URL", raising=False)
    enable(hub, "core")
    assert read_page(hub, "settings")["structuredContent"]["link"] == "/settings"
    assert read_page(hub, "address")["structuredContent"]["rows"][0]["address"] == "/team"
    page = read_page(hub, "address", "/settings/setup")["structuredContent"]
    assert page["link"] == "/settings/setup" and "(/team)" in page["rows"][0]["page"]
