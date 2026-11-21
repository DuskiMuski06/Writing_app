# Card editor: blocks, typed properties and card-level features

This spec covers features 1–16 from the vvd.world card-editor recording (2026-11-17). It has four parts:

- **Part A (1–6):** typed properties.
- **Part B (7–13):** a block-based card body that replaces sections.
- **Part C (14–16):** templates, the old title offered as an alias, and a sticky card header.
- **Part D:** the order of work.

House rules that apply to everything here:

- Plain text stays plain text: no markup is interpreted, exactly as in sections today.
- Every new control works by keyboard and has an accessible name.
- Colours come only from `theme.css`.
- Every change is undoable through the existing history and survives backups, export, restore and trash.
- Nothing the app ships contains writing content: no example text, prompts, questions or suggested headings. Templates hold only structure the user made (see 14).

Out of scope:

- vvd's publishing ("Hide from published");
- "From the web" image search;
- 3D models and sounds in the asset browser;
- the Tools/Workshop panel.

## Part A. Properties

### A0. Data model changes

- **Card types get one optional level of subtypes:**
  - `CardType.parent: str = ""` is the id of another top-level type.
  - A type with a parent can't itself be a parent.
  - A card of a subtype counts as a card of its parent wherever a reference filters by the parent.
  - The card type form gets a "Subtype of" picker, and the types list groups subtypes under their parent.
  - Built-in types have no parent.
- **New field kind `card_refs`:** a list of card ids, many cards. The existing `card_ref` (one card) stays and keeps working. `FieldDef.ref_types` keeps its meaning for both kinds, and listing a parent type includes its subtypes.
- **Select options get colours:**
  - `FieldDef.option_colors: dict[str, str] = {}` maps an option to a colour, as a tone key `tone-1`…`tone-6` or a `#rrggbb` hex. Tone keys follow the active style; hex is used as-is, through the existing readable-tone helpers (`js/tones.js`).
  - Options without a colour use a neutral chip.
- **Custom properties become typed:** `CustomProperty` gains
  - `kind: FieldKind = text`;
  - `options: list[str]` and `option_colors`;
  - `ref_types: list[str]`;
  - `value: Any`, validated by kind exactly like type fields.

  Existing custom properties load as `text` with their string value.
- **Property layout:** `Card.property_columns: dict[str, int] = {}` maps a row key (`f:<field key>` or `c:<custom id>`) to a column, 0 or 1. Missing means 0. Order within a column is the existing order (`properties`, then `custom_properties`), so it's just reordered.
- **Upgrades:** the card schema goes up by one and type files gain the new keys, both through `schema_upgrade`. Old files load unchanged in meaning.
- **Everything that reads `card_ref` must also read `card_refs`.** That's every module listed by `grep -rln card_ref app`: relations/graph edges, backlinks ("Referenced by"), filters, search, export, history, validation and storage. A card listed in a `card_refs` value is linked exactly as a `card_ref` target is.

### 1. Typed properties added on the card

"Add property" opens a popover:

- **A name field at the top.** Typing filters the existing type fields not yet shown and offers to create a new property with that name.
- **"Type" section:** Text, Number, Select, Date, World date, Yes/No (boolean) and "All cards" (a `card_refs` with no type filter).
- **"References" section:** one row per top-level card type with its icon. A type that has subtypes gets a ▸ submenu listing "Any <type>" and each subtype.

Choosing a type creates a custom property of that kind on this card only.

The property's menu has **"Add to card type"**, which turns it into a field of the card's type (shown on every card of that type, values kept on this card). It asks for confirmation and names the type.

### 2. Edit a property from its label

Clicking a property label opens the same popover, now for that property: a name field showing the current name (rename in place), the type list with the current type ticked, and "Delete" at the bottom.

