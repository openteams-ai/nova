"""Fix of the re-walk of the SBIR submission, lane "echo": the analyst agent's answer to a field may not just copy that field's own
guidance, now that the form shows each field's guidance at the end of its line (dms 54)."""
from test_openteams_sbir import firm  # noqa: F401  (the fixture shared with the batch tests)

LONG = ("Describe the technical problem the company will work on and why it is hard, in two or three paragraphs written for a reviewer "
        "who knows the field. Say what is new about the approach, what the company will build and test in the first phase, and how the "
        "result will be measured against what is done today by others in the same field and by the agency itself")
CUT = LONG[:120].rsplit(" ", 1)[0] + "…"   # the words dms 54 leaves when a long guidance is trimmed: cut at a word, ending in an ellipsis
SHORT = "Name the company's principal investigator and say where they work."


def _line(tag, title, guidance=None):
    """One field's line of the form, as the next-to-fill provider writes it."""
    return f'- {tag}: {title} (shows the template\'s guidance) — near: "Section 3"' + (f' — guidance: "{guidance}"' if guidance else "")


def _ctx(*lines, tags):
    form = "Document S-1 Technical volume: 3 of its fields to fill.\n" + "\n".join(lines)
    return {"run": {"record": ""}, "step": {"id": "fill"}, "context": {"provider:dms-next-to-fill": {"tags": list(tags), "form": form}}}


def refused(firm, ctx, **answers):
    out = firm._lib.fill.guard_fill({"fields": [f"{t} | {v}" for t, v in answers.items()], "gaps": ""}, ctx, firm)
    return [p for p in out if "only repeat the form's own guidance words" in p]


def test_an_answer_equal_to_the_fields_guidance_is_refused_naming_the_tag(firm):
    ctx = _ctx(_line("pi", "Principal investigator", SHORT), _line("approach", "Approach", "Say how."), tags=["pi", "approach"])
    why = refused(firm, ctx, pi=SHORT.upper().replace(" ", "   "), approach="Our plain answer, written by the company, about the approach.")
    assert len(why) == 1 and why[0].endswith(": pi")   # the case and the spacing do not hide a copy; only the copied tag is named


def test_an_answer_that_begins_with_the_words_of_a_trimmed_guidance_is_refused(firm):
    assert CUT.endswith("…") and len(CUT) < len(LONG)
    ctx = _ctx(_line("problem", "The problem", CUT), tags=["problem"])
    assert refused(firm, ctx, problem=CUT[:-1] + " and then some more words the agent added at the end.")
    assert refused(firm, ctx, problem=CUT)
    assert refused(firm, ctx, problem=CUT[:-1].rstrip())   # the cut words alone, without the ellipsis


def test_an_answer_that_shares_a_few_words_with_the_guidance_is_a_real_answer_and_is_accepted(firm):
    ctx = _ctx(_line("pi", "Principal investigator", SHORT), _line("problem", "The problem", CUT), tags=["pi", "problem"])
    answers = {"pi": "Ada Example is the principal investigator and works at the company's lab in Halifax.",
               "problem": "Describe the technical problem? It is the build time of the firm's mesh solver, which we will halve."}
    assert refused(firm, ctx, **answers) == []
    assert firm._lib.fill.guard_fill({"fields": [f"{t} | {v}" for t, v in answers.items()], "gaps": ""}, ctx, firm) == []


def test_a_field_with_no_guidance_is_unaffected_and_the_whole_line_check_still_holds(firm):
    ctx = _ctx(_line("a", "A field with no guidance"), _line("b", "Another", SHORT), tags=["a", "b"])
    assert firm._lib.fill.guard_fill({"fields": ["a | Name the company's principal investigator and say where they work.", "b | A real answer."], "gaps": ""},
                                     ctx, firm) == []   # a's line carries no guidance, so another field's guidance is not its own
    line = _line("a", "A field with no guidance")
    why = firm._lib.fill.guard_fill({"fields": [f"a | {line}", "b | A real answer."], "gaps": ""}, ctx, firm)
    assert any("only repeat the form's own guidance words" in p and p.endswith(": a") for p in why)   # a whole form line is still caught
