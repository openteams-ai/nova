"""The organization's logo: set by a policy owner, kept in GridFS, served to members, shown in the mark top left."""

import hashlib
import struct
import zlib

import pytest

from conftest import M
from nova.hub import Denied, Invalid
from nova.web import prefix as pfx
from nova.web.server import App

SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><rect width="10" height="10"/></svg>'


def png(size: int = 2, extra: int = 0) -> bytes:
    """A tiny PNG made here (a solid square), ``extra`` bytes of padding in a text chunk to size it."""
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    rows = b"".join(b"\x00" + b"\x20\x40\x80" * size for _ in range(size))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + (chunk(b"tEXt", b"pad\x00" + b"x" * extra) if extra else b"")
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def bearer(hub, mid) -> dict:
    return {"authorization": "Bearer " + hub.issue_token(M(hub, mid), mid, "test")}


def upload(app, headers, data: bytes, name="mark.png", field="logo"):
    boundary = "xBOUNDARYx"
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{name}\"\r\n"
            f"Content-Type: application/octet-stream\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
    return app.handle("POST", "/settings/organization/logo",
                      {**headers, "content-type": f"multipart/form-data; boundary={boundary}"}, body)


@pytest.fixture
def app(hub):
    return App(hub, dev=True)


def test_only_a_policy_owner_sets_the_logo(hub):
    with pytest.raises(Denied):
        hub.set_organization_logo(M(hub, "jo"), png(), "a.png")
    with pytest.raises(Denied):
        hub.set_organization_logo(M(hub, "jo"), None)
    assert not hub.organization.get("logo")


def test_the_logo_is_checked_by_its_bytes_and_size(hub):
    rana = M(hub, "rana")
    for bad in (b"", b"GIF89a" + b"\0" * 20, b"plain text, not a picture", b"\xff\xfe<\0s\0v\0g\0>\0",
                b"<html><svg xmlns='http://www.w3.org/2000/svg'></svg></html>", b"<svg><unclosed>",
                b'<svg xmlns="http://www.w3.org/2000/svg"/>' + b" " * 10 + b"<svg/>"):
        with pytest.raises(Invalid):
            hub.set_organization_logo(rana, bad, "x.png")
    with pytest.raises(Invalid, match="at most 512 KB"):
        hub.set_organization_logo(rana, png(extra=512 * 1024), "big.png")
    for doc in (b'<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "x"><svg xmlns="http://www.w3.org/2000/svg"/>',
                b'<?xml version="1.0"?><!doctype svg><svg xmlns="http://www.w3.org/2000/svg"/>',
                b'<?xml version="1.0"?><!ENTITY x "y"><svg xmlns="http://www.w3.org/2000/svg">&x;</svg>'):
        with pytest.raises(Invalid, match="DOCTYPE"):
            hub.set_organization_logo(rana, doc, "x.svg")
    assert not hub.organization.get("logo") and hub.db.file_ids() == [
        f for f in hub.db.file_ids() if not f.startswith("logo-")]


def test_the_content_decides_the_type_not_the_name(hub):
    rana = M(hub, "rana")
    jpeg = b"\xff\xd8\xff\xe0" + b"\0" * 20
    webp = b"RIFF\x1a\0\0\0WEBPVP8 " + b"\0" * 20
    for data, ctype in ((png(), "image/png"), (jpeg, "image/jpeg"), (webp, "image/webp"), (SVG, "image/svg+xml"),
                        (b"\xef\xbb\xbf<?xml version='1.0'?>" + SVG, "image/svg+xml")):
        hub.set_organization_logo(rana, data, "whatever.txt")
        assert hub.organization["logo"]["content_type"] == ctype
        assert hub.organization_logo()[0] == data


def test_a_set_logo_is_in_the_mark_and_served_with_its_headers(hub, app):
    rana, jo = bearer(hub, "rana"), bearer(hub, "jo")
    assert app.handle("GET", "/organization/logo", jo, b"")[0] == 404
    data = png()
    status, _, page = upload(app, rana, data)
    assert status == 200 and b"The logo is set." in page
    sha = hashlib.sha256(data).hexdigest()
    logo = hub.organization["logo"]
    assert logo["sha256"] == sha and logo["content_type"] == "image/png" and logo["set_by"] == "rana" and logo["set_at"]
    assert hub.db.get_file(logo["file"])[0] == data
    home = app.handle("GET", "/", jo, b"")[2].decode()
    img = f'<span class="mark logo-img"><img src="/organization/logo?v={sha[:12]}" alt="" width="24" height="24"></span>'
    assert img in home and '<span class="mark">' not in home
    status, h, body = app.handle("GET", f"/organization/logo?v={sha[:12]}", jo, b"")
    assert status == 200 and body == data and h["Content-Type"] == "image/png"
    assert h["X-Content-Type-Options"] == "nosniff" and h["ETag"] == f'"{sha}"' and h["Cache-Control"] == "no-cache"
    assert h["Content-Security-Policy"] == "default-src 'none'; style-src 'unsafe-inline'; sandbox"
    again = app.handle("GET", "/organization/logo", {**jo, "if-none-match": f'"{sha}"'}, b"")
    assert again[0] == 304 and again[2] == b""
    assert app.handle("GET", "/organization/logo", {}, b"")[0] in (401, 403, 303)   # for members only
    # the settings pages show it too, and the settings page offers to replace or remove it
    page = app.handle("GET", "/settings/organization", rana, b"")[2].decode()
    assert img in page and "Remove the logo" in page and "Replace the logo" in page


