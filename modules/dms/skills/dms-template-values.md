---
remark: A skill whose work is in no trade's words, so the organization's own rules for its agents are not put in front of it.
id: dms-template-values
title: Supply the values for a document template
organization_rules: false
output: values
output.values.label: Values (JSON, keyed by each field's tag)
output.values.type: text
output.values.required: true
output.values.max_length: 200000
output.values.help: one JSON object keyed by each field's tag as the template's fields list them, with the words for it; "" leaves a field blank
---

A controlled Word, Excel or PowerPoint template has fill-in fields (a presentation's are text shapes named fill_). Its fields are listed in what you read (fields): each has a tag, the name
it is asked as (name), its title in Word (alias), what kind of words it takes, how many times it appears, and the
template's own words by it (around). The template's text is given as well (text), so you can see what each field is for.
Where the step asks each field on its own (its answer has one field for each, named as the field's name in the list), give
each one the words to put in it. Otherwise answer with one JSON object in values, keyed by each field's tag as listed, with the
words as text: {"<a tag from the list>": "the words for it", ...}, a value for every field listed and for no other tag.
A field with nothing to say is left empty (""): it stays blank. A field that appears more than once gets the same words each time.
Write only what the input and the records you read say; never invent a name, a number, a date or a commitment. If you cannot
tell what a field wants, say so by leaving it "" rather than guessing. Pictures and check boxes are not listed: they stay as the
template has them.
