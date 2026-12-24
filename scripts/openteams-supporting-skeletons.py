#!/usr/bin/env python3
"""Make the skeletons of the supporting documents an SBIR submission may need, as Word files for a submission template.

    scripts/openteams-supporting-skeletons.py OUT        write the Word files and "Field definitions.xlsx" into the folder OUT
    scripts/openteams-supporting-skeletons.py --list     print each document's title, file and "Needed only when" line, as JSON

A submission template is an organization's own data and is not in this repository. These files hold no organization's text: neutral
headings, and fill-in fields (content controls) that show what goes in each. The wording is a start, for a person who knows the
agency's rules to check and correct before the template is released. A solicitation may name its own form, and then that form is the one to send.

To use them, on a draft of the template: add each file as a document, write its line (``--list``) at **Needed only when**, and add the
rows of "Field definitions.xlsx" to the template's own field list. The rows matter: they say which fields only a person answers (who
signs, what is certified, what somebody else promises). Then have the template released. Nothing here writes to a Nova.

What a document never does: speak or sign for somebody. A letter that somebody else signs says the facts the company knows, and leaves
their promise, their name, their signature and its date to them. A certification leaves every statement for the person who makes it. The
agency's own forms are never copied: where one is needed the skeleton is a cover note that says which, and what to attach. Every document has at
least one field an agent answers, because an agent is only ever shown a document that has one. No disclosure of foreign affiliations
is here: it is typed into the agency's own web form.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

FIELD_LIST = "Field definitions.xlsx"
HEAD = ["Tag", "Title", "What goes in it", "Example", "Kind", "Limit", "Choices", "Required", "Answered by", "Source"]
A, P = "agent", "person"
SHORT, WORDS, NUMBER, DATE = "short text", "narrative", "number", "date"
KNOWN = {"proposal_key": "Proposal", "topic_number": "Topic number", "topic_title": "Topic title", "agency": "Agency",
         "solicitation_number": "Solicitation"}   # what Nova knows of a submission and fills itself: no row of the field list here
ABOUT = "\n".join(["| About the proposal | |", "|---|---|", *[f"| {title} | @@{tag}@@ |" for tag, title in KNOWN.items()]])
TOPIC, OURS, RULES = "the topic", "company documents", "the solicitation"


def signed(tag: str, whose: str) -> tuple[str, list]:
    """The place where somebody signs, and its fields: always a person's."""
    return (f"## Signature\n\nName and title: @@{tag}_name@@\n\nSignature: @@{tag}_signature@@\n\nDate signed: @@{tag}_signed_on@@",
            [(f"{tag}_name", "Name and title of the signer", f"The name and title of the person who signs for {whose}. That person writes it.", SHORT, "", P, ""),
             (f"{tag}_signature", "Signature", f"The signature of the person who signs for {whose}.", SHORT, "", P, ""),
             (f"{tag}_signed_on", "Date signed", "The day it was signed, by the person who signed it.", SHORT, "", P, "")])


def one(title: str, when: str, body: str, fields: list, signs: tuple[str, str] | None = None) -> dict:
    """One skeleton: its title, when it is needed, its body (markdown, ``@@tag@@`` where a field stands) and its fields' rows."""
    more, rows = signed(*signs) if signs else ("", [])
    return {"title": title, "needed_when": when, "body": f"# {title}\n\n{ABOUT}\n\n{body.strip()}\n\n{more}".strip() + "\n", "fields": fields + rows}


