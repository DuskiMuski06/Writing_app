# Styles and custom card-type colours: spec

This spec covers two changes to Worldbuilder:

1. **World styles.** Each world can use one of four styles, chosen in World settings. The current look stays as **Classic**. The three new ones are **Ember Tide**, **Mirage Dusk** and **Weathered Folio**.
2. **Custom card-type colours.** A card type can use any colour, not only the six tones.

The change is visual only. Layouts, features and behaviour stay as they are, except for the new settings described here.

## 0. Reference preview

`docs/style-previews/theme-lab.html` is the approved visual reference. Open it in a browser and pick a theme at the top. It mocks the sidebar, tabs, card view, relation graph, timeline and language view.

- The three approved styles are the skins with ids `embertide`, `miragedusk` and `folio`.
- Ignore the other skins in that file (`glass`, `emberglass`, `mirage`, `arrakis`, `quill`, `irongall`). They are earlier drafts.
- The preview's `:root` block holds defaults that a skin inherits when it doesn't set a value. The tables below already include those inherited values.
- The preview loads fonts from Google Fonts. **The app must not**: see section 5.

## 1. Rules this change deliberately lifts

`theme.css` and `models.py` currently state rules such as "No other hues anywhere in the app" and "Types are told apart by the palette's accents, never new hues". The user has chosen to drop them:

- Each style has its own palette, including hues the Classic palette doesn't have.
- Card types may use any custom colour.

Update those comments so they describe the new rules. Keep the rest of the discipline:

- **All style colours live in `theme.css`.** No colour literals in components.
- **The contrast table in the `theme.css` header stays.** Extend it to cover every style.

## 2. Styles and their ids

| Style | id | Notes |
|---|---|---|
| Classic | `classic` | Today's `theme.css` values, unchanged. |
| Ember Tide | `ember-tide` | Translucent navy glass over amber, teal and plum glows. **Default for new worlds.** |
| Mirage Dusk | `mirage-dusk` | Translucent umber glass over a dusk desert backdrop. |
| Weathered Folio | `weathered-folio` | Aged, crumpled paper with near-black ink. Opaque, no glass. |

### Structure in `theme.css`

- **Classic:** `:root { … }` keeps today's values.
- **The other three:** `:root[data-style="ember-tide"]`, `:root[data-style="mirage-dusk"]` and `:root[data-style="weathered-folio"]` each override the variables.
- **New role variables:** the styles need some roles the app doesn't name yet, such as sidebar, rail, tab bar, link and graph edges. Add a variable for each role, and give it a Classic value equal to whatever Classic uses there today. **Classic must look pixel-identical after this change.**

## 3. Values per style

The **Role** column names a UI role. Map each role to the app's existing variable where one exists (for example `--bg`, `--surface`, `--border`, `--text`, `--text-muted`, `--accent`, `--on-accent`, `--accent-soft`, `--accent-2`). Otherwise add a new variable for it.

"Preview token" is the name used in theme-lab.html, so you can cross-check.

### 3.1 Ember Tide (`ember-tide`)

