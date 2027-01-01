def run(input, nova):
    got = input["record"]["fields"].get("assessment") or {}
    rounds, ideas = got.get("rounds") or [], got.get("suggestions") or []

    def say(words, improve=False):
        return {"output": {"improve": improve, "summary": words}}

    if str(input["params"].get("asked_again") or "").strip() in ("True", "true", "score-again"):
        return say("Its SME asked for this score, so what is suggested is theirs to act on.")
    if len(rounds) != 1 or any(s.get("done") for s in ideas):
        return say("The round of changes was made already.")
    if not any(s.get("state") == "open" and s.get("who") == "agent" and s.get("n") for s in ideas):
        return say("No suggestion is one an agent may act on.")
    if not nova.agent_for("improve")["agent"]:
        return say("No agent here can make the changes, so every suggestion is left for a person.")
    return say("The analyst agent makes the changes it may.", True)
