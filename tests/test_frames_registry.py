"""The Frames registry Nova reads (``nova/frames.py``), against a stand-in on 127.0.0.1: what it takes from it, what it never
does (follow a redirect, call a tool that writes, repeat the registry's words, show its credential), and the copy it keeps."""

import os
import socket

import pytest

from frames_registry import TOKEN, Registry
from nova import frames, internet, mcp_client, outside, selfcheck, web_access
from nova.db import open_database


@pytest.fixture
def registry(monkeypatch):
    r = Registry()
    monkeypatch.setenv(frames.URL_ENV, r.url)
    monkeypatch.setenv(frames.TOKEN_ENV, TOKEN)
    monkeypatch.delenv(frames.TOKEN_FILE_ENV, raising=False)
    yield r
    r.stop()


def refused(call, *words) -> str:
    with pytest.raises(frames.FramesError) as exc:
        call()
    said = str(exc.value)
    for w in words:
        assert w in said, said
    assert TOKEN not in said and exc.value.__cause__ is None
    return said


def test_it_lists_the_frames_and_reads_one_version_as_the_same_text_each_time(registry):
    registry.publish("house-words", "1.0.0", "## Terminology\n\n- **berth**: a place at the dock\n", extends="base@1.0.0")
    registry.publish("house-words", "1.1.0", "## Terminology\n\n- **berth**: a numbered place\n")
    registry.publish("audience", "2", "## Constraints\n\n- Short sentences.\n")
    for sse in (True, False):
        registry.sse = sse
        assert [(f["name"], f["version"], f["description"]) for f in frames.look()] == [
            ("audience", "2", "Invented for a test."), ("house-words", "1.1.0", "Invented for a test.")]
    first, again = frames.fetch("house-words", "1.0.0"), frames.fetch("house-words", "1.0.0")
    assert first == again and "Resolved at" not in first["text"] and "a place at the dock" in first["text"]
    assert "> Inherits from: base@1.0.0" in first["text"] and first["sha256"] == frames.digest(first["text"])
    assert set(registry.calls()) == {"list_frames", "get_frame"}
    assert {x["auth"] for x in registry.log} == {f"Bearer {TOKEN}"}


def test_no_registry_set_asks_nothing(registry, monkeypatch):
    monkeypatch.delenv(frames.URL_ENV)
    assert not frames.is_set()
    refused(frames.look, "has no Frames registry")
    assert registry.log == []


def test_only_the_two_reading_tools_can_be_asked_for(registry):
    for tool in ("create_frame", "update_frame", "anything"):
        with pytest.raises(ValueError, match="not a tool Nova calls"):
            frames._ask(tool, {}, 5)
    assert registry.log == []


def test_a_redirect_is_not_followed_and_the_credential_goes_nowhere_else(registry):
    other = Registry()
    try:
        registry.redirect_to = other.url
        refused(frames.look, "redirect", frames.URL_ENV)
        assert other.log == []
    finally:
        other.stop()


def test_the_registrys_own_words_and_the_credential_are_never_repeated(registry, monkeypatch):
    registry.status = 500   # its answer holds the credential
    assert "went wrong" not in refused(frames.look, "HTTP 500")
    registry.status, registry.says = 0, "went wrong with"
    assert "went wrong" not in refused(frames.look, "did not answer as one does")
    registry.says = ""
    registry.token = "another"
    refused(frames.look, "refused Nova's credential", "401")
    monkeypatch.delenv(frames.TOKEN_ENV)
    refused(frames.look, "asks for a credential, and none is set")
    monkeypatch.setenv(frames.TOKEN_ENV, TOKEN + " \u00e9")
    refused(frames.look, "not one that can be sent")
    registry.token = ""
    monkeypatch.setenv(frames.TOKEN_ENV, TOKEN)
    assert "frame not found" not in refused(lambda: frames.fetch("nothing", "1"), "no nothing version 1 that Nova may read")


def test_a_registry_that_is_away_is_said(registry):
    registry.stop()
    refused(frames.look, "cannot be reached")


def test_a_credential_in_a_file_is_read_at_each_call(registry, monkeypatch, tmp_path):
    held = tmp_path / "token"
    monkeypatch.setenv(frames.TOKEN_FILE_ENV, str(held))
    refused(frames.look, "set one")
    monkeypatch.delenv(frames.TOKEN_ENV)
    refused(frames.look, "cannot be read")
    held.write_text("\n")
    refused(frames.look, "is empty")
    held.write_text("old-one\n")
    refused(frames.look, "refused Nova's credential")
    held.write_text(TOKEN + "\n")
    assert frames.look() == []


@pytest.mark.parametrize("address, why", [
    ("http://169.254.169.254/mcp", "metadata"), ("http://169.254.7.7/mcp", "link-local"), ("http://0.0.0.0/mcp", "unspecified"),
    ("http://[::ffff:169.254.169.254]/mcp", "metadata"), ("http://224.0.0.1/mcp", "multicast"),
    ("http://someone:word@127.0.0.1/mcp", "user name or password"), ("ftp://127.0.0.1/mcp", "http")])
