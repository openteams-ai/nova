def run(input, nova):
    """Adds up the deals: what was won in the last seven days, what is still open (by stage, as a bar chart), and what is late."""
    import json
    from datetime import date, timedelta
    today = date.fromisoformat(input["today"])
    week_ago = today - timedelta(days=7)
    won, before, open_, late = [], [], [], []
    # the open states of "Deal stages", in the workflow's order and with its labels
    labels = {"lead": "Lead", "quoted": "Quoted", "negotiating": "Negotiating"}
    stages = {state: 0 for state in labels}
    for deal in nova.records.find("Deal", {}, sort="closes", limit=200):
        d = deal["fields"]
        closes = date.fromisoformat(d["closes"]) if d.get("closes") else None
        who = " ".join(w.capitalize() for w in str(d.get("rep") or "").split("/")[-1].split("-"))
        line = (d["customer"], round(d.get("value") or 0), d.get("next_step") or "", closes, labels.get(deal["state"], deal["state"]).lower(), who)
        if deal["state"] == "won" and closes and week_ago <= closes < today:
            won.append(line)
        elif deal["state"] == "won" and closes and week_ago - timedelta(days=7) <= closes < week_ago:
            before.append(line)
        elif not deal["finished"]:
            open_.append(line)
            stages[deal["state"]] += line[1]
            if closes and closes < today:
                late.append(line)

    def money(rows):
        return f"${sum(r[1] for r in rows):,}"

    def day(d):
        return f"{d:%B} {d.day}, {d.year}"

    def span(a, b):
        first = f"{a:%B} {a.day}" + ("" if a.year == b.year else f", {a.year}")
        return f"{first} to " + (str(b.day) if (a.year, a.month) == (b.year, b.month) else f"{b:%B} {b.day}") + f", {b.year}"

    won.sort(key=lambda r: -r[1])
    ranked = sorted(open_, key=lambda r: -r[1])
    said = [f"Won last week: {money(won)} from {len(won)} deals."]
    said += [f"- **{name}**, ${value:,}" for name, value, *_ in won]
    said.append(f"Still open: {money(open_)} across {len(open_)} deals. The three largest:")
    said += [f"- **{name}**, ${value:,}, {stage}" for name, value, _, _, stage, _ in ranked[:3]]
    said.append(f"The other {len(ranked[3:])} open deals together: {money(ranked[3:])}.")
    said.append(f"Late: {len(late)} deals.")
    said += [f"**{name}**, ${value:,}, was due to close {closes:%B} {closes.day}. Next: {step[:1].lower() + step[1:]}. ({who})"
             for name, value, step, closes, _, who in late]
    change = sum(r[1] for r in won) - sum(r[1] for r in before)
    change = f"{'+' if change >= 0 else '-'}${abs(change):,}"
    # open value by stage, as bars: drawn here so that it is low, in the headings' blue, with the amounts in dollars
    bars, top = [], max(stages.values()) or 1
    for i, (name, value) in enumerate(stages.items()):
        y, w = 6 + i * 34, round(440 * value / top, 1)
        bars.append(f"<text x='118' y='{y + 18}' text-anchor='end' font-size='14' fill='#1f2933'>{labels[name]}</text>"
                    f"<rect x='130' y='{y}' width='{w}' height='26' fill='#1f5f8b'/>"
                    f"<text x='{138 + w}' y='{y + 18}' font-size='14' font-weight='bold' fill='#1f2933'>${value:,}</text>")
    chart = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 680 108' width='680' height='108' "
             "font-family='Helvetica, Arial, sans-serif'>" + "".join(bars) + "</svg>")
    return {"output": {"week": span(week_ago, today - timedelta(days=1)), "week_date": week_ago.isoformat(), "won_amount": sum(r[1] for r in won),
                       "open_amount": sum(r[1] for r in open_), "open_count": len(open_),
                       "change_amount": sum(r[1] for r in won) - sum(r[1] for r in before), "won": money(won), "still_open": money(open_),
                       "change": change, "open_deals": str(len(open_)),
                       "figures": "\n".join(said), "chart": chart}}
