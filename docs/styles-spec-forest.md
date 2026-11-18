# Forest styles and new card-type icons: spec

This spec covers three changes to Worldbuilder:

1. **Two new world styles:** **Clearing** (`clearing`) and **Firefly Hollow** (`firefly-hollow`). They sit next to Classic, Ember Tide, Mirage Dusk and Weathered Folio in World settings.
2. **Per-area colours.** Clearing gives the rail, the sidebar and the workspace their own colours, so the theme system needs a few new role variables.
3. **New card-type icons**, including flora and fauna, plus a visual icon picker on the card type form.

It builds on `docs/styles-spec.md`. Every rule there still applies:

- All colours live in `theme.css`.
- Contrast targets: text 4.5:1; borders, lines and icons 3:1.
- Fonts are local files only.
- Classic stays pixel-identical.
- The four existing styles must not change.

## 0. Reference preview

`docs/style-previews/theme-lab-round6.html` is the approved reference. Open it in a browser and use the skins `clearing` and `firefly`. Ignore the others. The values below are copied from that file; where the two differ, this spec wins.

The preview uses its own token names. Map them to the app's roles as Ember Tide did:

| Preview token | App role / variable |
|---|---|
| `--main` | `--main` (and `--bg`, computed as the main pane over the backdrop's base, the way Ember Tide does it) |
| `--side`, `--rail`, `--rail-ink`, `--tabs`, `--tab-active` | same names |
| `--surface`, `--surface-2` | same names |
| `--border` | `--hairline` |
| `--border-strong` | `--border`; `--hairline-strong` is a stronger version, as in Ember Tide, so input and node borders reach 3:1 |
| `--ink`, `--ink-2`, `--ink-3` | `--text`, `--text-muted`, `--text-faint` |
| `--accent`, `--accent-ink`, `--accent-soft`, `--accent-glow` | `--accent`, `--on-accent`, `--accent-soft`, `--accent-glow` |
| `--accent-2`, `--accent-2-soft` | `--accent-2`, `--accent-2-soft`, and `--select` / `--select-soft` in the workspace |
| `--chip-*` | the `.type-badge` rule (see 2.3) |
| `--link`, `--edge`, `--dot`, `--span-1`, `--span-2` | same names |
| `--gap`, `--frame-radius`, `--blur`, `--pane-ring` | same names; also set `--pane-edge` |
| `--radius`, `--radius-sm` | `--radius`, `--radius-sm`, `--radius-control` (= the small radius), `--radius-lg` (= the frame radius) |

## 1. New per-area role variables

These are needed by Clearing. Add each one to Classic and to every existing style, with a value equal to what that style uses today, so that **nothing changes for the existing styles**:

| New variable | Meaning | Default (all existing styles) |
|---|---|---|
| `--rail-on` / `--rail-on-ink` | Background and text of the active world button in the rail | Whatever the active world uses today (`--accent` / `--on-accent` or equivalent) |
| `--side-select` / `--side-select-soft` | Selected item in the sidebar: its 3px bar, icon colour and tint | `var(--select)` / `var(--select-soft)` |
| `--side-label` | Sidebar section labels ("CARDS", "TIMELINES"…) | Today's label colour (`--text-muted`) |
| `--tab-mark` | The coloured line on the active tab | Today's value (`--accent`) |
| `--side-sheen` / `--work-sheen` | An extra gradient layered on top of the sidebar or workspace pane background | `none` |

- **Apply the variables** in `workspace.css` and `effects.css`, replacing the old variables only at those specific spots.
- **Sheens** are background layers on top of the pane colour: `background: var(--side-sheen), …existing layers…, var(--side)`. In the glass layout, the sidebar's sheen also continues into `.topbar-lead` so the pane reads as one piece.

## 2. The two styles

### 2.1 Clearing (`clearing`)

The sidebar is sunlit spring-green glass (from Glade). The workspace is shaded near-black green glass (from Understory). The rail is the darkest part.

| Role | Value |
|---|---|
| Backdrop | `radial-gradient(34% 62% at 16% 18%, rgba(176,232,104,.75), transparent 70%), radial-gradient(26% 40% at 6% 72%, rgba(120,196,84,.5), transparent 70%), radial-gradient(38% 36% at 88% 8%, rgba(214,176,74,.22), transparent 70%), radial-gradient(60% 52% at 72% 102%, rgba(10,74,56,.55), transparent 70%), #061009` |
| Page outside the app / ink / ink-2 | `#040906` / `#E8EFE0` / `#97A78E` |
| Rail / rail ink | `rgba(3,9,6,.8)` / `rgba(232,240,224,.8)` |
| `--rail-on` / `--rail-on-ink` | `#A8E56C` / `#0F2408` |
| Sidebar | `rgba(18,44,22,.6)` |
| `--side-label` | `rgba(232,250,204,.84)` |
| `--side-select` / `--side-select-soft` | `#B0E868` / `rgba(176,232,104,.2)` |
| `--side-sheen` | `linear-gradient(170deg, rgba(226,250,170,.15), transparent 45%)` |
| Main | `rgba(4,11,7,.7)` |
| Tabs / active tab | `rgba(3,9,6,.45)` / `rgba(215,245,205,.08)` |
| `--tab-mark` | `var(--accent)` |
| Surface / surface-2 | `rgba(220,250,205,.07)` / `rgba(220,250,205,.13)` |
| Hairline / border | `rgba(220,250,205,.11)` / `rgba(220,250,205,.26)` (raise `--hairline-strong` until it reaches 3:1) |
| Text / muted / faint | `#F1F5E9` / `rgba(241,245,233,.77)` / `rgba(241,245,233,.58)` |
| Accent (muted gold) / on-accent / soft / glow | `#DCB650` / `#191303` / `rgba(220,182,80,.16)` / `0 0 14px rgba(220,182,80,.26)` |
| Accent-2 = workspace selection (moss) / soft | `#78B862` / `rgba(120,184,98,.16)` |
| Link | `#A9D98C` |
| Edge / dot | `rgba(190,225,180,.38)` (raise it if it falls under 3:1, as Ember Tide did) / `rgba(215,245,205,.07)` |
| Span 1 / span 2 | `rgba(220,182,80,.24)` / `rgba(120,184,98,.22)` |
| Raised surface (menus, dialogs) | `rgba(8,18,11,.94)` with blur |
| Gap / frame radius / blur | `10px` / `20px` / `22px` |
| Pane ring | `inset 0 0 0 1px rgba(215,245,205,.09)` |
| Radius / small | `14px` / `10px` |
| Shadow | `0 8px 24px rgba(0,0,0,.4)` |
| Fonts | **Alegreya** (display and body, headings 600), **Nunito Sans** (UI and sidebar) |
| Sizes | title 2.6rem, body 1.16rem, line-height 1.75, labels uppercase .08em 700 .72rem |

Tones `--tone-1`…`--tone-6`: Spring `#B0E868`, Gold `#DCB650`, Moss `#78B862`, Water `#6CB4D0`, Fern `#5CC49A`, Bark `#C99A6A`.

Contrast warning: the sidebar is the lightest glass in any style so far, and it sits over the brightest patch of its backdrop. Measure sidebar text and muted text there first. If either fails, raise the sidebar's opacity. Don't darken its hue.

### 2.2 Firefly Hollow (`firefly-hollow`)

Understory at night: near-black glass, with fireflies glowing in the backdrop and bioluminescent accents.

| Role | Value |
|---|---|
| Backdrop | Six firefly dots, then three glows, then the base. Each dot is `radial-gradient(circle at X Y, rgba(220,250,110,A) 0 Rpx, rgba(220,250,110,H) (R+2)px, transparent Gpx)`, at: 17% 24% (A .95, R 3, H .22, G 22); 43% 9% (.9, 2, .2, 18); 71% 30% (.9, 3, .2, 22); 88% 64% (.85, 2, .18, 18); 29% 76% (.85, 2, .18, 18); 57% 88% (.9, 3, .2, 22). Then `radial-gradient(42% 46% at 10% 92%, rgba(40,200,170,.32), transparent 70%), radial-gradient(34% 38% at 88% 86%, rgba(150,100,240,.3), transparent 70%), radial-gradient(46% 50% at 22% 8%, rgba(50,96,40,.42), transparent 70%), #030806`. Copy the exact list from the preview's `firefly` block. |
| Page outside the app / ink / ink-2 | `#020504` / `#E4ECE2` / `#8C9C8A` |
| Rail / rail ink | `rgba(2,7,5,.76)` / `rgba(226,240,226,.8)` |
| Sidebar | `rgba(3,15,13,.66)` (slightly teal) |
| `--side-sheen` | `linear-gradient(0deg, rgba(95,232,204,.09), transparent 40%)` (a glow rising from the bottom) |
| Main | `rgba(3,9,6,.7)` |
| Tabs / active tab | `rgba(2,7,5,.45)` / `rgba(200,255,230,.08)` |
| Surface / surface-2 | `rgba(200,255,230,.06)` / `rgba(200,255,230,.11)` |
| Hairline / border | `rgba(200,255,230,.1)` / `rgba(200,255,230,.24)` |
| Text / muted / faint | `#EDF3E9` / `rgba(237,243,233,.76)` / `rgba(237,243,233,.57)` |
| Accent (firefly) / on-accent / soft / glow | `#D9F26A` / `#1A2203` / `rgba(217,242,106,.15)` / `0 0 18px rgba(217,242,106,.42)` |
| Accent-2 = selection (glow teal) / soft | `#5FE8CC` / `rgba(95,232,204,.15)` |
| Link | `#8FF0DA` |
| Edge / dot | `rgba(170,240,210,.36)` (raise it if under 3:1) / `rgba(200,255,230,.07)` |
| Span 1 / span 2 | `rgba(217,242,106,.22)` / `rgba(95,232,204,.2)` |
| Raised surface | `rgba(6,14,11,.95)` with blur |
| Gap / frame radius / blur / ring | `10px` / `20px` / `22px` / `inset 0 0 0 1px rgba(200,255,230,.07)` |
| Radius / small | `14px` / `10px` |
| Shadow | `0 8px 24px rgba(0,0,0,.45)` |
| Fonts and sizes | Same as Clearing |

The per-area variables keep their defaults, except `--side-sheen`.

Tones: Firefly `#D9F26A`, Glow teal `#5FE8CC`, Violet `#B48CFF`, Moonlight `#A8C4E8`, Ember `#F0A060`, Moss `#8FBF70`.

### 2.3 Card-type chip

Both new styles follow Ember Tide's chip rule: the chip uses its own type's colour, with a 16% fill, a 45% border and `--tone-text` for the label. Add both ids to that selector in `theme.css`.

### 2.4 Registration checklist

Add both ids everywhere a style is listed:

- `schema_upgrade.STYLES`;
- `card_types.TONE_NAMES`, with the tone names above;
- the World settings style picker tiles, using the same swatches and order logic as the existing tiles;
- every `:is([data-style="ember-tide"], [data-style="mirage-dusk"])` glass selector in `effects.css`, since both new styles are glass;
- the `[data-style-preview]` selectors;
- the header comment in `theme.css`;
- `tests/browser/contrast_table.py`, plus new rows in the contrast table in the `theme.css` header;
- any other place the style ids are enumerated. Grep for `mirage-dusk` to find them all.

`NEW_WORLD_STYLE` stays `ember-tide`.

### 2.5 Fonts

Add **Alegreya** (400 and 600 normal, 400 italic) and **Nunito Sans** (400, 600, 700) as local woff2 files in `app/static/fonts/styles/`:

- Latin subset only.
- Include the OFL licence files.
- Declare them in `fonts.css` the way the existing families are declared.

## 3. New card-type icons

### 3.1 Icons to add

Add these to `templates/partials/icons.html` and to `TYPE_ICONS` in both `app/card_types.py` and `app/static/js/dom.js`. Keep both lists identical. Draw them in the same style as the existing sprite: 24×24 viewBox, stroke only, `currentColor`, the same stroke width, round caps and joins, and clear at 16px.

| Name | Drawing | Meant for |
|---|---|---|
| `leaf` | A single leaf with a centre vein | Flora, plants |
| `paw` | A paw print: a pad and four toes | Fauna, animals, creatures |
| `users` | Two people, one in front of the other | Groups, families, peoples |
| `castle` | A keep with crenellations and a door | Settlements, buildings, strongholds |
| `mountain` | Two peaks, one with a snowline | Landforms, regions, terrain |
| `sword` | A single upright sword | Weapons, conflicts, battles |
| `scroll` | A rolled scroll with text lines | Lore, history, documents, laws |
| `flask` | A round-bottom flask with liquid | Alchemy, medicine, technology |
| `hourglass` | An hourglass | Events, eras, prophecies |
| `sun` | A circle with rays | Deities, religions, celestial things |
| `ship` | A sailing ship | Vessels, vehicles, travel |
| `coins` | A small stack of coins | Currencies, trade, resources |

These work everywhere a type icon already appears with no further changes: the sidebar, tabs, graph nodes, the type chip and the card's image placeholder (shown before a picture is added). Check each of those once.

### 3.2 Icon picker

The Icon field on the type form is still a free-text box with a datalist, so you can't see the icons. Replace it with a **grid picker**:

- **Layout:** one button per icon showing the icon itself, with the name as a tooltip and an accessible label. The selected icon is marked with `--select`.
- **Keyboard:** arrow keys move between icons, as in the tone row.
- **Saving:** it still saves the same `icon` string, so no data migration is needed.
- **Old values:** an existing type whose icon isn't in the list (for example an old free-text value) keeps it. Show it as a selected "custom" entry rather than losing it.

### 3.3 Built-in types

Don't change the icons of the built-in types (Character, Place, Item, Faction). The new icons are options only.

## 4. Out of scope

- No changes to the four existing styles' values, layouts or features.
- Don't touch Maps pin icons (`maps.py` `PinIcon`). They are a separate set.
- No colour literals outside `theme.css`.

## 5. Acceptance checklist

- [ ] Classic and the four existing styles look identical to before. Compare screenshots of the card view, graph, timeline and World settings.
- [ ] Clearing and Firefly Hollow match their skins in `theme-lab-round6.html` on the card view, relation graph, timeline and language view.
- [ ] In Clearing:
  - the sidebar is visibly lighter and greener than the workspace;
  - the active world is spring green;
  - the sidebar selection is spring green;
  - the workspace selection is moss;
  - buttons are gold.
- [ ] In Firefly Hollow, fireflies show softly through the panes and sharply in the gaps.
- [ ] Both styles appear in the World settings picker, preview live, save and survive a reload.
- [ ] The contrast table includes both styles and every row meets its target. The Clearing sidebar is measured over its brightest backdrop patch.
- [ ] Alegreya and Nunito Sans load offline.
- [ ] All 12 new icons render crisply at sidebar size and at the image placeholder's size.
- [ ] The icon picker works by mouse and keyboard, and a type with an unknown old icon keeps it.
- [ ] Tests updated: style validation accepts the new ids, `TYPE_ICONS` lists match between Python and JS, and the contrast table covers the new styles.