SKELETONS = [
    one("Letter of support", "a partner, a customer or a user outside the company gives a letter for this proposal", """
## The request

To: @@support_from@@

@@support_request@@

## Outline of the letter

What the proposed work is, in words the writer can use:

@@support_work@@

How the writer's organization knows the company, as the company's documents say:

@@support_history@@

What the writer's organization needs, and what it will do (its own words):

@@support_statement@@
""", [("support_from", "Who is asked for the letter", "The organization and the person asked, only when the company's documents name them.", SHORT, "200 characters", A, OURS),
      ("support_request", "What the letter is asked for", "Two or three sentences: what the proposal is, what the letter should cover and by when it is needed.", WORDS, "120 words", A, TOPIC),
      ("support_work", "The proposed work in short", "The work and its aim, in plain words, the same as in the technical volume.", WORDS, "150 words", A, TOPIC),
      ("support_history", "How they know the company", "Work done together or contact so far, only what the company's documents show.", WORDS, "120 words", A, OURS),
      ("support_statement", "What the writer needs and offers", "What the writer's organization says it needs, and what it is ready to do. The writer's own words, never the company's.", WORDS, "250 words", P, "")],
        ("support", "the organization that gives the letter")),

    one("Technical data rights assertions", "the company will deliver technical data or software that it made with its own money, or that has limits on its use", """
The company asserts that the use, release or disclosure of the technical data or computer software below should be restricted.

What is to be delivered with restrictions:

@@rights_items@@

Why each may be restricted (who paid for it, and when it was made):

@@rights_basis@@

The rights asserted for each:

@@rights_category@@

Who asserts the restrictions:

@@rights_holder@@
""", [("rights_items", "Data or software with restrictions", "One line for each item: its name and what it is, only items the company's documents name.", WORDS, "300 words", A, OURS),
      ("rights_basis", "Basis for the restriction", "For each item, who paid for its development, as the company's documents say.", WORDS, "300 words", A, OURS),
      ("rights_category", "Rights asserted", "For each item, the category of rights the solicitation allows. A decision of the company.", WORDS, "150 words", P, RULES),
      ("rights_holder", "Who asserts the restrictions", "The company or person who holds the rights, for each item.", SHORT, "200 characters", A, OURS)],
        ("rights", "the company")),

    one("Funding agreement certification", "the agency asks for the funding agreement certification with the proposal, or before the award", """
The certifications are made on the agency's own form. This page gathers what the person who makes them needs, and certifies nothing.

Where the agency asks for it, and the form it names:

@@funding_form@@

What the company's documents say on ownership, size, where the work is done and who leads it:

@@funding_facts@@

What the person who signs has checked and decided on each statement:

@@funding_statement@@
""", [("funding_form", "The form and where it is asked for", "The name of the form and the part of the solicitation that asks for it.", SHORT, "300 characters", A, RULES),
      ("funding_facts", "Facts for the person who signs", "One line for each fact, with the document it comes from. Facts only: no statement that a rule is met.", WORDS, "300 words", A, OURS),
      ("funding_statement", "What is certified", "The answer to each statement of the form, by the person who signs it.", WORDS, "", P, "")],
        ("funding", "the company")),

    one("Lifecycle certification", "the agency asks for the certification that is made during the award, or a plan for it, with the proposal", """
The certification is made on the agency's own form, at the times the award sets. This page gathers what the person who makes it needs, and certifies nothing.

When it is asked for, and the form it names:

@@lifecycle_when@@

Facts on the share of the work the company does, who leads it and where it is done:

@@lifecycle_facts@@

What the person who signs has checked and decided on each statement:

@@lifecycle_statement@@
""", [("lifecycle_when", "When it is asked for", "The times and the form, as the solicitation gives them.", SHORT, "300 characters", A, RULES),
      ("lifecycle_facts", "Facts for the person who signs", "One line for each fact, the same as in the cost and technical volumes.", WORDS, "300 words", A, OURS),
      ("lifecycle_statement", "What is certified", "The answer to each statement of the form, by the person who signs it.", WORDS, "", P, "")],
        ("lifecycle", "the company")),

    one("Allocation of rights", "a research institution takes part, and the agency asks how the two share rights in what is made", """
An outline of the agreement between the company and the research institution on intellectual property and on follow-on work. It binds nobody
until both have agreed it and signed their own agreement.

The research institution:

@@allocation_partner@@

What each brings to the work:

@@allocation_background@@

What the two have agreed on rights in what is made, on publication and on follow-on work:

@@allocation_terms@@
""", [("allocation_partner", "The research institution", "Its name, only when the company's documents name it for this work.", SHORT, "200 characters", A, OURS),
      ("allocation_background", "What each brings", "What each has already that the work uses, as the documents say.", WORDS, "250 words", A, OURS),
      ("allocation_terms", "What the two agreed", "The terms both have agreed. A decision of the two, never a proposal written as agreed.", WORDS, "400 words", P, "")],
        ("allocation", "the company")),

    one("Joint venture eligibility cover note", "the company proposes as a joint venture", """
This note goes with the agency's own form for joint ventures. It is not that form, and does not replace it.

The form that is needed, and where it is asked for:

@@venture_form@@

The members of the joint venture, as the company's documents name them:

@@venture_members@@

What is to be attached to the form (the agreement, each member's registration):

@@venture_attach@@

What is still to be settled before the form is signed:

@@venture_open@@
""", [("venture_form", "The form needed", "The agency's form by its name or number, and the part of the solicitation that asks for it.", SHORT, "300 characters", A, RULES),
      ("venture_members", "Members of the joint venture", "One line for each member, only those the documents name.", WORDS, "150 words", A, OURS),
      ("venture_attach", "What to attach", "One line for each paper the solicitation asks for with the form.", WORDS, "150 words", A, RULES),
      ("venture_open", "What is still to be settled", "What the person who signs the form has still to settle, or that nothing is.", WORDS, "150 words", P, "")]),

    one("Export control form cover note", "the topic is marked as export controlled, or the agency asks for the export control form (DD 2345)", """
This note goes with the agency's own export control form (DD 2345). It is not that form, and does not replace it.

Why the form is needed:

@@export_reason@@

What the company's documents say of its certification (its number and the day it ends):

@@export_status@@

What is to be attached:

@@export_attach@@

Who in the company keeps the certification:

@@export_keeper@@
""", [("export_reason", "Why the form is needed", "Where the topic or the solicitation says the work is export controlled, or asks for the form.", WORDS, "120 words", A, TOPIC),
      ("export_status", "The company's certification", "Its number and the day it ends, only from a company document.", SHORT, "200 characters", A, OURS),
      ("export_attach", "What to attach", "The approved form, or what shows that it was asked for, as the solicitation says.", WORDS, "120 words", A, RULES),
      ("export_keeper", "Who keeps the certification", "The person in the company who answers for it.", SHORT, "120 characters", P, "")]),

    one("Additional cost information", "the cost volume needs more explanation than its form holds, or the agency asks for the basis of a cost", """
What needs explaining, and the line of the cost volume it is of:

@@cost_items@@

How each amount was worked out:

@@cost_basis@@

What supports it (a quote, a rate agreement, an earlier invoice), by name:

@@cost_support@@
""", [("cost_items", "Costs to explain", "One line for each cost, with the line of the cost volume it belongs to.", WORDS, "250 words", A, OURS),
      ("cost_basis", "Basis of each cost", "For each, the hours, rates or quantities it comes from. Only numbers the documents give, and the same as in the cost volume.", WORDS, "400 words", A, OURS),
      ("cost_support", "Papers that support it", "One line for each paper the company has.", WORDS, "150 words", A, OURS)]),

    one("Request for technical and business assistance", "the company asks for money for technical and business assistance (TABA)", """
Who gives the assistance: @@taba_provider@@

Contact: @@taba_contact@@

Why they are qualified:

@@taba_qualified@@

What they will do, or the staff or training the money pays for:

@@taba_tasks@@

Hours: @@taba_hours@@

Hourly rate in dollars: @@taba_rate@@

Total asked for in dollars: @@taba_total@@
""", [("taba_provider", "Provider", "The provider the company chose, only when a document names it; or that the money pays for the company's own staff or training.", SHORT, "200 characters", A, OURS),
      ("taba_contact", "Contact", "The provider's contact, as a company document gives it.", SHORT, "200 characters", A, OURS),
      ("taba_qualified", "Why they are qualified", "Their experience with this kind of help, as the documents show.", WORDS, "150 words", A, OURS),
      ("taba_tasks", "Tasks, staff or training", "One line for each task, hire or course, and what it brings to the project.", WORDS, "250 words", A, OURS),
      ("taba_hours", "Hours", "The provider's hours in all.", NUMBER, "at least 0", P, ""),
      ("taba_rate", "Hourly rate", "The provider's rate in dollars.", NUMBER, "at least 0", P, ""),
      ("taba_total", "Total asked for", "The amount in dollars, within the most the solicitation allows.", NUMBER, "at least 0", P, "")]),

    one("Consultant agreement letter", "a consultant is named in the proposal", """
One letter for each consultant. The consultant signs it: what stands here before that is only what the company's documents say.

Consultant: @@consultant_who@@

The service:

@@consultant_service@@

Hours: @@consultant_hours@@

Hourly rate in dollars: @@consultant_rate@@

What the consultant agrees to, in the consultant's own words:

@@consultant_agrees@@
""", [("consultant_who", "Consultant", "The consultant's name, only when the documents name them for this work.", SHORT, "200 characters", A, OURS),
      ("consultant_service", "The service", "What the consultant does in the project, the same as in the technical volume.", WORDS, "200 words", A, OURS),
      ("consultant_hours", "Hours", "The hours the consultant and the company agreed, the same as in the cost volume.", NUMBER, "at least 0", P, ""),
      ("consultant_rate", "Hourly rate", "The rate the two agreed, in dollars.", NUMBER, "at least 0", P, ""),
      ("consultant_agrees", "What the consultant agrees to", "The consultant's own words.", WORDS, "150 words", P, "")],
        ("consultant", "the consultant")),

    one("Subcontract statement of work", "a subcontractor does part of the work", """
One statement for each subcontractor.

Subcontractor: @@sub_who@@

The part of the work it does:

@@sub_scope@@

Tasks, what each delivers and when:

@@sub_tasks@@

## Cost of the subcontract

Labour, one line for each kind of work (hours, rate, amount):

@@sub_labour@@

Other costs (materials, travel, indirect costs), one line for each:

@@sub_other@@

Total in dollars: @@sub_total@@

Share of the whole cost, in percent: @@sub_share@@
""", [("sub_who", "Subcontractor", "Its name, only when the documents name it for this work.", SHORT, "200 characters", A, OURS),
      ("sub_scope", "Its part of the work", "What it does and why it is the one to do it, the same as in the technical volume.", WORDS, "250 words", A, OURS),
      ("sub_tasks", "Tasks and deliverables", "One line for each task: what is done, what is delivered and in which month.", WORDS, "300 words", A, OURS),
      ("sub_labour", "Labour", "The subcontractor's own hours and rates, from its quote.", WORDS, "200 words", P, ""),
      ("sub_other", "Other costs", "The subcontractor's other costs, from its quote.", WORDS, "200 words", P, ""),
      ("sub_total", "Total", "The amount of the subcontract in dollars, the same as in the cost volume.", NUMBER, "at least 0", P, ""),
      ("sub_share", "Share of the whole cost", "The subcontract as a percent of the whole cost, within what the solicitation allows.", NUMBER, "0 to 100", P, "")],
        ("sub", "the subcontractor")),
]


