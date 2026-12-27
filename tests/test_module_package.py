"""A module as one signed file (``nova/module_package.py``, #526): the same files make the same bytes, a package is read
only when all of it is what a trusted publisher signed, and neither building nor reading one runs its code. No database:
the keys are made here with ``openssl``, and what a stranger could send is written by hand with ``zipfile``."""

import base64
import builtins
import hashlib
import io
import json
import os
import stat
import struct
import subprocess
import tomllib
import warnings
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

from nova import cli, clock, overlay_store
from nova import module_package as mp
from nova import pack as packmod

ROOT = Path(__file__).resolve().parent.parent
MODULE = {"module": {"requires_core": "1.0", "id": "visitors", "name": "Visitor log", "version": "2.1",
                     "requires": ["dms>=24"], "libraries": ["json"]},
          "schemes": [{"id": "visitors", "name": "Visitor log", "description": "Who came."}]}
CODE = "raise RuntimeError('the code of a package ran')\n"     # so every test here also shows that it never does


# ------------------------------------------------------------------------------------------- keys, a module, a package
class Key:
    def __init__(self, folder: Path, name: str, *how: str):
        self.file = folder / f"{name}.pem"
        subprocess.run(["openssl", "genpkey", *how, "-out", str(self.file)], check=True, capture_output=True)
        self.der = subprocess.run(["openssl", "pkey", "-in", str(self.file), "-pubout", "-outform", "DER"], check=True,
                                  capture_output=True).stdout
        self.id = hashlib.sha256(self.der).hexdigest()

    def listed(self, **more) -> dict:
        return {"key": self.id, "public": base64.b64encode(self.der).decode(), **more}

    def sign(self, body: bytes, publisher="acme", **more) -> dict:
        sig = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(self.file)], input=body, check=True,
                             capture_output=True).stdout
        return {"publisher": publisher, "key": self.id, "algorithm": "RS256", "signature": base64.b64encode(sig).decode(),
                **more}


def rsa(bits: int) -> tuple:
    return "-algorithm", "RSA", "-pkeyopt", f"rsa_keygen_bits:{bits}"


