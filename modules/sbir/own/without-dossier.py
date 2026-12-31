def note(input, said):
    """The line on the submission, by its lead; with no lead the field alone says it."""
    return {"comment": said} if (input.get("params") or {}).get("by") else {}


def run(input):
    if input["record"]["fields"].get("dossier"):
        return {"output": {"summary": "The submission has its deep research."}}
    said = "No deep research is on this submission: it could not be saved, and the SME went on to the fill without it."
    return {"set": {"dossier_note": said}, **note(input, said), "output": {"summary": said}}