| Role | Preview token | Value |
|---|---|---|
| App backdrop (behind the panes) | `--backdrop` | `radial-gradient(48% 52% at 12% 16%, rgba(244,160,48,.4), transparent 70%), radial-gradient(46% 55% at 90% 22%, rgba(34,150,160,.42), transparent 70%), radial-gradient(55% 50% at 68% 100%, rgba(128,62,128,.38), transparent 70%), radial-gradient(38% 42% at 28% 90%, rgba(170,70,40,.3), transparent 70%), #0c1119` |
| Page outside the app (worlds list, standalone pages) | `--page` | `#0a0d14` |
| Rail (world switcher) | `--rail` | `rgba(12,17,27,.64)` |
| Rail icons and text | `--rail-ink` | `rgba(240,238,232,.78)` |
| Sidebar | `--side` | `rgba(14,20,31,.58)` |
| Main workspace / editor | `--main` | `rgba(14,20,31,.5)` |
| Tab bar | `--tabs` | `rgba(12,17,27,.32)` |
| Active tab, active segment | `--tab-active` | `rgba(220,235,255,.08)` |
| Surface (inputs, chips, nodes, buttons) | `--surface` | `rgba(220,235,255,.07)` |
| Surface hover / pressed | `--surface-2` | `rgba(220,235,255,.13)` |
| Hairline border | `--border` | `rgba(220,235,255,.1)` |
| Strong border (inputs, nodes) | `--border-strong` | `rgba(220,235,255,.22)` |
| Text | `--ink` | `#f4f1ea` |
| Muted text | `--ink-2` | `rgba(240,238,232,.76)` |
| Faint text (placeholders, counts) | `--ink-3` | `rgba(240,238,232,.5)` |
| Primary accent: primary buttons, active tab marker, active world, timeline event dots | `--accent` | `#f5b942` |
| Text on primary accent | `--accent-ink` | `#1a1206` |
| Accent tint | `--accent-soft` | `rgba(245,185,66,.18)` |
| Glow on primary-accent elements | `--accent-glow` | `0 0 16px rgba(245,185,66,.3)` |
| Selection accent: selected sidebar item and its 3px left bar, selected graph node, toggles, selected word | `--accent-2` | `#4cc3bf` |
| Selection tint | `--accent-2-soft` | `rgba(76,195,191,.17)` |
| Card-type chip (the "Faction ▾" pill) background / text / border | `--chip-bg` / `--chip-ink` / `--chip-border` | `rgba(214,128,170,.16)` / `#f4c8dc` / `rgba(214,128,170,.45)` |
| Links and card mentions | `--link` | `#82dad5` |
| Graph edges, timeline axis | `--edge` | `rgba(170,210,230,.4)` |
| Canvas dot grid | `--dot` | `rgba(200,225,255,.08)` |
| Timeline spans 1 / 2 | `--span-1` / `--span-2` | `rgba(245,185,66,.26)` / `rgba(76,195,191,.24)` |
| Radius / small radius / pill | | `10px` / `8px` / `999px` |
| Pane gap and pane corner radius | `--gap` / `--frame-radius` | `10px` / `16px` |
| Pane blur | `--blur` | `22px` |
| Pane edge | `--pane-ring` | `inset 0 0 0 1px rgba(220,235,255,.08)` |
| Shadow | | `0 8px 24px rgba(0,0,0,.3)` |
| Opaque raised surface (menus, dialogs, popovers) | new | `rgba(17,24,37,.94)` with the same blur |
| Display + body font | | Crimson Pro (headings weight 600) |
| UI font | | system stack (as Classic) |
| Section labels | | uppercase, letter-spacing .08em, weight 700, 0.72rem |
| Card title size / body size / body line-height | | 2.6rem / 1.18rem / 1.75 |

Quick-pick tones `--tone-1`…`--tone-6`: `#f5b942` amber, `#4cc3bf` teal, `#d680aa` rose, `#8ea6e6` periwinkle, `#e8743b` ember, `#a3c78e` sage.

### 3.2 Mirage Dusk (`mirage-dusk`)