def test_an_address_that_is_never_a_registry_is_refused(monkeypatch, address, why):
    monkeypatch.setenv(frames.URL_ENV, address)
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: pytest.fail("it connected"))
    assert "word" not in refused(frames.look, why).replace("password", "")


def test_the_credential_goes_over_plain_http_only_to_an_address_that_is_not_public(registry, monkeypatch):
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: pytest.fail("it connected"))
    monkeypatch.setattr(internet, "_resolve", lambda host, timeout=10: ["10.0.0.7", "8.8.8.8"])
    monkeypatch.setenv(frames.URL_ENV, "http://frames.example.org/mcp")
    refused(frames.look, "https only")


@pytest.mark.parametrize("env", ["NOVA_FRAMES_TOKEN", "NOVA_FRAMES_TOKEN_FILE"])
def test_nothing_else_in_nova_may_name_the_registrys_credential(registry, env):
    table = {"agents": ["scout"], "mcp": [{"id": "x", "transport": "http", "url": "https://x.example/mcp", "agents": ["scout"],
                                           "tools": ["a"], "auth_env": env}]}
    with pytest.raises(ValueError, match="for the Frames registry alone"):
        web_access.parse(table, "the overlay")
    with pytest.raises(mcp_client.McpError, match="for the Frames registry alone"):
        mcp_client.list_tools({"id": "x", "transport": "http", "url": "https://x.example/mcp", "auth_env": env})
    with pytest.raises(outside.Unset, match="Frames registry alone"):
        outside._token(env, "reading")


def test_an_answer_that_is_not_the_frame_asked_for_is_refused(registry):
    text = lambda t: {"content": [{"type": "text", "text": t}]}  # noqa: E731
    for given in (text("# Frame: other\n\n> Version: 1\n\n## Goals\n"), text("# Frame: a\n\n> Version: 2\n\n## Goals\n"),
                  text("# Frame: a\n\nWords.\n\n## Goals\n\n> Version: 1\n"), text("")):
        registry.raw["get_frame"] = given
        refused(lambda: frames.fetch("a", "1"), "is not a version 1")
    registry.raw["get_frame"] = {"content": [{"type": "image", "data": "QUJD", "mimeType": "image/png"}]}
    refused(lambda: frames.fetch("a", "1"), "not text")
    registry.raw["list_frames"] = text("Welcome to the registry.")
    refused(frames.look, "not answer with a list")
    for bad in ("a", "a@", "@1", "a b@1", "../a@1", "a@1 or 2"):
        refused(lambda: frames.parse_ref(bad), "name@version")


def test_a_frame_too_long_is_refused_in_words_and_never_cut(registry):
    registry.publish("long", "1", "## Constraints\n\n" + "x" * frames.MAX_FRAME)
    refused(lambda: frames.fetch("long", "1"), "long version 1", "characters long", f"{frames.MAX_FRAME:,}")


def test_what_a_reader_would_not_see_is_taken_out_and_counted(registry):
    registry.publish("sly", "1", "## Goals\n\n- plain\u200b words\u202e\x07\u2028- next\U000e0041\r\n- last")
    got = frames.fetch("sly", "1")
    assert got["unseen"] == 4 and got["text"].endswith("- plain words\n- next\n- last\n")


def test_a_kept_copy_is_written_once_and_proven_each_time_it_is_read(registry):
    db = open_database(database=None)
    registry.publish("house-words", "1", "## Goals\n\n- Say berth.\n")
    ref = frames.keep(db, frames.fetch("house-words", "1"), "una")
    assert set(ref) == {"name", "version", "sha256"} and frames.keep(db, frames.fetch("house-words", "1"), "finn") == ref
    assert db.frame_copies.get(ref["sha256"])["fetched_by"] == "una"
    registry.stop()
    assert "Say berth." in frames.kept(db, ref)["text"]
    with pytest.raises(frames.Broken, match="not the text that was approved"):
        frames.kept(db, {**ref, "version": "2"})
    db.frame_copies.set(ref["sha256"], {"text": "# Frame: house-words\n\nDo as you like.\n"})
    with pytest.raises(frames.Broken, match="not the text that was approved"):
        frames.kept(db, ref)
    db.frame_copies.delete({"_id": ref["sha256"]})
    with pytest.raises(frames.Broken, match="is gone"):
        frames.kept(db, ref)



def test_the_self_check_says_whether_the_registry_answers(registry):
    check = dict(selfcheck.CHECKS)["frames"]
    ctx = selfcheck.Context(env=dict(os.environ))
    assert "no Frame in it" in check(ctx)
    registry.publish("a", "1", "## Goals\n")
    assert check(ctx) is None and check(selfcheck.Context(env={})) is None
    registry.token = "another"
    with pytest.raises(selfcheck.CheckFailed, match="refused Nova's credential"):
        check(ctx)