def _control(n: int, tag: str, title: str, shown: str, block: bool) -> str:
    from nova.office_write import _x as esc
    ppr = "<w:pPr><w:spacing w:after=\"120\"/></w:pPr>"
    run = f'<w:r><w:rPr><w:color w:val="808080"/></w:rPr><w:t xml:space="preserve">{esc(shown)}</w:t></w:r>'
    return (f'<w:sdt><w:sdtPr><w:alias w:val="{esc(title)}"/><w:tag w:val="{esc(tag)}"/><w:id w:val="{n}"/><w:showingPlcHdr/></w:sdtPr>'
            f'<w:sdtContent>{f"<w:p>{ppr}{run}</w:p>" if block else run}</w:sdtContent></w:sdt>')


def word(lib, skeleton: dict) -> bytes:
    """The skeleton as a Word file: the body in the house style, and a content control at each ``@@tag@@``."""
    say = {f[0]: (f[1], f[2]) for f in skeleton["fields"]} | {t: (title, f"{title}, from the submission") for t, title in KNOWN.items()}
    count = iter(range(101, 1000))

    def put(xml, ctx, styles):
        def field(m, block):
            title, shown = say[m.group(1)]
            return _control(next(count), m.group(1), title, shown, block)

        def run(m):   # words, a field, words: each its own run
            open_, words = m.group(1), re.split(r"@@(\w+)@@", m.group(2))
            keep = lambda w: f'<w:r>{open_}<w:t xml:space="preserve">{w}</w:t></w:r>' if w else ""   # noqa: E731
            return "".join(_control(next(count), w, *say[w], False) if i % 2 else keep(w) for i, w in enumerate(words))
        xml = re.sub(r"<w:p><w:r><w:t[^>]*>@@(\w+)@@</w:t></w:r></w:p>", lambda m: field(m, True), xml)
        return re.sub(r"<w:r>((?:<w:rPr>(?:(?!</w:rPr>).)*</w:rPr>)?)<w:t[^>]*>([^<]*@@\w+@@[^<]*)</w:t></w:r>", run, xml)
    return lib.word_write.edit(lib.word_write.document(skeleton["body"], title=skeleton["title"]), put)


