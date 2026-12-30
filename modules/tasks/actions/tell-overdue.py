def run(input):
    task = input["record"]
    due = task["fields"]["due"]
    if task["state"] in ("done", "wont-do") or not due or task["fields"]["overdue_told"] == due:
        # the clock that started this read the task a moment before
        return {"output": {"told": False, "summary": "Nothing to say: it is finished, has no due date, or they were told."}}
    return {"set": {"overdue_told": due},
            "notice": {"text": [{"key": task["ref"]}, f" was due on {due}"], "urgent": True},
            "output": {"told": True, "summary": f"It was due on {due}: whoever has it was told."}}
