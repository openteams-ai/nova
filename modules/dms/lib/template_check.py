"""The upload check of a Word, Excel or PowerPoint template: ``dms.template-file``. When the file of a document changes to a
``.dotx``, ``.xltx`` or ``.potx`` it is read here, with no help from Collabora, and the save is refused with each problem in words,
naming the part of the file it was found in. A problem is something that would make the template misfill or be unsafe to
read; a field that is simply not filled (a picture, a check box) is a note (:func:`notes`), not a refusal.

Formulas are never judged: a named cell may hold one, and a value that starts with ``=`` is not refused."""

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
CHECKED = {"dotx", "dotm", "xltx", "xltm", "potx", "potm"}          # the extensions whose file is checked on upload
MAX_PROBLEMS = 20                                    # problems said in one refusal; the rest are counted
_KINDS = {"plain-text": "a plain-text field", "rich-text": "a rich-text field", "date": "a date field",
          "drop-down-list": "a drop-down list", "combo-box": "a combo box", "picture": "a picture field",
          "checkbox": "a check box"}


def _f():
    return lib.office_flip   # noqa: F821 - lib/office_flip.py, run first


def package_problems(zf, ext: str, main: str, strict_ns: str) -> list[str]:
    """What is wrong with the package as a whole, whatever its kind: macros, Strict Open XML (a main part in the Strict
    namespace)."""
    f, out = _f(), []
    names = zf.namelist()
    macro = next((n for n in names if "vbaproject" in n.lower() or "vbadata" in n.lower()), None)
    types = f.xml_text(zf, "[Content_Types].xml") or ""
    if ext in ("dotm", "xltm", "potm"):
        out.append(f"The file is a macro-enabled template (.{ext}): save it as .{ext[:-1] + 'x'} without macros "
                   f"([Content_Types].xml).")
    elif macro or "macroEnabled" in types or "macroenabled" in types.lower():
        where = macro or "[Content_Types].xml"
        out.append(f"{where} holds macros: a template cannot carry macros: save it as .{ext} without them.")
    head = (f.part_bytes(zf, main) or b"")[:4096]
    if strict_ns.encode() in head:
        out.append(f"{main} is in Strict Open XML: save it again as an ordinary template (Word or Excel's normal "
                   f".{ext} type), not the Strict form.")
    return out


def word_problems(zf, ext: str) -> list[str]:
    f, wc, out = _f(), lib.word_controls, []   # noqa: F821
    main = f.main_part(zf, "word/document.xml")
    root = f.xml_root(zf, main)
    if root is None:
        return [f"The file has no {main}: it is not a Word template."]
    out += package_problems(zf, ext, main, "purl.oclc.org/ooxml/wordprocessingml")
    xml = f.xml_text(zf, main)
    controls = wc.scan(xml)
    if len(controls) != sum(1 for _ in root.iter("{%s}sdt" % W_NS)):
        return out + [f"{main} cannot be read reliably (its fields are not as Word writes them): save it again from Word."]
    fields = [c for c in controls if c.kind != "other"]

    def name(c) -> str:
        return c.alias or c.tag or c.shown[:40] or f"field {c.index + 1}"

    def untagged(c) -> str:
        if c.alias:
            return f'The field "{c.alias}"'
        return f'The {_KINDS.get(c.kind, "a field")[2:]} showing "{c.shown[:40]}"' if c.shown else f"Field {c.index + 1}"
    for c in fields:
        if not c.tag.strip():
            out.append(f"{untagged(c)} has no tag ({main}): give it one in Word (Properties), so it can be filled.")
    tags: dict[str, list] = {}
    for c in fields:
        if c.tag.strip():
            tags.setdefault(c.tag, []).append(c)
    for tag, got in tags.items():
        if len(got) > 1:
            out.append(f'The tag "{tag}" is used by {len(got)} fields ({", ".join(dict.fromkeys(name(c) for c in got))}): '
                       f"give each field its own tag ({main}).")
    for c in fields:
        if c.kind in wc.FILL_IN:
            inner = [k for k in c.kids if k.kind != "other"]
            if inner:
                out.append(f'The field "{name(c)}" holds another field inside it ("{name(inner[0])}"'
                           f'{" and others" if len(inner) > 1 else ""}): fields cannot be nested ({main}).')
    if ext == "dotx" and not any(c.kind in wc.FILL_IN for c in fields):
        out.append(f"The template has no fill-in fields (text, rich text, date, drop-down or combo-box fields in "
                   f"{main}): upload it as a plain .docx.")
    return out