| Role | Preview token | Value |
|---|---|---|
| App backdrop | `--backdrop` | `radial-gradient(55% 48% at 16% 6%, rgba(205,132,70,.6), transparent 70%), radial-gradient(48% 52% at 88% 20%, rgba(168,78,34,.6), transparent 70%), radial-gradient(40% 40% at 70% 0%, rgba(96,52,86,.38), transparent 70%), radial-gradient(70% 50% at 50% 104%, rgba(60,24,10,.95), transparent 70%), radial-gradient(45% 40% at 40% 55%, rgba(150,100,58,.4), transparent 70%), #3c200e` |
| Page outside the app | `--page` | `#1c0e06` |
| Rail / rail ink | | `rgba(30,15,6,.76)` / `rgba(248,234,210,.8)` |
| Sidebar | | `rgba(34,17,7,.7)` |
| Main workspace | | `rgba(34,17,7,.66)` |
| Tab bar / active tab | | `rgba(30,15,6,.45)` / `rgba(255,226,190,.09)` |
| Surface / surface hover | | `rgba(255,226,190,.08)` / `rgba(255,226,190,.14)` |
| Border / strong border | | `rgba(255,226,190,.12)` / `rgba(255,226,190,.28)` |
| Text / muted / faint | | `#f8ead2` / `rgba(248,234,210,.76)` / `rgba(248,234,210,.52)` |
| Primary accent / on-accent / tint | | `#e9823a` / `#250f04` / `rgba(233,130,58,.2)` |
| Accent glow | | `0 0 16px rgba(233,130,58,.32)` |
| Selection accent | | Same as the primary accent (`#e9823a` / `rgba(233,130,58,.2)`). There is no left selection bar (width 0). |
| Card-type chip | | Surface background, text colour, strong border |
| Links | | `#86c6e3` |
| Edges / dot grid | | `rgba(255,226,190,.44)` / `rgba(255,226,190,.09)` |
| Spans 1 / 2 | | `rgba(233,130,58,.3)` / `rgba(134,198,227,.2)` |
| Radius / small / pill | | `6px` / `4px` / `4px` (squarer than Ember Tide on purpose) |
| Pane gap / pane radius / blur | | `10px` / `12px` / `24px` |
| Pane edge | | `inset 0 0 0 1px rgba(255,226,190,.09)` |
| Shadow | | `0 8px 24px rgba(20,8,0,.35)` |
| Opaque raised surface | new | `rgba(44,23,10,.95)` with blur |
| Headings font | | **Syncopate** 700, **uppercase**, letter-spacing .1em. Card title 1.85rem; section headings about 58% of that. The face is very wide, so keep these sizes. |
| Body font | | **Spectral** 400; body 1.06rem, line-height 1.8 |
| UI font, including sidebar item names | | **Barlow** 400/500/600 |
| Section labels | | Barlow, uppercase, letter-spacing .16em, weight 700, 0.72rem |

Quick-pick tones: `#e9823a` spice, `#86c6e3` sky, `#e3c08a` sand, `#d0603a` rust, `#b39ad0` dusk violet, `#a6be82` oasis.

### 3.3 Weathered Folio (`weathered-folio`)

Opaque: no glass, no pane gaps and no blur. Panes are separated by 1px borders in the border colour, as in Classic.

| Role | Value |
|---|---|
| App background behind panes | `#c8ad7f` |
| Page outside the app (a dark desk) | `#15100b` |
| Rail / rail ink | `#2b1b0e` / `#e6d2aa` (dark leather spine) |
| Sidebar | `#c7ab7a` + paper texture |
| Main workspace | `#d4ba8b` + paper texture |
| Tab bar / active tab | `#b99b69` / `#d4ba8b` |
| Surface / surface hover | `#c8ac7c` / `#bb9e6c` |
| Border / strong border | `#9e8253` / `#5a4224` |
| Text / muted / faint | `#130c06` / `#3a2817` / `#574128` |
| Primary accent (oxblood ink) / on-accent / tint | `#6e1a10` / `#f3e4c4` / `rgba(110,26,16,.15)` |
| Selection accent | Same as primary; no left bar |
| Links (blue-black ink) | `#16244a` |
| Edges / grid lines | `#3a2817` / `rgba(22,36,74,.15)` |
| Spans 1 / 2 | `rgba(110,26,16,.2)` / `rgba(22,36,74,.18)` |
| Radius / small / pill | `2px` / `2px` / `3px` |
| Shadow | `1px 2px 0 rgba(40,25,10,.28)` |
| Opaque raised surface | `#dcc49a` + paper texture, strong border, the shadow above |
| Headings font | **IM Fell English** 400. Card title 2.8rem. |
| Body font | **EB Garamond** weight **500**, 1.22rem, line-height **1.8** |
| UI font, including sidebar | **EB Garamond** |
| Section labels | **IM Fell English SC**, not uppercase, letter-spacing .04em, weight 400, 0.95rem |

