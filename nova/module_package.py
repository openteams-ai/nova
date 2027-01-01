"""A module as one signed file, ``<id>-<version>.nova-module``: ``build`` makes it, ``read`` checks it.

The file is a zip that holds

* ``manifest.json``: ``format`` (1), what the module's own ``module.json`` says of it (``module``, its id, ``name``,
  ``version``, ``requires_core``, ``requires``, ``libraries``), ``files`` (the files digest, ``overlay_store.digest_of``),
  their ``count`` and ``size``, and ``source``, the commit it was built from, when its maker said it;
* ``signature.json``: ``publisher``, ``key`` (the sha256 of the public key's DER), ``algorithm`` (``RS256``) and
  ``signature`` (base64), taken over the exact bytes of ``manifest.json``, which name every other byte by the digest;
* ``module/<path>``, every file of the module.

A connector (``nova/connectors.py``) is packaged the same way: its files hold ``connector.json`` where a module's hold
``module.json``, and that is what says which it is.

Everything in it is stored as it is, not compressed. So the same files make the same bytes on every machine, whatever its
zlib, and nothing in a package is larger than the package: a zip bomb has nothing to blow up with. ``read`` takes only
the one file ``_zip`` makes of what it holds, so a link, an encrypted file or bytes hidden between the files are refused.

A package comes from outside by way of a person, so ``read`` runs nothing and writes nothing, and looks at the signature
before it looks at what the package says. Whom it trusts is ``publishers``: ``nova/publishers.json`` and the file
``NOVA_MODULE_PUBLISHERS`` names. Nova holds no private key: ``build`` signs with a key file its caller names, through the
``openssl`` program, and only ``nova module build`` calls it.

A copy of a module that came in a package keeps the package's two notes beside its files (``nova/module_store.py``), so who
signed it can be shown again wherever the copy goes: ``read_kept``, for a seed.

Every refusal is a ``Refused``, one sentence a person can act on.
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import stat
import struct
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from . import clock, contract, overlay_store, remarks
from . import pack as packmod
from .integrations.rsa import PublicKey, rsa_verify

FORMAT, SUFFIX = 1, ".nova-module"
MANIFEST, SIGNATURE, INSIDE, OWN = "manifest.json", "signature.json", "module/", "module.json"
CONNECTOR = "connector.json"                                # in place of module.json, of a package that holds a connector
MAX_PACKAGE = overlay_store.MAX_BYTES + 2 * 1024 * 1024     # the module's files, and what a zip writes about each
MAX_NOTE = 64 * 1024                                        # manifest.json, and signature.json
ALGORITHM = "RS256"
MIN_BITS, MAX_BITS, EXPONENT = 3072, 8192, 65537            # of a publisher's RSA key
PUBLISHERS = Path(__file__).with_name("publishers.json")

_ID = r"[a-z][a-z0-9-]{0,63}"
_VERSION = r"[0-9]{1,9}(?:\.[0-9]{1,9}){0,3}"
_HEX = r"[0-9a-f]{64}"
# what each text of a manifest looks like, and what is said of one that does not
_TEXTS = {"module": (_ID, "the module's id is not small letters, digits and hyphens, a letter first"),
          "version": (_VERSION, "the module's version is not a number like 6 or 6.1"),
          "requires_core": (r"[0-9]{1,9}(?:\.[0-9]{1,9})?", "the module's requires_core is not a version like 1.95"),
          "files": (_HEX, "the digest of the files is not a sha256"),
          "source": (r"[0-9a-f]{7,64}", "the source is not a commit id (7 to 64 of 0-9 and a-f)")}
_LISTS = {"requires": (rf"{_ID}(?: ?>= ?{_VERSION})?", "the module's requires is not a list of module ids, each with the "
                                                       "least version it needs (\"notes>=6\")"),
          "libraries": (r"[A-Za-z][A-Za-z0-9_]{0,63}", "the module's libraries is not a list of names Python imports, the "
                                                       "first part only (\"h5py\")")}
_KEYS = {"format", "name", "count", "size", *_TEXTS, *_LISTS} - {"source"}
AGAIN = "ask whoever made it to build it again with `nova module build`"
CORRECT = "correct it and build the package again"
MODULE = "the module"                       # what the overlay store's words are of here


class Refused(ValueError):
    """A package that is not built or not taken, or a list of publishers that does not read, said in words."""


@dataclass(frozen=True)
class Publisher:
    """Who signed a package, and with which key (the sha256 of its DER, in hex)."""
    id: str
    name: str
    key: str


@dataclass(frozen=True)
class TrustedKey:
    """A publisher's key this Nova takes a signature by, through the day ``until``."""
    publisher: Publisher
    public: PublicKey
    until: date | None = None


