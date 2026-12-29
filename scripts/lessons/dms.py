"""The invented organization of the lessons of document control: a community centre with a few procedures. Everyone and everything in
it is invented."""
import io
import zipfile
from pathlib import Path

PACK = Path(__file__).with_name("dms")
PASSPHRASE = "maple street hall"   # as invented as the rest; the lessons say it
PEOPLE = (("david", "David Wilson", "document-controller"), ("sarah", "Sarah Martin", "document-author"), ("emily", "Emily Clark", "staff"))


OPENING = "Opening up in the morning.docx"   # the file the person writing a document picks
TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def word(*paragraphs: str) -> bytes:
    """A small Word file, the same bytes each time."""
    office, package = "http://schemas.openxmlformats.org/officeDocument/2006", "http://schemas.openxmlformats.org/package/2006"
    text = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, body in (
                ("[Content_Types].xml", f'<Types xmlns="{package}/content-types"><Default Extension="xml" ContentType="application/xml"/>'
                 f'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                 f'<Override PartName="/word/document.xml" ContentType="{TYPE}.main+xml"/></Types>'),
                ("_rels/.rels", f'<Relationships xmlns="{package}/relationships"><Relationship Id="r1" '
                 f'Type="{office}/relationships/officeDocument" Target="word/document.xml"/></Relationships>'),
                ("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                 f"<w:body>{text}</w:body></w:document>")):
            z.writestr(zipfile.ZipInfo(name), '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' + body)
    return out.getvalue()


FILES = {OPENING: word("Opening up in the morning", "Unlock the front door at 8:30.", "Turn on the lights in the hall and the kitchen.",
                       "Check that both fire exits are clear.")}
CLOSING = word("Closing up at night", "Check that the hall and the kitchen are empty.", "Turn off the lights.", "Lock both doors.")
KEYS = word("Handling the keys", "Sign for a key when you take one.", "Bring it back the same day.")


def build(hub, lesson: str) -> dict:
    """The organization as ``lesson`` starts: ``{name: record id}`` of what is in it."""
    hub.install(str(PACK))
    installer = {"id": "pack:maple-street", "kind": "installer"}
    for mid, name, group in PEOPLE:
        hub._create_member(installer, {"id": mid, "name": name, "kind": "person", "roles": [group]})
    hub.authz.write([("organization:main", "owner", "member:david")])
    for mid in ("david", "emily"):   # they sign, which asks for it
        hub.set_passphrase(hub.member(mid), mid, PASSPHRASE)
    david, sarah, made = hub.member("david"), hub.member("sarah"), {}

    def make(key: str, kind: str, by: dict, fields: dict) -> None:
        made[key] = hub.create_record(by, kind, fields)["id"]
    make("space", "Space", david, {**hub.space_defaults("Space"), "name": "Centre procedures", "description": "How the centre works, one document for each thing."})
    make("folder", "DocumentFolder", sarah, {"title": "Events", "owned_by": f"Space/{made['space']}"})

    def document(key: str, title: str, number: str, data: bytes, **more) -> dict:
        file = hub.add_file(sarah, "Document", data, f"{title}.docx", TYPE)
        make(key, "Document", sarah, {"title": title, "number": number, "file": file, "status": "draft",
                                      "owned_by": f"Space/{made['space']}", **more})
        return hub.update_record(sarah, f"Document/{made[key]}", {"status": "review"})

    def approve(key: str) -> None:
        run = next(r for r in hub.db.runs.find({"record": f"Document/{made[key]}"}))
        item = next(i for i in hub.db.items.find({"run_id": run["_id"]}) if i["step_id"] == "approve")
        hub.engine.claim(david, item["_id"])
        hub.engine.decide(david, item["_id"], "approve")
    document("keys", "Handling the keys", "SOP-001", KEYS)
    approve("keys")
    document("closing", "Closing up at night", "SOP-002", CLOSING, **({"trainees": ["staff"]} if lesson == "read-and-sign" else {}))
    if lesson == "read-and-sign":
        approve("closing")
    return made
