# Canvas expansion: build brief

Requested by the user on 2026-12-13 in the project thread "Expand the canvas feature". It extends §10 (Canvas) and §17 P2 (notes). This is an **interface-only** job. Never write, suggest or generate story content. Test text is synthetic filler, and tests never run against the user's real worlds.

## The user's answers
- **Extra board content:** freehand drawing.
- **Arrows:** canvas-only by default, with an option to turn one into a real relation.
- **A JavaScript library is allowed** for drawing (and later export). Vendor it as an ES module under `app/static/vendor/`, because the app has no build step. Record its name, version and licence in PROGRESS.
- **Build now (12):** 1 arrows/connectors, 2 frames/groups, 3 colours and sizes, 5 undo/redo for every canvas action, 6 snap/align/distribute/arrange, 8 freehand pen/highlighter/shapes, 9 rich text in notes, 10 minimap/zoom to selection/search within canvas, 11 copy/paste/duplicate (also between canvases), 12 lock and z-order, 14 checklist items, 15 status pins/labels on tiles.
- **Later, not now (add to §5 "What's left for later"):** 4 loose images on the board (pixelated option), 7 other documents (map, timeline, tree, canvas portal) on the board, 13 board background, 16 blank layout templates, 17 PNG/SVG export, 18 presentation mode, 19 JSON Canvas import/export.

## Fixed rules (from earlier briefs; still apply)
- Branch `canvas-plus` from `master`. Make one commit per phase. Merging is the user's call. `planning-views` is still unmerged: don't touch it, and this job's PROGRESS section is §25.
- Build one phase at a time. Report at the end of each phase, then **wait for the user's go-ahead**. Propose the approach for anything not settled here before building it.
- Old canvases load unchanged. Every new field has a default, and there is no migration unless it's approved. A canvas holding only cards is written exactly as it is today.
- All writes go through `atomic.write_json`. Item changes go through dedicated endpoints, like `/items`, `/notes`, `MANAGED`. Any error leaves the canvas unchanged.
- Colours come only from theme tokens and tones (`--tone-1…6`, accents and their tints), so they follow every style. No hex, `rgb()` or `hsl()` outside `theme.css`, and no new hues. Check every new surface in all styles once.
- Everything new is keyboard-usable, announced in words and named for screen readers, and keeps the translucent, borderless look.
- No new Python dependencies. The one JS library above is allowed.
- Testing policy: while editing, run only the touched modules' pytest with `-x -q`. At a phase's end, run the fast tier once plus that phase's Edge checks (about an 8-minute budget). Run the full tier once, at the end of the job, on the user's PC.

## Phases
| Phase | Features | Notes |
|---|---|---|
| P1. Foundation | 5, 11, 12 | Typed items in `CanvasData` (card, note, plus room for connector, frame, stroke, checklist). Canvas-wide undo/redo stack (Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z) covering add, move, remove, edit and every later item type; the existing removal toast stays. Copy, paste and duplicate (Ctrl+C/V/D) within and between canvases; a card already on the target canvas is skipped and announced (still at most once per canvas). Lock/unlock, and bring forward / send back / to front / to back. Revisit the 1,000-item limit with strokes in mind and propose a number. |
| P2. Connectors | 1 | User-drawn lines between any two items (cards, notes, frames, checklists): label edited in place, direction (none, one-way, two-way), straight/curved/elbow, tone colour, dashed. They stay attached while items move, can be reconnected or detached, have a "follow connection" command, and have a keyboard path to create them. They're separate from relation lines (keep that toggle). A **"Make this a relation…"** command between two cards picks a relation type and creates the real relation, with Undo; the canvas line is then removed or kept, as the user chooses in the dialog. |
| P3. Frames and look | 2, 3 | Named, tinted frames. Items inside move with them; they can fold away to a title bar; a list or Ctrl+K jumps to one. Tone colours for notes, frames, connectors and tiles. Resizable notes and frames, and small/medium/large card tiles. |
| P4. Layout and finding | 6, 10 | Snap to grid and snap to items (toggles saved per canvas). Align, distribute, and arrange the selection as a row, column or grid. Minimap (toggle), zoom to selection, and search within the canvas that steps through matching cards and notes. |
| P5. Text and status | 9, 14, 15 | Notes gain bold, italics, bullets and headings, reusing the chapter editor's formatting (§18) where possible. Stored so that search, mentions and export still read the plain text. Checklist items: a title plus tickable lines, editable in place. Status pins/labels: a small, user-defined label list per world (name plus tone) that can be put on card tiles and notes on a canvas, with no built-in label names. |
| P6. Drawing | 8 | Pen, highlighter and eraser; rectangles, ellipses, lines and arrows as shapes; tone colour and stroke width; solid or dashed. Stored as simplified point lists in the canvas file. Proposed library: `perfect-freehand` (MIT, small, ES module). Selecting, moving, undo, copy, lock and z-order all work with strokes. Off-screen strokes are skipped when drawing. |
| P7. Wrap-up | — | Full tier once, PROGRESS §25 with final report, manual-test checklist section, README note on what export does with the new item types (notes and checklists as text; strokes and frames not exported yet). |