def test_the_web_refuses_what_the_hub_refuses_and_a_member_who_is_not_an_owner(hub, app):
    rana, jo = bearer(hub, "rana"), bearer(hub, "jo")
    assert upload(app, jo, png())[0] == 403
    status, _, page = upload(app, rana, b"not a picture", "x.png")
    assert status == 422 and b"PNG, JPEG, WebP or SVG" in page
    status, _, page = upload(app, rana, png(extra=600 * 1024))
    assert status == 422 and b"at most 512 KB" in page
    status, _, page = upload(app, rana, b'<!DOCTYPE svg><svg xmlns="http://www.w3.org/2000/svg"/>', "x.svg")
    assert status == 422 and b"DOCTYPE" in page
    assert upload(app, rana, b"", "x.png")[0] == 422
    assert not hub.organization.get("logo")
    assert app.handle("POST", "/settings/organization/logo",
                      {**jo, "content-type": "application/x-www-form-urlencoded"}, b"remove=1")[0] == 403


def test_removing_the_logo_returns_the_code_and_deletes_the_file(hub, app):
    rana, jo = bearer(hub, "rana"), bearer(hub, "jo")
    upload(app, rana, png())
    fid = hub.organization["logo"]["file"]
    assert hub.db.file_meta(fid) is not None
    status, _, page = app.handle("POST", "/settings/organization/logo",
                                 {**rana, "content-type": "application/x-www-form-urlencoded"}, b"remove=1")
    assert status == 200 and b"The logo is removed." in page
    assert not hub.organization.get("logo") and hub.db.file_meta(fid) is None
    home = app.handle("GET", "/", jo, b"")[2].decode()
    assert f'<span class="mark">{hub.organization_code()}</span>' in home and "logo-img" not in home
    assert app.handle("GET", "/organization/logo", jo, b"")[0] == 404
    assert hub.set_organization_logo(M(hub, "rana"), None) == hub.organization   # nothing to remove: nothing happens


def test_a_changed_logo_is_tracked_with_the_old_and_new_digest_and_the_old_file_goes(hub):
    rana = M(hub, "rana")
    one, two = png(2), png(3)
    hub.set_organization_logo(rana, one, "one.png")
    first = hub.organization["logo"]["file"]
    hub.set_organization_logo(rana, one, "one.png")   # the same picture again: not a change
    hub.set_organization_logo(rana, two, "two.png")
    assert hub.db.file_meta(first) is None and hub.db.file_meta(hub.organization["logo"]["file"]) is not None
    hub.set_organization_logo(rana, None)
    changes = [x["data"]["changed"]["logo"] for x in hub.db.events.find({"action": "organization.changed"}, sort=[("seq", 1)])
               if "logo" in x["data"]["changed"]]
    sha = lambda b: hashlib.sha256(b).hexdigest()  # noqa: E731
    assert changes == [{"from": None, "to": sha(one)}, {"from": sha(one), "to": sha(two)}, {"from": sha(two), "to": None}]


def test_the_logo_is_not_something_the_settings_form_can_change(hub):
    with pytest.raises(Invalid):
        hub.set_organization(M(hub, "rana"), {"logo": {"file": "x"}})
    hub.set_organization_logo(M(hub, "rana"), png())
    hub.set_organization(M(hub, "rana"), {"phone": "902-555-0100"})   # other settings leave it be
    assert hub.organization["logo"]["sha256"] == hashlib.sha256(png()).hexdigest()


# ------------------------------------------------------------------------------------------ in Tapas mode
PREFIX = "/u/owner/nova"


@pytest.fixture
def tapas_app(hub, monkeypatch, tapas_runtime):
    monkeypatch.setenv("NOVA_AUTH", "tapas")
    monkeypatch.setenv("NOVA_PUBLIC_URL", "https://apps.example.org" + PREFIX)
    pfx.forget()
    yield App(hub, dev=True)
    pfx.forget()


def test_the_logo_address_carries_the_apps_prefix_in_tapas_mode(hub, tapas_app):
    hub.set_organization_logo(M(hub, "rana"), png())
    sha = hub.organization["logo"]["sha256"]
    member = M(hub, "jo")["id"]
    hub.db.members.set(member, {"external_id": f"{member}-0a1b2c3d"})
    headers = {"x-tapas-id": f"{member}-0a1b2c3d", pfx.PEER_HEADER: "10.1.2.3", pfx.HEADER: PREFIX}
    status, _, page = tapas_app.handle("GET", "/board", headers, b"")
    assert status == 200
    assert f'<img src="{PREFIX}/organization/logo?v={sha[:12]}" alt="" width="24" height="24">' in page.decode()
    status, h, body = tapas_app.handle("GET", "/organization/logo", headers, b"")
    assert status == 200 and body == png() and h["Content-Type"] == "image/png"