Quick-pick tones (ink colours): `#6e1a10` oxblood, `#16244a` blue-black, `#3f5a3a` iron green, `#7a4a1c` sepia, `#8a6212` ochre, `#5a2a4a` plum.

## 4. Style effects

### 4.1 Glass styles (Ember Tide, Mirage Dusk)

- **Layout of the panes:**
  - The app container paints the style's backdrop gradient.
  - The rail, sidebar and workspace become separate rounded panes. There is a gap between the panes and the same gap around the outer edge.
  - Each pane gets its translucent background, `backdrop-filter: blur()` (plus the `-webkit-` version) and its inset ring.
  - Pane dividers are removed.
- **Floating elements:** menus, dialogs, popovers, tooltips and the colour picker use the opaque raised surface so they stay readable.
- **Graph nodes, timeline chips and edge labels** use the surface colour and may blur.
- **Performance:** don't blur long lists item by item. Blur the panes and floating layers only.
- **Glow:** apply the accent glow to primary buttons, the active world in the rail, timeline event dots and toggles.

### 4.2 Weathered Folio paper

Copy these exactly from the `folio` block in theme-lab.html:

- **`--paper`** is an SVG data-URI texture (crumpled creases, mottling, specks), followed by four radial gradients that darken the edges unevenly. It goes on the sidebar and workspace backgrounds, layered over the base colour: `background: var(--paper), <base colour>`.
- **`--rule`:** ruled lines under body paragraphs in the card editor. The line period must equal the paragraph line-height (1.8em) so the text sits on the lines.
- **`--margin-line`:** a double red margin line down the left of the card document.
- **`--ink-bleed`:** `text-shadow: 0 0 .6px rgba(19,12,6,.6)` on body text, the card title and language headwords.
- **Canvas and graph background:** graph-paper lines (`--dot`, 24px grid) instead of dots.

The texture must stay subtle behind text. If any text measures below its contrast target over the darkest mottled area, lighten the texture. Don't darken the text colours instead.

## 5. Fonts: local files only

The app uses no font CDN, and that stays. Download these Google Fonts once, as woff2, into `app/static/fonts/styles/`. Include each family's OFL license file.

| Family | Weights / styles |
|---|---|
| Crimson Pro | 400, 600, 400 italic |
| Syncopate | 700 |
| Spectral | 400, 600, 400 italic |
| Barlow | 400, 500, 600 |
| IM Fell English | 400, 400 italic |
| IM Fell English SC | 400 |
| EB Garamond | 400, 500, 600, 400 italic |

- Declare them with `@font-face` (`font-display: swap`) in one new stylesheet, loaded wherever `theme.css` is loaded.
- Each style sets `--font-serif` / `--font-sans`, plus a new `--font-display` and `--font-label` where needed. Keep proper fallback stacks.
- Classic keeps its current fonts.
- Keep the files small: Latin subset only, and only the weights listed. `fonttools` and `brotli` are already in `requirements.txt` if you need to subset.

## 6. The style setting

### Data

- Add `style: str = "classic"` to `World`, validated against the four ids.
- **Existing worlds** get `classic`, so nothing changes until the user picks a style. Use `schema_upgrade` the same way other fields are handled.
- **New worlds** get `ember-tide`.
- The world API reads and writes `style`.

### Applying the style

- **World pages:** render `data-style="<id>"` on `<html>` from the server, in `base.html` or the templates that know the world. This avoids a flash of the wrong style on load. It covers every page inside a world: workspace, card types, the calendar form, relation types and so on.
- **Pages outside a world** (the worlds list) use Classic.

### World settings dialog