- **Custom properties:** rename, change type and delete affect only this card.
- **Type fields:** rename and type change apply to the type. Show "Changes this property on all N <type> cards", and the change needs that confirmation. "Delete" here only hides the field from this card (it removes it from `properties`). Removing a field from the type stays in the type form.
- **Converting values when the type changes:**

  | From → to | Rule |
  |---|---|
  | text ↔ longtext | kept |
  | number → text | kept as text |
  | text → number | kept when it parses |
  | select ↔ multiselect | kept: one becomes a one-item list, and a list becomes its first item only after confirmation |
  | `card_ref` → `card_refs` | becomes a one-card list |
  | `card_refs` → `card_ref` | keeps the first card, after confirmation |
  | date → world date and back | kept only where an exact conversion exists |

  - Before applying a change, count the values that can't be converted and say so, for example "3 values can't be converted and will be removed. Undo restores them."
  - Never drop a value silently.

### 3. References that hold several cards

`card_refs` values show as chips: the card's type icon and title in its type colour (the same chip style as card mentions), with × to remove. Clicking a chip opens the card (Ctrl/Cmd-click opens it beside).

Clicking the value area opens a searchable picker:

- **What it lists:** cards matching `ref_types` (subtypes included), each with its icon. Ticked rows are already chosen.
- **Searching:** typing filters by title and alias.
- **Keyboard:** arrows move through the list, Enter toggles the highlighted card, Esc closes.
- **Empty states:** "No matching cards". If no card of that type exists, offer "Create <type> “<typed text>”", which creates the card and adds it.

The single `card_ref` editor gets the same picker, limited to one card, replacing the native `<select>`.

### 4. Subtypes in the reference menu

Covered by A0 and the ▸ submenus in 1. In reference pickers, a subtype's cards are listed under their parent and marked with the subtype's name.

### 5. Select options made while filling in

Select and multiselect values use a picker like 3's:

