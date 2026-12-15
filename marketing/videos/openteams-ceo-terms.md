# Nova and the whitepaper: terms

What goes with the video script `scripts/openteams-ceo.md`: the business words Nova uses, how each one appears on
screen, and the term from *The Distributed AI Economy* (Revision 9) under it. Then a sweep of what the screens say now.

## The terms you use, and the whitepaper idea under each

| Your term | On screen in Nova | Whitepaper term | How they relate |
|---|---|---|---|
| **Agent** | "SBIR analyst agent" (an agent's name ends in "agent"). It's a Team member of kind Agent. | **Cog** (§4.4). As an employed actor: "a Cog engaged through an Op, given identity and memory by the Hub" (§4.2). | An agent has a model, skills, groups, a risk limit and a sponsor. That's the Cog's model, context, tools and permissions, with the Hub's identity attached. |
| **Prompts** | "Skills" ("what agents know how to do"). A prompt block shows "Prompt given to the agent". | Part of a **Frame** (§4.3: "Prompts", "Skills"). | Owned, versioned and approved by a policy owner. |
| *(context)* | Released documents in the document spaces, which the agent reads as its sources | **Frames** and **Organizational Memory** (§3.4) | They're owned, revised and approved: the "intentional and human-accountable context" of §3.4. |
| **Workflows** | "Workflows". Stages on a strip, with moves between them. | **Ops** (§4.5) | Versioned, installed by a module or an overlay, and started by a button, an event or a schedule. |
| **Scheduled tasks** | "On schedule" on a workflow's page. "Check for new topics" runs monthly on the 1st at 09:00. | Op "Triggerable … as a scheduled job" (§4.5) | |
| **Batches** | "SBIR batch": one month's topics | The record of one scheduled run of an **Op**, and what it produced | Each batch is a controlled document, so its review, its decisions and its summary are kept as a released record. |
| **Decisions** | A step shows as "a decision that is signed", and the dialog says "Your decision". Approvals are signed. Send back, return and decline are moves with a required note. | **Gates** (§5.2) | "Guards check. Gates decide." |
| *(checks)* | Refusals in plain words: a required field, a {REQUIRES INPUT} mark that is left, "only comments are kept", "not by" whoever wrote it | **Guards** (§5.1) | Schema checks are the "Schema Guard". Separation of duties and permissions are the "Policy Guard". A person's review is the "Expert Guard". |
| **Permissions** | "Who may do what", groups, and the access schemes (what a group may view, create, edit, delete or move) | Cog "governance parameters" (§4.4) and Hub "user and role management" (§7.6) | |
| **History** | A record's "History" tab | **Track** for one Op run or record (§5.3) | |
| **Audit** | Settings → "Audit": "Track", "Who may do what", "Access report", "Process analytics" | **Tracks**, plus the "audit log browser" (§7.6) | |
| **Revisions** | The "Revisions" tab, "Revision 2", "Revise", "Superseded" | Frame and Op "Versioned" (§4.3 and §4.5). Track "human approvals, edits, or overrides" (§5.3). | |
| *(the organization's Nova)* | The organization. ("Hub" is only a name in the code.) | **Intelligence Hub** (§3.3) | It runs inside the organization's perimeter, with local models by default and hosted models only where allowed. |

## Naming sweep: what Nova's screens say now

I checked the labels in `nova/web`, `modules/dms` and `overlays/openteams` against your terms and against the
glossary in `docs/customizing.md` ("The words people read"). Most of them line up. Four don't, and they're for you to
decide. I haven't changed any code.

1. **The audit page is called "Track".** Settings → Audit → "Track" ("everything that happened, signed and chained").
   The Access report's breadcrumb and the Signatures table's column also say "Track". A record's own tab says
   "History". So a viewer sees the business word in one place and the whitepaper's word in another.
   Options: rename the page to "Audit trail" and keep "Track" out of the screens, or keep "Track" on purpose as the
   one whitepaper word, and say so in the demo. `[EDIT: decide]`
2. **"Prompts" isn't a word on screen.** The screens say "Skills", "Blocks" and "Prompt given to the agent". In the
   demo, say "skills, which are the agent's prompts". Or add "prompts" to the Skills page's description.
   `[EDIT: decide]`
3. **"Permissions" isn't a word on screen.** The screens say "Who may do what", groups and schemes. Also, "Access
   report" is about file access (who opened, changed or exported a file), not permissions. So avoid saying "access"
   for permissions in the demo.
4. **"Guard" shows up in some module help text** (`modules/dms/module.json` summaries such as "held to them by the
   dms-template-values guard"). Ids, keys and code names (`gate`, `guard`, `track`, `Hub`) are not in scope: the
   glossary leaves them as they are.

Consistent already, with no change needed: "revision" (documents) against "version" (workflows, types and skills),
"decision", "workflow", "SBIR batch", "History", "Revisions", "Signatures", and agents named "… agent".