- Add a **Style** field under Description: a row of four selectable tiles.
- Each tile shows the style name plus three or four swatches drawn from that style.
- Picking a tile previews it live by setting `data-style` on `<html>`. **Save** persists it. **Cancel** or closing restores the previous style.
- After saving, `announce()` reports it as other settings do.
- Keyboard and screen reader: arrow keys move between tiles, as in a radio group.

## 7. Custom card-type colours

### Data

- Add `color: str | None = None` to `CardType`. Validate `^#[0-9a-fA-F]{6}$` and store it lower-case.
- `tone` stays. **If `color` is set, it wins over `tone`.**
- Choosing a quick-pick tone or Auto clears `color`.
- Existing data needs no migration.

### Editor (card type form, Tone row)

- Keep Auto and the six circles. They now show the current style's tones.
- Add a seventh circle, **Custom**. When no custom colour is set, it shows a colour-wheel icon. When one is set, it's filled with that colour.
- Clicking Custom opens a small popover containing:
  - a native `<input type="color">`;
  - a hex text field, in sync with the colour input;
  - a live preview: the type's icon and name as a chip, shown on the style's sidebar background and on its main background.
- Typing an invalid hex shows an inline error. It is never saved silently.

### Rendering

- Wherever a type's tone is applied today (inline `--tone`, as in `.tone-icon` and the other `tone` uses in `kinds/*.js`, `sidebar.js`, `timeline_axis.js`, `properties.js`, `dom.js`), use the custom hex when set.
- **The stored hex is never altered.** For each type, derive two readable variants in JS:
  - `--tone-text`: the colour mixed toward the style's text colour in 5% steps until it reaches ≥ 4.5:1 contrast against the main background.
  - `--tone-ui` (icons, borders, outlines): the same method with a target of ≥ 3:1.
- Recompute both when the style changes.
- Fills (chip backgrounds, span fills) use a 16–20% `color-mix` of the raw colour.
- Use the derived variants for quick-pick tones too, so all tones follow one path.

## 8. Accessibility

- **Contrast targets:** text ≥ 4.5:1; muted text ≥ 4.5:1 where it carries information; UI borders and icons ≥ 3:1.
- **How to measure glass styles:** measure against the pane colour composited over the brightest part of that style's backdrop. If something fails, raise that pane's opacity a little rather than changing hues.
- **Document the results** in the `theme.css` header table, one block per style.
- **Focus ring:** a visible focus ring in every style, using `--focus-ring` built from each style's colours.
- **Reduced motion:** honour `prefers-reduced-motion` by not animating the style switch.

## 9. Don'ts

- Don't change layouts, spacing systems or features beyond this spec.
- Don't take colours from the user's pixel-art images. Those are in-universe art, not the app theme.
- Don't load anything from a CDN at runtime.
- Don't put colour literals outside `theme.css`. The one exception is the user's custom hex, which arrives as data.

## 10. Acceptance checklist

- [ ] Classic looks identical to before. Compare screenshots of the card view, graph, timeline, canvas, language view, card type form and worlds list.
- [ ] Each new style matches the matching skin in theme-lab.html on the card view, relation graph, timeline and language view.
- [ ] Switching style in World settings previews live; Save persists across reload; Cancel reverts.
- [ ] Two worlds with different styles each open in their own style with no flash.
- [ ] All new fonts load offline from local files.
- [ ] Weathered Folio body text sits on its ruled lines, and its texture never drops text below 4.5:1.
- [ ] Menus, dialogs and popovers are readable on both glass styles.
- [ ] A custom colour can be picked, typed as hex, saved and reloaded. Picking a quick tone afterwards clears it.
- [ ] A very light custom colour (e.g. `#f5f0e0`) and a very dark one (e.g. `#101010`) both stay readable as text in every style.
- [ ] Tests added for: `World.style` validation and upgrade default; `CardType.color` validation; the API round trip for both fields; the contrast-adjust function (pure JS or mirrored in Python).
- [ ] `docs/manual-test-checklist.md` and `PROGRESS.md` updated.
