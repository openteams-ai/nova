"""The two pages this module had are views: "SBIR topics and submissions" (``views/sbir-month.json``) and "What is still open in each
submission" (``views/sbir-still-open.json``). Their old addresses lead there."""


def may(hub, member) -> bool:
    """Who is offered the link on the list of submissions: a person who may read batches or submissions at all."""
    return member.get("kind") == "person" and any(hub.may_read(member, t) for t in ("SbirBatch", "SbirPackage"))


PAGES = {"sbir.month": {"title": "SBIR topics and submissions", "moved": "/views/sbir-month", "may": may, "list_of": "SbirPackage",
                        "exists": lambda hub: hub.record_type("SbirBatch") is not None and hub.record_type("SbirPackage") is not None},
         "sbir.still-open": {"title": "What is still open in each submission", "moved": "/views/sbir-still-open", "may": may, "list_of": "SbirPackage",
                             "exists": lambda hub: hub.record_type("SbirPackage") is not None}}