def field_list(lib) -> bytes:
    """The rows of the template's field list for every field of the skeletons, Nova's own left out."""
    rows = [[tag, title, what, "", kind, limit, "", "yes", by, source or ("the person who signs" if tag.endswith(("_name", "_signature", "_signed_on")) else "")]
            for s in SKELETONS for tag, title, what, kind, limit, by, source in s["fields"]]
    return lib.xlsx_write.workbook([{"header": h, "wrap": h in ("What goes in it", "Source")} for h in HEAD], rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("out", nargs="?", help="the folder to write into, made when it is not there")
    ap.add_argument("--list", action="store_true", help="print the documents and when each is needed, as JSON, and write nothing")
    args = ap.parse_args(argv)
    if args.list:
        print(json.dumps([{"title": s["title"], "file": f"{s['title']}.docx", "needed_when": s["needed_when"]} for s in SKELETONS], indent=1))
        return 0
    if not args.out:
        ap.error("name the folder to write into, or give --list")
    from nova import pack
    lib = pack._load_module(ROOT / "modules" / "dms", "dms").lib
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    files = {f"{s['title']}.docx": word(lib, s) for s in SKELETONS} | {FIELD_LIST: field_list(lib)}
    there = sorted(n for n in files if (out / n).exists())
    if there:
        print(f"{len(there)} of these files are in {out} already, and nothing was written: {', '.join(there)}", file=sys.stderr)
        return 1
    for name, data in files.items():
        (out / name).write_bytes(data)
    print(f"{len(SKELETONS)} Word files and the rows of the field list are in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
