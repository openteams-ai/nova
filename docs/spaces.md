# Spaces (`spaces`)

A space is the level above everything an organization keeps: a project, a department, a manual, with all that belongs to it. Every
organization has them, because the base organization requires the module (`"requires": ["spaces"]` in `base/base.json`). The module
needs only the core. Of what a space holds it brings one thing, pictures; the rest is other modules' to say.

A `Space` (key `SPACE`) has a name, what it is for, and who may see it when it is private. The sidebar's entry **Spaces** opens as an
outline: every space folded, each opening to what it holds, to the bottom.

The module names no groups. It declares one **scheme**, `spaces`; the organization's lists (`access`,
[Overlays and modules](overlays.md#groups-schemes-and-access)) say who may view, create, edit, delete and move a space and its pictures.
What else is kept in a space has schemes of its own.

## Private spaces

A space is open to whoever may read spaces and what is in them, unless it is marked **Private**. A private space, and
everything kept in it at any depth, is seen only by the people it lists (**Also open to**) and
by who holds a group it lists (**Groups that may see it**). For everyone else it is not there: not in the tree, a list, a search, a
count, a link's name, an answer over MCP or what an agent is shown. (A number that must be unique and is used there is still taken: the
refusal says that and nothing more.) This is the core's scoped access (`members` on the type, `nova/reach.py`), so it is asked in one
place for all of them.

- **It only narrows.** Someone it lists still needs the right to read what is in it (the View lists of `spaces` and of each type's
  scheme), and to write, move or approve there, the lists that say so. The form offers people only: an agent is let in by its group.
- **Who marks a space private and changes its lists** is who may edit a space (the Edit list of `spaces`) and sees it: someone who may
  edit spaces and whom a private space does not list cannot open it or add themselves.
  No group reaches every private space. So a private space that lists nobody is refused, in words, since no one could open it again.
- **At once, both ways.** Someone added sees everything in the space on their next request. Someone taken off, or whose group is
  taken off, sees nothing of it, and the open work they had there goes back to be given to someone else. A record moved into the space
  takes what it holds with it.

## Pictures of what a space holds

A `SpacePicture` (key `PIC`) is a chart or a drawing of what is kept in a space, in the outline beside the rest of it; the sidebar has no list
of them. A space offers **New picture**, a form, and **Draw a picture…**, where you say in words what you want to see. How either works,
and who approves the code of a drawing, is in
[Customizing Nova](customizing.md#a-picture-of-your-data-and-the-drawing-it-is-drawn-with).

- **Who.** The lists of the scheme `spaces`: who may make a space makes its pictures, and who may edit one changes them. A private space's
  pictures are as private as the space.
- **What it draws.** Everything in its space, at any depth, that whoever looks may read. For another place, choose it in the **Place** of a
  line of its data: one of the spaces you may open, any record by its key, or everywhere. Someone who may not open that place is told so,
  and not which it is.
- **Moved to another space,** it draws what that one holds.
- **Drawings.** The form offers the drawings in force and your own drafts.

## Keeping something in a space

A module whose records are kept in spaces requires `spaces` and says so on its own type; nothing is changed here:

```json
{ "id": "Boat", "extends": "Record", "owner": ["Space"] }
```

The boats of a space are then in its outline, a new one is offered there, and they are as private as the space is. A type whose
records nest names itself too (`"owner": ["Space", "Boat"]`, [owner](overlays.md)). A module that wants a field on the space itself adds it
in `extends/types/Space.json`, as `sbir` does.

A type is a space because it says so (`"space": true`, core contract 1.146), not because of its name or of what it holds. A space is
kept in nothing: the core refuses the key on a type that has an owner.

## An organization that had document spaces

Until dms 100 a space was document control's *document space* (`DocumentSpace`, key `DSPACE`, scheme `document-spaces`). With this
version the records become spaces where they are: their ids, keys (`DSPACE-4` stays `DSPACE-4`), links, versions, signatures, history
and lists stay, and a new space is `SPACE-1` and on. Everyone may do exactly what they could before: Nova asks for every member before and
after, and undoes the upgrade when one answer differs. Old addresses, saved filters and tools that name `DocumentSpace` still lead to the
spaces.

The order, each step approved as any module is (one policy owner reviews, another puts it in force):

1. **Install `spaces`.** Nova says it is missing as soon as it starts on this version (Settings, Modules; `nova module list`).
2. **Upgrade `dms`.** It hands the type over. An installed `sbir` names the old type, so it is reviewed first too and is upgraded in the
   same go; `nova module plan dms` says so.
3. **The overlay** needs no change. One that says `document-spaces` or `DocumentSpace` is read by the new names; write `spaces` and
   `Space` in its next version.

Step 2 is one transaction: seconds for a hundred spaces, half a minute for 500, and past that it may need a longer limit on the MongoDB
server ([how long it takes](overlays.md#a-module-gives-one-of-its-types-to-another-module-hand_over-in-modulejson)).

It is refused, and nothing is changed, while a version of one of these definitions or a change to these lists waits for approval, and in
the other cases [Overlays and modules](overlays.md#a-module-gives-one-of-its-types-to-another-module-hand_over-in-modulejson)
lists. An overlay that replaced `DocumentSpace` with a text of its own keeps that text, as `Space`, until it takes the module's:
`"hand_over": [{"to": "spaces", "types": ["Space"]}]` in its next version.