- **Choosing:** the field's options appear as coloured chips with a search box.
- **Creating an option:** typing text that isn't an option shows "Create “<text>”". Creating adds the option to the field: to the type for type fields, which is stated in the row ("Adds to the <type> type's options"), or to the property for custom ones.
- **Colouring:** the new option takes the next unused tone. Right-clicking an option chip in the picker opens "Colour" (the style's six tones plus a custom colour, reusing the tone picker from the type form), "Rename option" (renames it in every card that uses it) and "Remove option" (with a count of affected cards and a confirmation).
- **Display:** the chosen values show as coloured chips with ×.
- **Reusing options:** when creating a Select or multiselect property (in 1), the "Select ▸" row opens a submenu of the existing select fields and properties in the world, with a "New list" option at the top. Choosing an existing one copies its options and colours. The two lists aren't linked afterwards.

### 6. Two-column property layout

- **Layout:** property rows sit in a two-column grid in the space left of the card image. Each row is label, then value; a row's height follows its value.
- **Moving rows:** each row has a drag handle (⋮⋮) on hover and focus. Drag within a column to reorder, or to the other column to move it there. The drop position shows a line.
- **Keyboard:** with the handle focused, Alt+↑/↓ reorders and Alt+←/→ changes column. The row menu also has "Move up", "Move down" and "Move to other column".
- **Narrow panes:** under about 560px of property area width, show one column in reading order (column 0, then 1) and hide the column moves.
- **New properties** go at the end of column 0.

## Part B. The card body as blocks

### B0. Data model

The card body becomes **rows of blocks**:

```
Card.body: list[Row]                        # replaces Card.sections
Row   = { id, blocks: list[Block] (1–3), widths: list[float] }   # widths sum to 1
Block = { id, kind, title: str = "", show_title: bool = True,
          title_size: 1|2|3 = 2, collapsed: bool = False, data: dict }
```

Block kinds and their `data`:

| kind | data | Notes |
|---|---|---|
| `text` | `{ body: str }` | Plain text, edited and marked (card names, dictionary words) exactly like a section body today |
| `media` | `{ images: [ { image_id, caption } ], show_captions: bool }` | `image_id` is one of `Card.images` |
| `stats` | `{ rows: [ { id, label, value, max: number \| null } ] }` | See 7 |
| `note` | `{ body: str, tone: tone key or "" }` | See 7 |
| `conversation` | `{ lines: [ { id, speaker_card_id, speaker_name, text } ] }` | See 7 |
| `embed` | `{ doc_kind: "canvas" \| "timeline" \| "tree" \| "map", doc_id, view: { x, y, k } \| null }` | See 13. Offer `map` only where the `map` document kind exists. |

- **Migration** (`schema_upgrade`, card schema +1): each section becomes one row holding one `text` block, with `title = heading`, `body = body` and the same id. If the heading is empty, the block's title is hidden (`show_title: false`). Old files still load. Write a migration test over the 2,000-card synthetic world and over every card in `tests/` fixtures.
- **One text source for all readers.** Add a single helper, Python and JS, that yields a card's text in reading order: titles and bodies of text blocks; note bodies; conversation lines with speaker names; stat labels and values; media captions. Replace every reader of `sections` with it. That means each module listed by `grep -rlnE "\.sections\b|\"sections\"" app`: search, mentions and mention marks, filters, export, history, restore, storage and caches, validation, the API, the dictionary's word editor and the timeline. Search results and mention marks must point to a block id where they pointed to a section id.
- **Validation:**
  - at most 3 blocks per row, and widths each at least 0.2;
  - unknown block kinds are kept as-is and drawn as "Unknown block", never dropped;
  - an embed whose document is gone draws as "Missing <kind>" with "Remove block".

### 7. Many kinds of block

- **Text:** an editable title and a plain-text body, the same behaviour as today's sections.
- **Media:** see 12.
- **Stats:**
  - a list of label and value rows, shown as a two-column table;
  - a row with a numeric `max` also shows a bar of value/max, coloured with the block's tone;
  - "+ Add row", drag handles to reorder, × to remove.

  (vvd's Stat Block wasn't opened in the recording; this is a deliberately simple version.)
- **Note:** a callout box: a tinted background and a left border in its tone, with a plain-text body. Its menu offers the six style tones or no tone.
- **Conversation:**
  - a list of lines, each a speaker and a text;
  - the speaker is a card picked like in 3 (any type) or free text;
  - lines show the speaker's chip, coloured by type, then the text;
  - "+ Add line", reorder, remove;
  - Enter in a line's text adds the next line with the other speaker of the last two.
- **Embeds:** Canvas, Timeline, Relation tree and Map (see 13).

### 8. Side-by-side blocks

- **"Add block ▸":** Above, Below, Left or Right, each with a ▸ submenu of block kinds.
  - Left and Right insert into the same row (a maximum of 3; when full, those items are disabled with "A row holds up to 3 blocks").
  - Above and Below insert a new row.
- **Resizing:** between blocks in a row there's a vertical divider. Dragging it changes `widths`; snap at 1/3, 1/2 and 2/3, and double-click to make widths equal. With the divider focused, the arrow keys resize in 5% steps.
- **Moving blocks:** each block has a drag handle next to its title. Drag onto another block's edges (top, bottom, left or right, with a drop indicator) to move it there. The menu has "Move up" and "Move down"; between rows, these move the block into its own row.
- **Narrow panes:** under about 640px of body width, rows stack vertically in order.

### 9. The block menu

Each block's title bar shows, on hover and focus: delete (trash icon), ⋮ (menu) and the collapse chevron. The menu holds:

- **Open in panel:**
  - for embeds, "Open in full view" opens the embedded document in a pane beside the card;
  - for other blocks, it opens a pane beside showing only that block, fully editable (a new pane kind `block`, keyed by card id and block id). Edits made in either place show in both live, through the same session.
- **Add block ▸** (see 8).
- **Hide title bar / Show title bar.** When hidden, the controls appear on hover at the block's top-right corner.
- **Title size ▸:** Heading 1, Heading 2 or Heading 3, with a tick on the current one.
- **Remove caption / Show captions** (media blocks only).
- **Copy block, Paste block** (paste goes below this block).
- **Delete block:** in the danger colour. It happens immediately, and undo restores it.

### 10. Copy and paste blocks

- **Copying** puts the block on the system clipboard as JSON with a private MIME marker, plus a plain-text version of its text. It also keeps it in an in-app clipboard, so it works where the system clipboard is refused.
- **Pasting** gives the block a new id, so pasting is always a copy:
  - a media block's images are copied into the target card's images;
  - an embed keeps pointing at the same document.
- **Where Paste appears:** "Paste block" in the bottom bar (11) and in the block menu. It's disabled when the clipboard holds no block.

### 11. The quick-add bar

- **Placement:** at the end of the body, a row of buttons: Templates, Paste block, then one per block kind (Text, Media, Stats, Map, Canvas, Timeline, Relation tree, Note, Conversation). The ones that don't fit sit behind a ▸ "More" button, which expands the bar to two lines; ◂ collapses it again.
- **Effect:** a button adds that block in a new row at the end and focuses it.
- **Empty cards:** the heading "Get started with" shows above the bar when the body has no blocks. Template buttons for the card's type sit under it (see 14).

### 12. Media blocks

A media block shows its images as a single image or, when there are several, a grid (2 columns at most in a narrow block, 3 in a wide one). Each image has its caption below it, shown when `show_captions` is on and editable in place.

- **Hover controls:** "+" adds images, and the trash icon removes the hovered image from the block. Removing it from the block doesn't delete it from the card's gallery.
- **"Click to add media" / "+" opens the asset browser:**
  - **"This card"** shows this card's images, from the existing gallery.
  - **"This world"** shows every image on every card in the world, grouped by card, with a search by card name.
  - **Upload** accepts files, using the existing gallery upload with its types and size limits, plus drag-and-drop onto the block.
  - **Choosing an image from another card copies it** into this card's images, so the cards stay independent. Skip the copy when this card already holds an identical file (compare a content hash).
- **Opening an image** goes to the existing gallery viewer.
- **The card's image** (the hero) and the gallery stay as they are. The gallery lists every image the card holds, including the ones used in blocks.

### 13. Embedded documents

An embed block holds a Canvas, Timeline, Relation tree or Map.

- **Creating one:** the quick-add button or "Add block" opens a picker: a search box, "+ New <kind>" (creates an untitled document, in the card's folder, and embeds it) and the world's documents of that kind.
- **Drawing it:**
  - It uses the document's own renderer, read-only, inside the block at a fixed height (a default of 420px, with a resize handle at the bottom; the height is stored in `data`).
  - Mount it lazily, only when the block scrolls into view, and unmount it when it has been off-screen for a while. A card with several embeds must open as fast as it does today.
  - Until clicked, the embed is inert and shows a "Click to interact" hint on hover. After a click, panning, zooming and hovering work, with no editing. Esc or clicking outside makes it inert again.
  - The view it was left at is saved in `data.view`.
- **Title bar:** the title defaults to the document's title (editable, and stored only in the block). It also has an "Open in its own tab" icon (↗), which opens the document as a tab. The menu says "Open in full view", which opens it beside the card (see 9).
- **Map embeds** are offered only once the `map` document kind exists (after the Maps branch is merged).

## Part C. Card-level features

### 14. Templates

A template is **structure the user saved**, and the app ships with no content in templates:

```
Template = { id, name, type_id: str = "",            # "" = any type
             properties: [ row keys with column ],    # which type fields to show, and where
             custom_properties: [ { label, kind, options, option_colors, ref_types } ],
             body: [ Row with blocks whose titles, kinds, widths and settings are kept,
                     and whose content is emptied: no text, images, stats values, lines
                     or embedded document ids ] }
```

- **Storage:** templates are stored per world (`world.templates`).
- **Saving:** the card's ⋯ menu has "Save as template…", which asks for a name and the type it's for (the card's type is preselected, or "Any type"). The template is built from the card's structure only, as above.
- **Applying:** the "Templates" button in the quick-add bar opens a list: templates for this card's type first, then "Any type". Applying one adds its properties and its rows after the current ones, never deleting anything, and is undoable as one step. The list also offers "Manage templates…", a dialog to rename and delete them.
- **On an empty card:** under "Get started with", the "Guided templates" row shows a button per template for the card's type, plus "Freeform", which closes the row and focuses a new text block.
- **New cards:** when a type has exactly one template marked "Use for new cards" (a checkbox in Manage templates), new cards of that type start with it.

Templates never contain text the app wrote: no example headings, prompts or questions. Block titles in a template are the user's own.

### 15. The old title offered as an alias

When a card's title is changed and the change has settled (the existing `RENAME_SETTLE` path), show a chip "+ <old title>" after the aliases, with the tooltip "Add as alias".

- **Clicking it** adds the old title as an alias.
- **It disappears** on the next title edit, when the card is closed or after it's used.
- **It isn't offered** when the old title is empty, is the default "Untitled…" name, equals the new title, or is already an alias (all compared case-insensitively).
- **It fits with the existing tag offer:** when a lost tag would be resolved by adding the alias, adding it through this chip makes the existing "update tags" offer unnecessary, and that offer isn't shown.

### 16. Sticky card header

- **Header:** when the card's title scrolls out of view in its pane, the pane's top bar shows the card's type icon (in its tone) and title.
- **Clicking** it scrolls back to the top.
- **The bar** stays as tall as before, so no layout jump.

## Part D. Order of work

The branch must be based on `master` with both `maps-performance` and `forest-styles` merged. If either isn't merged, stop and ask.

| Phase | Content | STOP |
|---|---|---|
| 1 | Data model and migrations (A0, B0): `body` rows and blocks, typed custom properties, `card_refs`, subtypes, option colours, property columns, templates storage. Every `sections` and `card_ref` reader moved to the new helpers. The editor still draws only text blocks, one per row, so the app looks and works as before. | Yes. Before and after screenshots of a migrated card, plus a test showing that search, mentions, export and history give identical results on the synthetic world |
| 2 | Properties UI: 1–6 | Yes |
| 3 | Block editor core: 8, 9, 10, 11 with text blocks, plus `note`, `stats` and `conversation` (7) | Yes |
| 4 | Media blocks and the asset browser (12) | No |
| 5 | Embeds (13), with lazy mounting and the card-open timing check | Yes |
| 6 | Templates (14), old title as alias (15), sticky header (16) | No |
| 7 | Docs, PROGRESS.md, full tier, acceptance checklist | Yes (final report) |

**Speed:** this job changes how cards are stored and opened, so the speed scripts do apply.

- **After Phase 1:** compare card open and save times and search on the 2,000-card synthetic world against master.
- **After Phase 5:** measure opening a card with 3 embeds and 20 blocks.

Report both next to the master numbers. Anything more than 10% slower needs a reason or a fix.

## Acceptance checklist

- [ ] Every existing card opens with its sections as text blocks, with identical text. Search, mentions, backlinks, export, history and restore behave as before.
- [ ] A property can be added on a card with any type or reference, renamed, retyped (with the conversion rules and warnings) and deleted. "Add to card type" works.
- [ ] Reference properties hold several cards as chips, with a searchable picker and "Create <type>". Subtypes appear under their parent.
- [ ] Select options can be created while filling in, coloured, renamed and removed. A new select can copy an existing list.
- [ ] Properties lay out in two columns, can be moved by mouse and keyboard, and fall back to one column when narrow.
- [ ] All 9 block kinds can be added from the bar and from "Add block", placed above, below, left or right (at most 3 per row), resized, moved, collapsed, retitled, resized in title, copied and pasted between cards, deleted and undone.
- [ ] "Open in panel" opens a single block beside the card, and edits show live in both places.
- [ ] Media blocks hold several images with captions. The asset browser reuses world images by copying them.
- [ ] Embeds draw lazily, stay read-only until clicked, keep their view, and open full view beside or in their own tab. A card with 3 embeds opens within 10% of master's time for the same card without them.
- [ ] Templates save structure only, apply additively, and show as guided buttons on empty cards of their type.
- [ ] The old title is offered as an alias after a rename and not in the excluded cases.
- [ ] The sticky header shows when the title scrolls away.
- [ ] Everything works in every style, by keyboard, and passes the contrast table.