@dataclass(frozen=True)
class Package:
    """What a package holds, once all of it was checked. ``publisher`` is None only from ``look``."""
    folder: str                                 # the module's id, and so its folder's name
    files: list[tuple[str, bytes]] = field(repr=False)      # as the overlay store takes them: checked, in order
    digest: str                                 # the files digest (``overlay_store.digest_of``)
    manifest: dict
    publisher: Publisher | None
    sha256: str                                 # of the whole package
    manifest_bytes: bytes = field(default=b"", repr=False)      # ``manifest.json`` as it is in the package, which is signed
    signature_bytes: bytes | None = field(default=None, repr=False)     # ``signature.json``; None where nobody signed it


# ------------------------------------------------------------------------------------------------------- the zip
def _zip(manifest: bytes, signature: bytes | None, files: list[tuple[str, bytes]]) -> bytes:
    """The one file that holds these: each a plain file anyone may read, stored as it is, of no date, in this order."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in [(MANIFEST, manifest), *([(SIGNATURE, signature)] if signature is not None else []),
                           *((INSIDE + path, data) for path, data in files)]:
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.create_system, info.external_attr = 3, (stat.S_IFREG | 0o644) << 16
            z.writestr(info, data)
    return out.getvalue()


def _unzip(data: bytes) -> tuple[bytes, bytes | None, list[tuple[str, bytes]]]:
    """``(manifest, signature or None, the module's files)``, bytes as they are in the zip."""
    if len(data) > MAX_PACKAGE:
        raise Refused(f"the file is over {MAX_PACKAGE // (1024 * 1024)} MB, more than a module package may be: check that "
                      f"it is the right file")
    # each file has one of these marks in the zip's directory, so few marks is a short directory to read (more than the
    # files a module may have, since those may hold some themselves: a Word file is a zip)
    if data.count(b"PK\1\2") > 10 * overlay_store.MAX_FILES:
        raise Refused(f"the package lists too many files: {AGAIN}")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            _check_sizes(z.infolist(), len(data))
            held = [(i.filename, z.read(i)) for i in z.infolist()]
    except Refused:
        raise
    except (zipfile.BadZipFile, struct.error, ValueError, OSError, EOFError, RuntimeError):   # what zipfile raises of odd bytes
        raise Refused(f"the file is not a module package (a {SUFFIX} file), or it was damaged on its way: get it "
                      f"again from whoever made it") from None
    parts = dict(held)
    if MANIFEST not in parts:
        raise Refused(f"the package holds no {MANIFEST}: {AGAIN}")
    with _of_a_module():
        files = overlay_store.check_files([(n[len(INSIDE):], d) for n, d in held if n.startswith(INSIDE)], MODULE)
    # written again, what was read has to make the very same file: so there is no link, no file twice, nothing encrypted,
    # nothing that is no part of a package, and nothing hidden before, between or after its files
    if _zip(parts[MANIFEST], parts.get(SIGNATURE), files) != data:
        raise Refused(f"the package is not written the way Nova writes one (it holds a link, a file twice, or something that "
                      f"is no part of a package): {AGAIN}")
    return parts[MANIFEST], parts.get(SIGNATURE), files


def _check_sizes(infos: list[zipfile.ZipInfo], size: int) -> None:
    """Before anything is read: every file is stored as it is, so what it says it takes is what it takes, and all of them
    together take no more than the ``size`` of the package. What is read is then never more than what was sent."""
    for i in infos:
        if i.compress_type != zipfile.ZIP_STORED or i.compress_size != i.file_size:
            raise Refused(f"the package holds compressed files, which Nova never writes: {AGAIN}")
        if len(i.filename) > len(INSIDE) + overlay_store.MAX_PATH:
            raise Refused(f"a file name in the package is over {overlay_store.MAX_PATH} characters long: {AGAIN}")
        if i.filename in (MANIFEST, SIGNATURE) and i.file_size > MAX_NOTE:
            raise Refused(f"the package's {i.filename} is over {MAX_NOTE // 1024} KB: {AGAIN}")
    if sum(i.file_size for i in infos) > size:
        raise Refused(f"the files in the package are larger together than the package: {AGAIN}")


@contextlib.contextmanager
def _of_a_module():
    """The overlay store's rules for files (told they are ``MODULE``'s), its refusals as this module's own."""
    try:
        yield
    except overlay_store.Refused as exc:
        raise Refused(str(exc)) from None


# ------------------------------------------------------------------------------------------- the manifest
def _json(source: bytes, what: str, do: str = AGAIN) -> dict:
    try:
        text = source.decode()
        if remarks.is_json(text):
            return remarks.raw(text)
    except ValueError:
        pass
    raise Refused(f"{what} is not JSON that reads: {do}")


def _text(data: dict) -> bytes:
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()


def _says(files: list[tuple[str, bytes]]) -> dict:
    """What a manifest repeats of the module's own ``module.json`` (a connector's ``connector.json``: the package then
    holds a connector), read from it as ``pack.load`` does."""
    held = dict(files)
    if OWN in held and CONNECTOR in held:
        raise Refused(f"the package holds both {OWN} and {CONNECTOR}, and it is one or the other: {CORRECT}")
    mark, table = (CONNECTOR, "connector") if CONNECTOR in held else (OWN, "module")
    source = held.get(mark)
    doc = _json(source, mark) if source is not None else {}
    own = doc.get(table)
    if not isinstance(own, dict):
        raise Refused(f"there is no {OWN} with a \"module\" table, so this is not a module to package (`nova overlay "
                      f"convert` makes one of an older module.toml)")
    return {"module": own.get("id"), "name": own.get("name"), "version": str(doc.get("version") or own.get("version", "0")),
            "requires_core": str(own.get("requires_core") or "1"),
            "requires": own.get("needs" if table == "connector" else "requires") or [],
            "libraries": own.get("libraries") or []}


def _check_manifest(manifest: dict) -> None:
    """The manifest's shape: every key, each of its type, each text short and of its pattern."""
    if type(manifest.get("format")) is not int or manifest["format"] != FORMAT:
        raise Refused("the package is of a format this Nova does not know: update Nova, or ask for a package made for it")
    if set(manifest) - {"source"} != _KEYS:
        raise Refused(f"the package's {MANIFEST} does not hold what one holds ({', '.join(sorted(_KEYS))}): {AGAIN}")
    for key, (pattern, words) in _TEXTS.items():
        if key in manifest and not _is(manifest[key], pattern):
            raise Refused(f"{words}: {CORRECT}")
    for key, (pattern, words) in _LISTS.items():
        if not isinstance(manifest[key], list) or not all(_is(x, pattern) for x in manifest[key]):
            raise Refused(f"{words}: {CORRECT}")
    if not _is_name(manifest["name"]):
        raise Refused(f"the module's name is not one line of at most 200 characters: {CORRECT}")
    if type(manifest["count"]) is not int or type(manifest["size"]) is not int:
        raise Refused(f"the count and the size of the files are not whole numbers: {AGAIN}")


def _is(value, pattern: str) -> bool:
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def _is_name(value) -> bool:
    return isinstance(value, str) and 0 < len(value) <= 200 and value.isprintable() and bool(value.strip())


def _signed(body: bytes, signature: bytes | None, files: list[tuple[str, bytes]], data: bytes,
            keys: dict[str, TrustedKey] | None) -> Package:
    """The package, once one of ``keys`` (by default ``publishers()``) is shown to have signed it: that comes before its own
    words are read."""
    return _package(body, files, _signer(body, signature, publishers() if keys is None else keys), data, signature)


def _package(body: bytes, files: list[tuple[str, bytes]], publisher: Publisher | None, data: bytes,
             signature: bytes | None = None) -> Package:
    """The package, once its manifest reads and says exactly what its files are."""
    manifest = _json(body, MANIFEST)
    _check_manifest(manifest)
    digest = overlay_store.digest_of(files)
    if (manifest["files"], manifest["count"], manifest["size"]) != (digest, len(files), sum(len(d) for _, d in files)):
        raise Refused("the files in the package are not the ones its manifest names, so it was changed after it was "
                      "made: do not use it, and get it again from whoever made it")
    wrong = ["id" if key == "module" else key for key, value in _says(files).items() if manifest[key] != value]
    if wrong:
        raise Refused(f"the package's manifest and the module's own {OWN} do not say the same {' and '.join(wrong)}: {AGAIN}")
    return Package(manifest["module"], files, digest, manifest, publisher, hashlib.sha256(data).hexdigest(), body, signature)


# ------------------------------------------------------------------------------------------- publishers
_RSA = bytes.fromhex("300d06092a864886f70d0101010500")      # AlgorithmIdentifier: rsaEncryption, NULL


def _part(data: bytes, tag: int) -> tuple[bytes, bytes]:
    """The body of the DER value ``data`` starts with, and what follows it."""
    if len(data) < 2 or data[0] != tag:
        raise ValueError("not the value expected here")
    size, at = data[1], 2
    if size >= 0x80:
        at += size & 0x7F
        size = int.from_bytes(data[2:at], "big")
    if len(data) < at + size:
        raise ValueError("cut short")
    return data[at:at + size], data[at + size:]


def _value(tag: int, body: bytes) -> bytes:
    size = len(body).to_bytes((len(body).bit_length() + 7) // 8, "big")
    return bytes([tag]) + (size if len(body) < 0x80 else bytes([0x80 | len(size)]) + size) + body


def _der(key: PublicKey) -> bytes:
    """An RSA public key as DER writes it (SubjectPublicKeyInfo)."""
    numbers = b"".join(_value(0x02, n.to_bytes(n.bit_length() // 8 + 1, "big")) for n in (key.modulus, key.exponent))
    return _value(0x30, _RSA + _value(0x03, b"\0" + _value(0x30, numbers)))


def public_key(der: bytes) -> PublicKey:
    """The RSA key in a DER SubjectPublicKeyInfo. DER has one way to write a key, so what was read is written again and has
    to come out the same: nothing before, after or between, and no other kind of key."""
    try:
        bits, _ = _part(_part(der, 0x30)[0][len(_RSA):], 0x03)
        modulus, rest = _part(_part(bits[1:], 0x30)[0], 0x02)
        key = PublicKey(int.from_bytes(modulus, "big"), int.from_bytes(_part(rest, 0x02)[0], "big"))
    except ValueError:
        key = None
    if key is None or _der(key) != der:
        raise Refused("the key is not an RSA public key written as DER, with nothing after it: make one with "
                      "`openssl pkey -pubout -outform DER`")
    if not MIN_BITS <= key.modulus.bit_length() <= MAX_BITS or key.exponent != EXPONENT:
        raise Refused(f"the key is RSA of {key.modulus.bit_length()} bits with the exponent {str(key.exponent)[:20]}; a "
                      f"publisher's has {MIN_BITS} to {MAX_BITS} bits and the exponent {EXPONENT}: make a new one")
    return key


def key_id(der: bytes) -> str:
    return hashlib.sha256(der).hexdigest()


def trusted(doc, where: str) -> dict[str, TrustedKey]:
    """The keys of one list of publishers (``{"publishers": [{"id", "name", "keys": [{"key", "public", "until"?}]}]}``) by
    their ids. ``where``: what the list is called in a refusal. Anything it may not hold is refused, never skipped: a
    misspelled ``until`` would be a key that never ends."""
    out: dict[str, TrustedKey] = {}

    def table(x, need: set, may: set = frozenset()) -> dict:
        if not isinstance(x, dict) or not need <= set(x) <= need | may:
            raise Refused(f"{where}: each of its tables holds {', '.join(sorted(need))}"
                          f"{' (and may hold ' + ', '.join(sorted(may)) + ')' if may else ''}, and nothing else: correct it")
        return x

    def rows(x) -> list:
        if not isinstance(x, list):
            raise Refused(f"{where}: publishers, and the keys of each, are lists: correct it")
        return x

    ids = set()
    for p in rows(table(doc, {"publishers"}, {"remark"})["publishers"]):
        table(p, {"id", "name", "keys"})
        if not _is(p["id"], _ID) or not _is_name(p["name"]) or p["id"] in ids:
            raise Refused(f"{where}: each publisher has an id of its own (small letters, digits and hyphens) and a name: "
                          f"correct it")
        ids.add(p["id"])
        for k in rows(p["keys"]):
            table(k, {"key", "public"}, {"until"})
            try:
                der = base64.b64decode(k["public"], validate=True)
                until = date.fromisoformat(k["until"]) if "until" in k else None
            except (ValueError, TypeError):
                raise Refused(f"{where}: {p['id']}: public is the key's DER in base64, and until a date like 2027-06-30: "
                              f"correct it") from None
            try:
                public = public_key(der)
            except Refused as exc:
                raise Refused(f"{where}: {p['id']}: {exc}") from None
            if k["key"] != key_id(der):
                raise Refused(f"{where}: {p['id']}: key is not the sha256 of public ({key_id(der)}): check that it is the "
                              f"publisher's key, then correct it")
            if k["key"] in out:
                raise Refused(f"{where}: {p['id']}: the key {k['key'][:12]} is listed twice: keep one")
            out[k["key"]] = TrustedKey(Publisher(p["id"], p["name"], k["key"]), public, until)
    return out


def publishers() -> dict[str, TrustedKey]:
    """The keys this Nova trusts, by their ids: the ones that come with it, and the ones the host adds in the file
    ``NOVA_MODULE_PUBLISHERS`` names. A list that does not read stops everything that asks: it never means "nobody to
    check" or "trust everyone"."""
    out: dict[str, TrustedKey] = {}
    host = os.environ.get("NOVA_MODULE_PUBLISHERS")
    for path, where in [(PUBLISHERS, "nova/publishers.json")] + \
            ([(Path(host), "the file NOVA_MODULE_PUBLISHERS names")] if host else []):
        try:
            source = path.read_bytes()
        except OSError as exc:
            raise Refused(f"{where} cannot be read ({exc.strerror}), so no module package is taken: correct the setting or "
                          f"the file") from None
        more = trusted(_json(source, where, "correct it"), where)
        taken = {t.publisher.id for t in out.values()} & {t.publisher.id for t in more.values()}
        if taken or out.keys() & more.keys():
            raise Refused(f"{where} lists a publisher or a key that comes with Nova: take it out of the file")
        out |= more
    return out


def _signer(body: bytes, source: bytes | None, keys: dict[str, TrustedKey]) -> Publisher:
    """Who signed these bytes, one of ``keys``."""
    if source is None:
        raise Refused("the package is not signed, so no Nova takes it: ask whoever made it to sign it with `nova module "
                      "build --key`")
    said = _json(source, SIGNATURE)
    if set(said) != {"publisher", "key", "algorithm", "signature"} or not _is(said["publisher"], _ID) \
            or not _is(said["key"], _HEX) or said["algorithm"] != ALGORITHM or not isinstance(said["signature"], str):
        raise Refused(f"the package's {SIGNATURE} is not a signature Nova reads ({ALGORITHM}): {AGAIN}")
    key = keys.get(said["key"])
    if key is None:
        raise Refused(f"the package is signed with a key this Nova does not trust ({said['key'][:12]}): if you trust "
                      f"whoever made it, whoever runs this Nova adds their key to the file NOVA_MODULE_PUBLISHERS names")
    if said["publisher"] != key.publisher.id:
        raise Refused(f"the package says {said['publisher']} signed it, and the key is {key.publisher.id}'s: do not use it, "
                      f"and ask {key.publisher.name} for theirs")
    if key.until and clock.real().date() > key.until:
        raise Refused(f"the package is signed with a key {key.publisher.name} used until {key.until}: ask them for a "
                      f"package signed with their new key")
    if not rsa_verify(key.public, body, said["signature"]):
        raise Refused("the package's signature does not fit it, so it was changed after it was signed: do not use it, and "
                      "get it again from whoever made it")
    return key.publisher


# ------------------------------------------------------------------------------------------- read
def missing_libraries(names) -> list[str]:
    """Those of a module's ``libraries`` this Nova does not have. They are looked for, not imported: a name that is not one of
    its own (``os.path``) counts as missing, since looking for it would import what it starts with."""
    return [n for n in names if not _is(n, _LISTS["libraries"][0]) or importlib.util.find_spec(n) is None]


def without_libraries(mid: str, names) -> str:
    """The sentence about a module that needs a library this Nova does not have; "" when it has them all."""
    missing = missing_libraries(names if isinstance(names, list) else [names] if names else [])
    return (f"the module {mid} needs {', '.join(map(str, missing))}, which this Nova does not have: "
            f"{packmod.ASK_FOR_IMAGE} {'it' if len(missing) == 1 else 'them'}") if missing else ""


def read(data: bytes, publishers: dict[str, TrustedKey] | None = None) -> Package:
    """A package a trusted publisher signed and this Nova can run, or ``Refused``. ``publishers``: whom to trust, when not
    ``publishers()``."""
    body, signature, files = _unzip(data)
    package = _signed(body, signature, files, data, publishers)
    said = package.manifest
    try:
        contract.check_requires(f"the module {package.folder}", said["requires_core"])
    except ValueError as exc:
        raise Refused(f"{exc} (update Nova first, or ask for a package made for this one)") from None
    if why := without_libraries(package.folder, said["libraries"]):
        raise Refused(why)
    return package


def read_kept(said, files: list[tuple[str, bytes]], publishers: dict[str, TrustedKey] | None = None) -> Package:
    """The package that a kept copy of a module came in, or ``Refused``: a trusted publisher signed exactly these ``files``.
    ``said``: the ``"package"`` of the copy's document, ``{"manifest": <bytes>, "signature": <bytes>, "sha256": ...}``, the exact
    bytes of the package's two notes. The files and the notes make the one file they came in again, so they are held to what
    ``read`` holds it to; whether this Nova can run the module is the caller's to ask."""
    notes = [said.get(k) for k in ("manifest", "signature")] if isinstance(said, dict) else [None]
    if not all(isinstance(n, bytes) and len(n) <= MAX_NOTE for n in notes):
        raise Refused(f"what is kept of the package is not its {MANIFEST} and its {SIGNATURE}")
    with _of_a_module():
        files = overlay_store.check_files(files, MODULE)
    package = _signed(*notes, files, _zip(*notes, files), publishers)
    if package.sha256 != said.get("sha256"):
        raise Refused("the sha256 kept of the package is not that of the package these files came in")
    return package


def look(data: bytes) -> Package:
    """What a package says of itself, whoever signed it, if anybody: to show a person (``nova module check``), and never
    for a module that is put in."""
    body, signature, files = _unzip(data)
    return _package(body, files, None, data, signature)


# ------------------------------------------------------------------------------------------- build
def _openssl(*args: str, given: bytes = b"") -> bytes:
    """What the ``openssl`` program writes. It asks the terminal itself for a key's passphrase. What it says of a problem is
    not repeated: it holds what it was given for a key."""
    try:
        done = subprocess.run(["openssl", *args], input=given, capture_output=True, check=False)
    except OSError:
        raise Refused("signing needs the openssl program, which is not on this machine: install it, or run this where it "
                      "is") from None
    if done.returncode:
        raise Refused("openssl could not use the private key file: check that it is an RSA private key, and its passphrase "
                      "if it has one")
    return done.stdout


def _sign(body: bytes, key, publisher: str) -> dict:
    if not os.path.isfile(key):
        raise Refused("the private key file is not there: --key names a file, never the key itself")
    der = _openssl("pkey", "-in", os.fspath(key), "-pubout", "-outform", "DER")
    public = public_key(der)
    signature = base64.b64encode(_openssl("dgst", "-sha256", "-sign", os.fspath(key), given=body)).decode()
    if not rsa_verify(public, body, signature):
        raise Refused("openssl's signature does not fit the package: check that the private key file is not being changed")
    return {"publisher": publisher, "key": key_id(der), "algorithm": ALGORITHM, "signature": signature}


def build(folder, *, key=None, publisher: str | None = None, source: str | None = None) -> tuple[str, bytes]:
    """``(file name, bytes)`` of the module in ``folder``, the same bytes whenever its files are the same. ``key``: the
    private key file ``publisher`` signs with; without it the package is not signed and no Nova takes it. ``source``: the
    commit the files are from. None of the module's code is run."""
    if bool(key) != bool(publisher):
        raise Refused("a signature needs both: the private key file (--key) and who signs with it (--publisher)")
    with _of_a_module():
        name, files = overlay_store.read_folder(folder, of=MODULE)
    with tempfile.TemporaryDirectory(prefix="nova-module-") as tmp:     # what is checked is the very bytes that are packed
        overlay_store.write(Path(tmp) / name, files, of=MODULE)
        try:
            packmod.load_module(str(Path(tmp) / name), run_code=False)
            for path, code in (packmod._code(Path(tmp) / name) or {}).items():
                compile(code, path, "exec", dont_inherit=True)
                if path == "pack.py" and (gone := packmod.declares_gone(code)):
                    raise ValueError(f"{gone[0]} is no longer read: {packmod.GONE_TABLES[gone[0]]}")
        except FileNotFoundError:
            raise Refused(f"{name} holds no {OWN}, so it is not a module's folder: name the folder that does") from None
        except (ValueError, SyntaxError) as exc:
            raise Refused(f"the module does not read, so it is not packaged: {exc}") from None
    said = _says(files)
    body = _text({"format": FORMAT, **said, "files": overlay_store.digest_of(files), "count": len(files),
                  "size": sum(len(d) for _, d in files), **({"source": source} if source else {})})
    data = _zip(body, _text(_sign(body, key, publisher)) if key else None, files)
    look(data)      # held to every rule ``read`` holds it to, but for the signature
    return f"{said['module']}-{said['version']}{SUFFIX}", data
