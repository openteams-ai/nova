def words(text):
    return " ".join(str(text or "").split())


def listed(value):
    rows = [value] if isinstance(value, str) else value if isinstance(value, list) else []
    return [words(r) for r in rows if words(r)]


def run(input, nova):
    """What the start's form says: nothing is refused. A settings problem is the start check's to say."""
    cfg = input["organization"].get("sbir") or {}
    said = []
    agencies = nova.records.find("Agency", limit=200, whole=True)
    if agencies == [] and not listed(cfg.get("agencies")):
        try:
            most = int(30 if cfg.get("max_topics") is None else cfg.get("max_topics"))
        except (TypeError, ValueError):
            most = None
        named = " that name one of the words it asks for" if listed(cfg.get("keywords")) else ""
        if most:
            said.append(f"No agency is chosen yet, so this batch takes the new topics of every agency{named}, up to {most}. Add the agencies your "
                        "organization looks at first. The words a topic must name, the programs and the most topics are under Settings.")
    wanted = words(cfg.get("templates_space")) or f"{words(cfg.get('name'))[:40] or 'SBIR'} Templates"
    if not any(words(s["fields"].get("name")).casefold() == wanted.casefold() for s in nova.records.find("Space", where={"name": wanted}, limit=50)):
        said.append(f"There is no space named {wanted} that you may open. The submission templates are kept there: make it by hand, and on its page, "
                    "under Who may see this, limit it to the SBIR lead, manager, subject expert and analyst groups.")
    return {"ok": False, "message": " ".join(said)} if said else {"ok": True}