@pytest.fixture(scope="module")
def keys(tmp_path_factory):
    d = tmp_path_factory.mktemp("keys")
    return {"acme": Key(d, "acme", *rsa(3072)), "other": Key(d, "other", *rsa(3072)), "short": Key(d, "short", *rsa(2048)),
            "curve": Key(d, "curve", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256")}


def listing(*ks, pid="acme", name="Acme Software", **more) -> dict:
    return {"publishers": [{"id": pid, "name": name, "keys": [k.listed(**more) for k in ks]}]}


@pytest.fixture
def trust(keys):
    return mp.trusted(listing(keys["acme"]), "the list")


def folder(top: Path, doc=None, **files) -> Path:
    d = top / "visitors"
    for path, text in {"module.json": json.dumps(doc or MODULE), "pack.py": CODE, "lib/names.py": CODE, **files}.items():
        (d / path).parent.mkdir(parents=True, exist_ok=True)
        (d / path).write_text(text)
    return d


def files_of(doc=None, **more) -> list:
    return sorted({"module.json": json.dumps(doc or MODULE).encode(), "pack.py": CODE.encode(), **more}.items())


def manifest(held, **more) -> dict:
    own = MODULE["module"]
    out = {"format": 1, "module": own["id"], **{k: own[k] for k in ("name", "version", "requires_core", "requires", "libraries")},
           "files": overlay_store.digest_of(held), "count": len(held), "size": sum(len(d) for _, d in held), **more}
    return {k: v for k, v in out.items() if v is not None}


def package(key=None, held=None, signed=None, **more) -> bytes:
    """A package written past every check of ``build``, signed by ``key`` over whatever its manifest says."""
    files = files_of() if held is None else held
    body = json.dumps(manifest(files, **more)).encode()
    return mp._zip(body, json.dumps(signed or key.sign(body)).encode() if signed or key else None, files)


def refused(data, trust, words):
    with pytest.raises(mp.Refused, match=words) as got:
        mp.read(data, trust)
    said = str(got.value)
    assert "\n" not in said and len(said) < 700, said
    return said


# ------------------------------------------------------------------------------------------- the good path
def test_a_built_package_is_read_back_whole(tmp_path, keys, trust):
    d = folder(tmp_path, **{"types/Visitor.json": '{"id": "Visitor"}', "notes/Résumé.txt": "é"})
    name, data = mp.build(d, key=keys["acme"].file, publisher="acme", source="ce031690")
    assert name == "visitors-2.1.nova-module"
    got = mp.read(data, trust)
    assert (got.folder, got.files) == overlay_store.read_folder(d)
    assert got.digest == overlay_store.digest_of(got.files) == got.manifest["files"]
    assert got.publisher == mp.Publisher("acme", "Acme Software", keys["acme"].id)
    assert got.sha256 == hashlib.sha256(data).hexdigest()
    assert got.manifest == {"format": 1, "module": "visitors", "name": "Visitor log", "version": "2.1", "requires_core": "1.0",
                            "requires": ["dms>=24"], "libraries": ["json"], "files": got.digest, "count": 5,
                            "size": sum(len(x) for _, x in got.files), "source": "ce031690"}
    assert not any(line in data for line in keys["acme"].file.read_bytes().splitlines())     # nothing of the private key


@pytest.mark.parametrize("mid", sorted(p.parent.name for p in (ROOT / "modules").glob("*/module.json")))
def test_the_modules_that_come_with_nova_are_packages_too(mid, keys, trust):
    name, data = mp.build(ROOT / "modules" / mid, key=keys["acme"].file, publisher="acme")
    got = mp.read(data, trust)
    module = packmod.load_module(mid, run_code=False)
    assert (got.folder, name) == (mid, f"{mid}-{module.version}.nova-module")
    assert [packmod.parse_require("", r)[0] for r in got.manifest["requires"]] == module.requires


def test_the_same_files_make_the_same_bytes(tmp_path):
    a, b = folder(tmp_path / "a"), folder(tmp_path / "b")
    for p in b.rglob("*"):
        os.utime(p, (1, 1))
        os.chmod(p, 0o700)
    (b / "__pycache__").mkdir()
    (b / "__pycache__" / "pack.pyc").write_bytes(b"left out")
    assert mp.build(a) == mp.build(b)
    # and on every machine and Python: a package released once is read by every Nova after
    whole = mp._zip(b"{}\n", b"[]\n", [("lib/é.py", b"x = 1\n"), ("module.json", b"{}")])
    assert hashlib.sha256(whole).hexdigest() == "302274f31c47877379ac9e15520ff32dd858abd627d28aa2a3305b74ab699eeb"


def test_reading_opens_no_file_and_starts_no_program(keys, trust, monkeypatch):
    data = package(keys["acme"])

    def no(*a, **k):
        raise AssertionError(f"read opened or started {a[:1]}")
    for where, what in ((builtins, "open"), (io, "open"), (os, "open"), (subprocess, "Popen")):
        monkeypatch.setattr(where, what, no)
    got = mp.read(data, trust)
    monkeypatch.undo()
    assert got.folder == "visitors"


# ------------------------------------------------------------------------------------------- the zip a stranger wrote
def repacked(data: bytes, change=None, add=(), **zipinfo) -> bytes:
    """The package written again with ``zipfile``: ``zipinfo`` set on the entry named ``change``, and entries added."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as old, zipfile.ZipFile(out, "w") as new, warnings.catch_warnings():
        warnings.simplefilter("ignore")     # a name written twice
        for i in old.infolist():
            body = old.read(i)
            for k, v in (zipinfo if i.filename == change else {}).items():
                setattr(i, k, v)
            new.writestr(i, body)
        for name, body in add:
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.create_system, info.external_attr = 3, (stat.S_IFREG | 0o644) << 16
            new.writestr(info, body)
    return out.getvalue()


def test_repacking_alone_changes_nothing(keys):
    data = package(keys["acme"])
    assert repacked(data) == data       # so what the tests below change is what is refused


@pytest.mark.parametrize("how", [
    {"external_attr": (stat.S_IFLNK | 0o777) << 16}, {"external_attr": (stat.S_IFREG | 0o4755) << 16},
    {"external_attr": (stat.S_IFDIR | 0o755) << 16}, {"date_time": (2026, 1, 2, 3, 4, 6)}, {"create_system": 0},
    {"extra": b"\xfe\xca\x04\x00abcd"}, {"comment": b"psst"}], ids=lambda how: next(iter(how)))
def test_an_entry_nova_never_writes_is_refused(how, keys, trust):
    refused(repacked(package(keys["acme"]), "module/pack.py", **how), trust, "not written the way Nova writes one")


def test_an_encrypted_entry_is_refused(keys, trust):
    data = bytearray(package(keys["acme"]))
    data[data.index(b"PK\1\2") + 8] |= 1        # the flag in the directory, of the first file
    refused(bytes(data), trust, "not a module package")


@pytest.mark.parametrize("name", ["other.txt", "Manifest.json", "module", "/module/x", "modules/x"])
def test_a_name_that_is_no_part_of_a_package_is_refused(name, keys, trust):
    refused(repacked(package(keys["acme"]), add=[(name, b"x")]), trust, "no part of a package")


@pytest.mark.parametrize("name,words", [
    ("../x", "not a path inside the module"), ("lib/../../x", "not a path inside"), ("/etc/x", "not a path inside"),
    ("", "not one Nova keeps"), ("lib/", "not a path inside"), ("a\\..\\x", "not one Nova keeps"), (".env", "is hidden"),
    ("lib/.git/config", "is hidden"), ("lib/__pycache__/x.py", "compiled or cached"), ("lib/x.pyc", "compiled or cached"),
    ("pack.py/x", "inside another file"), ("x" * 401, "over 400 characters")])
def test_a_file_that_would_not_stay_in_the_modules_folder_is_refused(name, words, keys, trust):
    files = [*files_of(), (name, b"x")]
    said = refused(package(keys["acme"], files), trust, words)
    assert "overlay" not in said


def test_a_name_cut_by_a_zero_byte_is_refused(keys, trust):
    data = package(keys["acme"], files_of(**{"lib/a.py_evil": b"x"}))
    refused(data.replace(b"lib/a.py_evil", b"lib/a.py\0evil"), trust, "not written the way Nova writes one")


@pytest.mark.parametrize("name", ["manifest.json", "signature.json", "module/pack.py"])
def test_a_file_that_is_there_twice_is_refused(name, keys, trust):
    refused(repacked(package(keys["acme"]), add=[(name, b"{}")]), trust, "twice")


@pytest.mark.parametrize("change", [lambda d: d + b"x", lambda d: b"x" + d, lambda d: d[:-2] + b"\3\0abc"],
                         ids=["after", "before", "the zip's comment"])
def test_bytes_beside_the_files_are_refused(change, keys, trust):
    refused(change(package(keys["acme"])), trust, "not written the way Nova writes one|not a module package")


def test_no_byte_of_a_package_can_change_and_none_can_be_missing(keys, trust):
    data = package(keys["acme"], files_of()[:1])
    for n in range(len(data)):
        for other in (data[:n], data[:n] + bytes([data[n] ^ 1]) + data[n + 1:]):
            with pytest.raises(mp.Refused):
                mp.read(other, trust)


# ------------------------------------------------------------------------------------------- too much
@pytest.fixture
def few_bytes(monkeypatch):
    """No file of a zip is read: a refusal by size comes before anything is unpacked."""
    monkeypatch.setattr(zipfile.ZipFile, "read", lambda self, i, pwd=None: pytest.fail(f"{i.filename} was unpacked"))


def test_a_compressed_file_is_refused_before_it_is_unpacked(keys, trust, few_bytes):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("module/bomb", b"\0" * 3_000_000)
    assert len(out.getvalue()) < 10_000
    refused(out.getvalue(), trust, "compressed files")
    lying = bytearray(out.getvalue())       # one that says it is as small as it is packed
    at = lying.index(b"PK\1\2")
    lying[at + 24:at + 28] = lying[at + 20:at + 24]
    refused(bytes(lying), trust, "compressed files")


def test_files_that_share_their_bytes_are_refused_before_they_are_unpacked(trust, few_bytes):
    """A bomb of stored files: each file's bytes are the headers and the bytes of all that come after it."""
    body, central, at = b"\0" * 50_000, b"", []
    for n in reversed(range(100)):
        name = b"module/%03d" % n
        fields = struct.pack("<HHHHHLLLHH", 20, 0, 0, 0, 33, 0, len(body), len(body), len(name), 0)
        body = b"PK\3\4" + fields + name + body
        at.append((name, fields, len(body)))
    for name, fields, left in reversed(at):
        central += b"PK\1\2" + struct.pack("<H", 20) + fields + struct.pack("<HHHLL", 0, 0, 0, 0, len(body) - left) + name
    data = body + central + b"PK\5\6" + struct.pack("<HHHHLLH", 0, 0, 100, 100, len(central), len(body), 0)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert sum(i.file_size for i in z.infolist()) > 80 * len(data)
    refused(data, trust, "larger together than the package")


def test_a_stored_file_that_says_it_is_smaller_than_it_is_is_refused_before_it_is_read(keys, trust, few_bytes):
    data = bytearray(package(keys["acme"]))
    at = data.index(b"PK\1\2")
    data[at + 24:at + 28] = bytes(4)
    refused(bytes(data), trust, "compressed files")


def test_a_directory_of_very_many_files_is_refused_before_it_is_read(trust, monkeypatch):
    monkeypatch.setattr(zipfile, "ZipFile", lambda *a: pytest.fail("the directory was read"))
    refused(b"PK\1\2" * (10 * overlay_store.MAX_FILES + 1), trust, "too many files")


def test_too_large_a_file_is_refused_before_it_is_opened(trust, monkeypatch):
    monkeypatch.setattr(zipfile, "ZipFile", lambda *a: pytest.fail("the zip was opened"))
    refused(b"\0" * (mp.MAX_PACKAGE + 1), trust, "over 10 MB")


def test_more_files_or_bytes_than_a_module_may_have_are_refused(keys, trust, monkeypatch):
    monkeypatch.setattr(overlay_store, "MAX_FILES", 5)
    refused(package(keys["acme"], files_of(**{f"n{i}": b"" for i in range(4)})), trust, "holds 6 files")
    monkeypatch.setattr(overlay_store, "MAX_BYTES", 1024 * 1024)
    refused(package(keys["acme"], files_of(big=b"\0" * 1024 * 1024)), trust, "1 MB or more together")


@pytest.mark.parametrize("name", ["manifest.json", "signature.json"])
def test_a_manifest_or_a_signature_that_is_very_long_is_refused(name, keys, trust):
    body, files = json.dumps(manifest(files_of())).encode(), files_of()
    parts = {"manifest.json": body, "signature.json": json.dumps(keys["acme"].sign(body)).encode()}
    parts[name] += b" " * mp.MAX_NOTE
    refused(mp._zip(*parts.values(), files), trust, f"{name} is over 64 KB")


@pytest.mark.parametrize("data", [b"", b"PK", b"not a zip at all", b"PK\5\6" + bytes(18), b"\x89PNG" + bytes(5000)],
                         ids=["empty", "PK", "words", "an empty zip", "a picture"])
def test_what_is_no_package_at_all_is_refused(data, trust):
    refused(data, trust, "not a module package|holds no manifest.json")


# ------------------------------------------------------------------------------------------- who signed it
def test_a_package_that_was_changed_is_refused(keys, trust):
    files = files_of()
    body = json.dumps(manifest(files)).encode()
    signature = json.dumps(keys["acme"].sign(body)).encode()
    assert mp.read(mp._zip(body, signature, files), trust)
    changed = [(p, d + b"\n" if p == "pack.py" else d) for p, d in files]
    refused(mp._zip(body, signature, changed), trust, "not the ones its manifest names")
    refused(mp._zip(body, signature, [*files, ("types/More.json", b"{}")]), trust, "not the ones its manifest names")
    # a manifest that names the changed files right is not the one that was signed
    refused(mp._zip(json.dumps(manifest(changed)).encode(), signature, changed), trust, "does not fit it")
    refused(mp._zip(body + b" ", signature, files), trust, "does not fit it")


def test_a_package_nobody_signed_is_refused(keys, trust):
    refused(package(), trust, "is not signed")


def test_a_key_this_nova_does_not_know_is_refused(keys, trust):
    refused(package(keys["other"]), trust, f"does not trust .{keys['other'].id[:12]}")
    refused(package(keys["acme"]), {}, "does not trust")
    with pytest.raises(mp.Refused, match="does not trust"):     # and by itself it trusts the ones that come with it
        mp.read(package(keys["acme"]))


def test_a_known_key_under_another_publishers_name_is_refused(keys, trust):
    body = json.dumps(manifest(files_of())).encode()
    refused(package(signed=keys["acme"].sign(body, "nova")), trust, "says nova signed it, and the key is acme's")


def test_another_keys_signature_under_a_known_keys_id_is_refused(keys, trust):
    body = json.dumps(manifest(files_of())).encode()
    refused(package(signed=keys["other"].sign(body, key=keys["acme"].id)), trust, "does not fit it")


def test_a_key_is_good_through_its_last_day(keys, monkeypatch):
    until = mp.trusted(listing(keys["acme"], until="2027-06-30"), "the list")
    data = package(keys["acme"])
    monkeypatch.setattr(clock, "real", lambda: datetime(2027, 6, 30, 23, 59, tzinfo=timezone.utc))
    assert mp.read(data, until).publisher.id == "acme"
    monkeypatch.setattr(clock, "real", lambda: datetime(2027, 7, 1, tzinfo=timezone.utc))
    refused(data, until, "used until 2027-06-30")


@pytest.mark.parametrize("change", [{"algorithm": "none"}, {"algorithm": "HS256"}, {"signature": None}, {"signature": 5},
                                    {"key": "ABC"}, {"key": ["x"]}, {"publisher": "The Nova project"}, {"more": "x"}],
                         ids=str)
def test_a_signature_of_another_shape_is_refused(change, keys, trust):
    body = json.dumps(manifest(files_of())).encode()
    refused(package(signed=keys["acme"].sign(body, **change)), trust, "not a signature Nova reads")


@pytest.mark.parametrize("signature", ["", "AAAA", "é", "=" * 5000])
def test_a_signature_that_is_none_is_refused(signature, keys, trust):
    body = json.dumps(manifest(files_of())).encode()
    refused(package(signed=keys["acme"].sign(body, signature=signature)), trust, "does not fit it")


# ------------------------------------------------------------------------------------------- what a signed manifest says
@pytest.mark.parametrize("change,words", [
    ({"format": 2}, "format this Nova does not know"), ({"format": True}, "format this Nova does not know"),
    ({"format": None}, "format this Nova does not know"),
    ({"count": None}, "does not hold what one holds"), ({"more": "x"}, "does not hold what one holds"),
    ({"count": 2.0}, "whole numbers"), ({"size": "9"}, "whole numbers"), ({"count": 3}, "not the ones its manifest names"),
    ({"size": 3}, "not the ones its manifest names"), ({"files": "0" * 64}, "not the ones its manifest names"),
    ({"files": "0" * 63}, "not a sha256"), ({"source": "main; rm"}, "not a commit id"),
    ({"module": "Visitors"}, "id is not small letters"), ({"module": "../x"}, "id is not small letters"),
    ({"module": "a" * 65}, "id is not small letters"), ({"module": "visitors\n"}, "id is not small letters"),
    ({"version": 2}, "version is not a number"), ({"version": "2.1-rc"}, "version is not a number"),
    ({"version": "٢"}, "version is not a number"), ({"requires_core": "1.0.0"}, "requires_core is not"),
    ({"name": "two\nlines"}, "name is not one line"), ({"name": "x" * 201}, "name is not one line"),
    ({"name": "\u202egnihton"}, "name is not one line"), ({"name": 5}, "name is not one line"), ({"name": " "}, "name is not one line"),
    ({"requires": "dms"}, "requires is not a list"), ({"requires": ["dms >= x"]}, "requires is not a list"),
    ({"libraries": ["os.path"]}, "libraries is not a list"), ({"libraries": [5]}, "libraries is not a list"),
    ({"libraries": {"json": 1}}, "libraries is not a list")], ids=lambda x: str(x)[:30] if isinstance(x, dict) else "")
def test_a_signed_manifest_of_another_shape_is_refused(change, words, keys, trust):
    refused(package(keys["acme"], **change), trust, words)


@pytest.mark.parametrize("change", [{"id": "guests"}, {"version": "3"}, {"name": "Guests"}, {"requires": []}, {"requires_core": "1.1"},
                                    {"libraries": ["csv"]}], ids=lambda c: next(iter(c)))
def test_a_manifest_that_says_other_than_module_json_is_refused(change, keys, trust):
    files = files_of({"module": {**MODULE["module"], **change}})
    refused(package(keys["acme"], files), trust, f"do not say the same {next(iter(change))}: ")
    # the version at the top of module.json is the one Nova goes by, where there is one
    if "version" in change:
        refused(package(keys["acme"], files_of({**MODULE, "version": "3"})), trust, "do not say the same version")


@pytest.mark.parametrize("source", [None, b"[]", b"{", b'{"module": 5}', b"\xff\xfe", b"[module]\nid = 'visitors'\n", b'{"a": ' * 60_000])
def test_a_package_whose_module_json_does_not_read_is_refused(source, keys, trust):
    files = [("module.json", source)] if source is not None else [("pack.py", CODE.encode())]
    refused(package(keys["acme"], files), trust, "module.json is not JSON that reads|there is no module.json with")


def test_a_library_that_is_not_here_is_named(keys, trust):
    doc = {"module": {**MODULE["module"], "libraries": ["json", "no_such_library", "nor_this"]}}
    data = package(keys["acme"], files_of(doc), libraries=doc["module"]["libraries"])
    refused(data, trust, "needs no_such_library, nor_this, which this Nova does not have")
    assert mp.look(data).manifest["libraries"] == doc["module"]["libraries"]    # it can still be shown to a person


def test_a_module_for_a_later_core_is_refused(keys, trust):
    doc = {"module": {**MODULE["module"], "requires_core": "1.999999"}}
    refused(package(keys["acme"], files_of(doc), requires_core="1.999999"), trust, "update Nova first")


# ------------------------------------------------------------------------------------------- whom Nova trusts
def test_the_nova_project_is_the_one_publisher_nova_comes_with(monkeypatch):
    monkeypatch.delenv("NOVA_MODULE_PUBLISHERS", raising=False)
    got = mp.publishers()
    assert [(k.publisher.id, k.publisher.name, k.until) for k in got.values()] == [("nova", "The Nova project", None)]
    assert "publishers.json" in tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["setuptools"]["package-data"]["nova"]


def test_a_host_adds_publishers_of_its_own(tmp_path, keys, monkeypatch):
    own = tmp_path / "publishers.json"
    own.write_text(json.dumps(listing(keys["acme"])))
    monkeypatch.setenv("NOVA_MODULE_PUBLISHERS", str(own))
    assert sorted(k.publisher.id for k in mp.publishers().values()) == ["acme", "nova"]
    assert mp.read(package(keys["acme"])).publisher.id == "acme"


@pytest.mark.parametrize("text", [None, "", "{", "[]", "{}", '{"publishers": {}}', '{"publishers": ["nova"]}'])
def test_a_list_that_does_not_read_stops_and_trusts_nobody(text, tmp_path, monkeypatch, keys):
    own = tmp_path / "publishers.json"
    if text is not None:
        own.write_text(text)
    monkeypatch.setenv("NOVA_MODULE_PUBLISHERS", str(own))
    with pytest.raises(mp.Refused, match="the file NOVA_MODULE_PUBLISHERS names"):
        mp.publishers()
    with pytest.raises(mp.Refused, match="the file NOVA_MODULE_PUBLISHERS names"):
        mp.read(package(keys["acme"]))


def test_a_host_cannot_list_a_publisher_or_a_key_that_comes_with_nova(tmp_path, keys, monkeypatch):
    own = tmp_path / "publishers.json"
    monkeypatch.setenv("NOVA_MODULE_PUBLISHERS", str(own))
    comes = json.loads(mp.PUBLISHERS.read_text())["publishers"][0]
    for doc in (listing(keys["acme"], pid="nova"), {"publishers": [{**comes, "id": "acme"}]}):
        own.write_text(json.dumps(doc))
        with pytest.raises(mp.Refused, match="comes with Nova"):
            mp.publishers()


def spki(*numbers: bytes) -> bytes:
    """An RSA key as DER writes it, its two numbers as given."""
    return mp._value(0x30, mp._RSA + mp._value(0x03, b"\0" + mp._value(0x30, b"".join(numbers))))


BIG = (1 << 3071) + 1
E, N = b"\2\3\1\0\1", mp._value(0x02, BIG.to_bytes(385, "big"))
ODD_KEYS = {
    "bytes after it": lambda k: k["acme"].der + b"\0", "cut short": lambda k: k["acme"].der[:-1], "nothing": lambda k: b"",
    "bytes before it": lambda k: b"\0" + k["acme"].der, "another kind of key": lambda k: k["curve"].der,
    "another algorithm's name": lambda k: k["acme"].der.replace(b"\x01\x01\x01\x05\0", b"\x01\x01\x0a\x05\0"),
    "a length in the long form": lambda k: spki(N, b"\2\x81\3\1\0\1"), "a number with a zero before it": lambda k: spki(N, b"\2\4\0\1\0\1"),
    "a length without end": lambda k: b"\x30\x80" + k["acme"].der[4:],
    "a number below zero": lambda k: spki(mp._value(0x02, BIG.to_bytes(384, "big")), E), "a third number": lambda k: spki(N, E, E),
    "PEM": lambda k: k["acme"].file.read_bytes()}


@pytest.mark.parametrize("how", ODD_KEYS)
def test_a_key_that_is_not_exactly_an_rsa_key_is_refused(how, keys):
    assert mp.public_key(keys["acme"].der)
    with pytest.raises(mp.Refused, match="not an RSA public key written as DER"):
        mp.public_key(ODD_KEYS[how](keys))


@pytest.mark.parametrize("modulus,exponent", [((1 << 3070) + 1, 65537), ((1 << 8192) + 1, 65537), (BIG, 3), (BIG, 1), (BIG, 65539)],
                         ids=["3071 bits", "8193 bits", "3", "1", "65539"])
def test_a_weak_key_is_refused(modulus, exponent):
    assert mp.public_key(spki(N, E)) == mp.PublicKey(BIG, 65537)
    with pytest.raises(mp.Refused, match="a publisher's has 3072 to 8192 bits"):
        mp.public_key(mp._der(mp.PublicKey(modulus, exponent)))


def test_a_list_is_refused_for_anything_it_should_not_hold(keys):
    good, k = listing(keys["acme"]), keys["acme"].listed()
    assert mp.trusted({**good, "remark": "ours"}, "the list")
    row = good["publishers"][0]

    def of(*rows):
        return {"publishers": list(rows)}
    for doc, words in (
            (of({**row, "keys": [{**k, "untill": "2020-01-01"}]}), "and nothing else"),      # it would never end
            (of({**row, "trust": "all"}), "and nothing else"), ({**good, "all": True}, "and nothing else"),
            (of({**row, "keys": [{"public": k["public"]}]}), "each of its tables holds"), (of({**row, "keys": k}), "are lists"),
            (of({**row, "id": "Acme"}), "an id of its own"), (of({**row, "name": ""}), "and a name"), (of(row, row), "an id of its own"),
            (of(row, {**row, "id": "other"}), "listed twice"), (of({**row, "keys": [{**k, "key": "0" * 64}]}), keys["acme"].id),
            (of({**row, "keys": [{**k, "until": "soon"}]}), "until a date"), (of({**row, "keys": [{**k, "until": None}]}), "until a date"),
            (of({**row, "keys": [{**k, "public": "?"}]}), "DER in base64"), (of({**row, "keys": [keys["short"].listed()]}), "2048 bits"),
            (of({**row, "keys": [keys["curve"].listed()]}), "not an RSA public key")):
        with pytest.raises(mp.Refused, match=words) as got:
            mp.trusted(doc, "the list")
        assert str(got.value).startswith("the list: ")


# ------------------------------------------------------------------------------------------- building
@pytest.mark.parametrize("files,words", [
    ({"types/Visitor.json": "{"}, "Visitor.json|not valid JSON"), ({"workflows/visitors-x.json": "{}"}, "does not read"),
    ({"module.json": "{"}, "not valid JSON"), ({"views/other-board.json": '{"id": "other-board"}'}, "ids start with"),
    ({"pack.py": "def broken(:\n"}, r"pack.py, line 1"), ({"lib/names.py": "x = = 1\n"}, r"names.py, line 1"),
    ({".env": "TOKEN=1"}, "is hidden")])
def test_a_module_that_does_not_read_is_not_packaged(files, words, tmp_path):
    with pytest.raises(mp.Refused, match=words):
        mp.build(folder(tmp_path, **files))


@pytest.mark.parametrize("change,words", [
    ({"id": "guests"}, "calls itself guests"), ({"id": None}, "id is not small letters"), ({"version": "2 beta"}, "version is not a number"),
    ({"name": None}, "name is not one line"), ({"libraries": "h5py"}, "libraries is not a list")])
def test_a_module_that_says_what_no_package_may_is_not_packaged(change, words, tmp_path):
    with pytest.raises(mp.Refused, match=words):
        mp.build(folder(tmp_path, {"module": {k: v for k, v in {**MODULE["module"], **change}.items() if v is not None}}))


def test_only_a_modules_folder_of_plain_files_is_packaged(tmp_path):
    d = folder(tmp_path)
    (d / "lib" / "passwd.py").symlink_to("/etc/passwd")
    with pytest.raises(mp.Refused, match="passwd.py is a link: the module's files"):
        mp.build(d)
    (tmp_path / "empty").mkdir()
    (tmp_path / "empty" / "readme.txt").write_text("x")
    with pytest.raises(mp.Refused, match="holds no module.json"):
        mp.build(tmp_path / "empty")
    with pytest.raises(mp.Refused, match="cannot be read"):
        mp.build(tmp_path / "nowhere")


def test_a_private_key_is_named_by_its_file_and_never_said(tmp_path, keys, monkeypatch):
    d, secret = folder(tmp_path), keys["acme"].file.read_text()
    with pytest.raises(mp.Refused) as got:      # the key itself, where its file belongs
        mp.build(d, key=secret, publisher="acme")
    assert "names a file" in str(got.value) and secret.splitlines()[1] not in str(got.value)
    for key, words in ((d / "pack.py", "could not use the private key file"), (keys["short"].file, "2048 bits"),
                       (keys["curve"].file, "not an RSA public key")):
        with pytest.raises(mp.Refused, match=words):
            mp.build(d, key=key, publisher="acme")
    for half in ({"key": keys["acme"].file}, {"publisher": "acme"}):
        with pytest.raises(mp.Refused, match="needs both"):
            mp.build(d, **half)
    with pytest.raises(mp.Refused, match="the source is not a commit id"):
        mp.build(d, source="main")
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(mp.Refused, match="needs the openssl program"):
        mp.build(d, key=keys["acme"].file, publisher="acme")


# ------------------------------------------------------------------------------------------- a copy that came in a package
def notes(data: bytes) -> tuple[dict, list]:
    """``(what a kept copy says of the package it came in, the module's files)``."""
    body, signature, files = mp._unzip(data)
    return {"manifest": body, "signature": signature, "sha256": hashlib.sha256(data).hexdigest()}, files


def test_a_kept_copy_shows_who_signed_it(keys, trust):
    data = package(keys["acme"])
    said, files = notes(data)
    assert mp.read_kept(said, files, trust) == mp.read(data, trust)
    assert mp.read_kept(said, files[::-1], trust).sha256 == said["sha256"]     # in whatever order they were kept
    # whether this Nova can run it is asked by whoever is about to
    said, files = notes(package(keys["acme"], requires_core="1.9999", held=files_of(
        {**MODULE, "module": {**MODULE["module"], "requires_core": "1.9999"}})))
    assert mp.read_kept(said, files, trust).publisher.id == "acme"


@pytest.mark.parametrize("harm,words", [
    ("a file changed", "not the ones its manifest names"), ("a file more", "not the ones its manifest names"),
    ("a hostile path", "not a path inside the module"), ("the manifest", "does not fit it"),
    ("another package's notes", "not the ones its manifest names"), ("the sha256", "sha256 kept of the package"),
    ("no sha256", "sha256 kept of the package"), ("nobody signed", "not its manifest.json and its signature.json"),
    ("notes that are text", "not its manifest.json and its signature.json"), ("a long note", "not its manifest.json and its"),
    ("no notes", "not its manifest.json and its signature.json"), ("another key", "does not trust")])
def test_a_kept_copy_that_is_not_what_was_signed_is_refused(harm, words, keys, trust):
    said, files = notes(package(keys["other" if harm == "another key" else "acme"]))
    if harm == "a file changed":
        files = [(p, d + b"\n" if p == "pack.py" else d) for p, d in files]
    elif harm in ("a file more", "a hostile path"):
        files = [*files, ("lib/more.py" if harm == "a file more" else "../more.py", b"x = 1\n")]
    elif harm == "another package's notes":
        said = notes(package(keys["acme"], files_of(**{"lib/more.py": b"x = 1\n"})))[0]
    elif harm == "no notes":
        said = "signed by acme"
    said = {"the manifest": lambda: {**said, "manifest": said["manifest"] + b" "}, "the sha256": lambda: {**said, "sha256": "0" * 64},
            "no sha256": lambda: {k: said[k] for k in ("manifest", "signature")}, "nobody signed": lambda: {**said, "signature": None},
            "notes that are text": lambda: {**said, "manifest": said["manifest"].decode()},
            "a long note": lambda: {**said, "manifest": said["manifest"] + b" " * mp.MAX_NOTE}}.get(harm, lambda: said)()
    with pytest.raises(mp.Refused, match=words):
        mp.read_kept(said, files, trust)


def test_a_library_is_looked_for_by_its_own_name_and_never_imported(tmp_path, monkeypatch):
    """Looking for ``nosy.part`` would import ``nosy``: a module's word for what it needs never runs anything."""
    (tmp_path / "nosy").mkdir()
    (tmp_path / "nosy" / "__init__.py").write_text("raise RuntimeError('imported')\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    assert mp.missing_libraries(["json", "nosy", "nosy.part", "", 5, "no_such_library"]) == ["nosy.part", "", 5, "no_such_library"]
    assert mp.without_libraries("pump", ["json"]) == mp.without_libraries("pump", None) == ""
    assert mp.without_libraries("pump", "no_such_library") == (
        "the module pump needs no_such_library, which this Nova does not have: ask whoever runs this Nova for one with it in its image")


# ------------------------------------------------------------------------------------------- the commands
@pytest.fixture
def no_database(monkeypatch):
    from nova import db
    monkeypatch.setattr(db, "open_database", lambda *a, **k: pytest.fail("a database was opened"))


def run(*args, capsys) -> tuple[str, str]:
    """``(what it printed, what it stopped with)``."""
    said = ""
    try:
        cli.main(["module", *map(str, args)])
    except SystemExit as exc:
        said = str(exc)
        assert said not in ("", "0")
    return capsys.readouterr().out, said


def test_the_commands_build_and_check_without_a_database(tmp_path, keys, monkeypatch, capsys, no_database):
    d, out = folder(tmp_path), tmp_path / "dist"
    file = out / "visitors-2.1.nova-module"
    printed, stopped = run("build", d, "--out", out, capsys=capsys)
    assert not stopped and "no Nova will take it" in printed and str(file) in printed
    printed, stopped = run("check", file, capsys=capsys)
    assert "Visitor log (visitors)" in printed and "This Nova would not take it: the package is not signed" in stopped

    signing = ("build", d, "--out", out, "--key", keys["acme"].file, "--publisher", "acme", "--source", "ce031690")
    printed, stopped = run(*signing, capsys=capsys)
    assert not stopped and "This Nova would not take it" in printed and keys["acme"].id[:12] in printed
    printed, stopped = run("check", file, capsys=capsys)
    assert "does not trust" in stopped and "would take it" not in printed

    (tmp_path / "publishers.json").write_text(json.dumps(listing(keys["acme"])))
    monkeypatch.setenv("NOVA_MODULE_PUBLISHERS", str(tmp_path / "publishers.json"))
    package = mp.read(file.read_bytes())
    for args in (signing, ("check", file)):
        printed, stopped = run(*args, capsys=capsys)
        assert not stopped and "This Nova would take it." in printed
        for words in ("Visitor log (visitors)", "2.1", package.digest, package.sha256, "ce031690", "Acme Software (acme)", keys["acme"].id,
                      "core 1.0 or later, the module dms 24 or later, the library json"):
            assert words in printed, words


def test_the_commands_say_in_words_what_they_cannot_do(tmp_path, capsys, no_database):
    (tmp_path / "file").write_text("x")
    for args, words in ((("check", tmp_path / "file"), "not a module package"), (("check", tmp_path / "none"), "cannot be read"),
                        (("check", tmp_path), "cannot be read"), (("build", tmp_path / "none"), "cannot be read"),
                        (("build", folder(tmp_path), "--out", tmp_path / "file"), "cannot be written")):
        printed, stopped = run(*args, capsys=capsys)
        assert words in stopped and not printed, args