def excel_problems(zf, ext: str, data: bytes) -> list[str]:
    f, out = _f(), []
    names = zf.namelist()
    main = f.main_part(zf, "xl/workbook.xml")
    out += package_problems(zf, ext, main, "purl.oclc.org/ooxml/spreadsheetml")
    for label, prefixes, why in (
            ("a pivot table", ("xl/pivottables/", "xl/pivotcache/"), "pivot tables and their caches are not kept"),
            ("an external link", ("xl/externallinks/",), "a link to another workbook is not followed"),
            ("a data connection", ("xl/connections.xml", "xl/querytables/"), "a data connection is not run")):
        hit = next((n for n in names if n.lower().startswith(prefixes)), None)
        if hit:
            out.append(f"{hit} is {label}: {why}: take it out of the template.")
    if out and any("Strict Open XML" in p for p in out):
        return out  # a Strict workbook is not read any further
    out += lib.xlsx_fill.fill_problems(data)   # noqa: F821
    return out


def powerpoint_problems(zf, ext: str, data: bytes) -> list[str]:
    f = _f()
    main = f.main_part(zf, "ppt/presentation.xml")
    out = package_problems(zf, ext, main, "purl.oclc.org/ooxml/presentationml")
    if any("Strict Open XML" in p for p in out):
        return out  # a Strict presentation is not read any further
    return out + lib.pptx_fill.name_problems(data, "potx")   # noqa: F821 - a .potm is checked as its .potx would be


def file_problems(data: bytes, ext: str) -> list[str]:
    """Every problem of a template's file, in words naming the part it was found in; [] when it is as a template should
    be. ``ext``: ``dotx``, ``xltx`` or ``potx`` (``dotm``, ``xltm`` and ``potm`` are refused for their macros). An unreadable file is the one
    problem."""
    f = _f()
    ext = (ext or "").lower().lstrip(".")
    if ext not in CHECKED:
        return []
    try:
        zf = f.open_zip(data)
        if ext in ("dotx", "dotm"):
            out = word_problems(zf, ext)
        elif ext in ("potx", "potm"):
            out = powerpoint_problems(zf, ext, data)
        else:
            out = excel_problems(zf, ext, data)
    except f.OfficeError as e:
        out = [str(e)]
    if len(out) > MAX_PROBLEMS:
        out = out[:MAX_PROBLEMS] + [f"And {len(out) - MAX_PROBLEMS} more."]
    return list(dict.fromkeys(out))


def notes(data: bytes, ext: str) -> list[str]:
    """What a template has that Nova leaves as it is, in words (not a refusal): the pictures and check boxes of a Word
    template are not filled."""
    f = _f()
    try:
        zf = f.open_zip(data)
        main = f.main_part(zf, "word/document.xml")
        xml = f.xml_text(zf, main)
        if xml is None or (ext or "").lower() not in ("dotx", "docx"):
            return []
        got = lib.word_controls.scan(xml)   # noqa: F821
    except f.OfficeError:
        return []
    out = []
    for c in got:
        if c.kind in ("picture", "checkbox"):
            out.append(f"{c.alias or c.tag or 'A field'} is {_KINDS[c.kind]}: it is not filled, and stays as the template has it.")
    return list(dict.fromkeys(out))


def check_template_file(record: dict, hub, before=None) -> list[str]:
    """``dms.template-file``, a rule of every write of a document: when the document's file is a ``.dotx``, an ``.xltx`` or a ``.potx``
    (or a macro-enabled one, which is refused) and the file is new or has changed, each problem of the template is said.
    A file that did not change is not read again, so a template already kept is never refused for what it was."""
    att = record.get("file") if isinstance(record.get("file"), dict) else None
    if not att or not att.get("blob"):
        return []
    from nova import filetext
    ext = filetext.extension(att.get("name") or "")
    if ext not in CHECKED:
        from nova.integrations import collabora
        ext = collabora.extension("", att.get("contentType") or "")
    if ext not in CHECKED:
        return []
    was = (before or {}).get("file") if isinstance((before or {}).get("file"), dict) else None
    if was and was.get("blob") == att["blob"]:
        return []
    got = hub.db.get_file(att["blob"])
    if got is None:
        return []
    return file_problems(got[0], ext)
