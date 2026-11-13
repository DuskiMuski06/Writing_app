# Maps and performance: the plan

Written 2026-11-11 from a read-only survey of the code and `PROGRESS.md` (Phase 0), then updated the same day with your decisions. No code has changed yet.

`panes` was merged into `master` on 2026-11-12 (fast-forward, at your word), and `maps-performance` was branched from it the same day. Each phase's record is in `PROGRESS.md`, section 20. Phase 2 was built on 2026-11-13; where it differs from this plan is listed there ("Phase 2: deviations").

## 1. Decided (your answers, 2026-11-11)

1. **Branch:** `maps-performance` from `master` (there is no `main`), after the `panes` full tier is reported and you've decided its merge.
2. **A map is a document of kind `map`.** Its settings (the manifest) live in the document; its binary files and `overlays.json` are in `maps/<id>/`.
3. **The graph:** the layout runs in a worker with identical results; lines and their labels are drawn on Canvas 2D; cards stay buttons and exist only while in view.
4. **No version history for maps.** A map's menu leaves out "Version history…".
5. **Test budget:** 8 minutes for Phase 1 only; 5 minutes for every other phase.
6. **Check names:** `map0_styles`, `map1_open`, `map2_paint`, `map3_water`, `map4_links`, `map5_timeline`.
7. **Brush size:** `[` and `]`, and also `,` and `.`. Conflicts checked: see section 10.
8. **No Duplicate map** in this job.

**Your changes to the plan:**
- **Region files hold 8 × 8 chunks** (512 × 512 cells), not 16 × 16, to keep each OneDrive upload small. The header still records chunks per side, so the reader never assumes it. Save time is measured and reported in Phase 2.
- **Map undo** is its own stack, active only while the map has focus. It must not interfere with Alt+Z or with Ctrl+Z in text (section 5).
- **"Positions from"** names one timeline per map. It defaults to the World's only timeline when there is exactly one.
- **PNG export:** first test whether Edge exports a 16,384 px canvas (4×). If it doesn't, the PNG is written in strips with `CompressionStream`; if that can't be done either, the scale is capped, and the UI and the report say so.
- **`PROGRESS.md`** records the fast tier's reference time as 147 to 172 s.

## 2. Assumptions you accepted

- **Character positions (Phase 6)** use the chosen timeline's followed cards (up to 8), its entries, the plans it shows and its "stays where last known" switch.
- **Terrain colours.** Built-in terrain ramps are data, like custom card-type colours: one JSON data file. The editor's own interface uses theme tokens only.
- **Travel modes and custom units** are stored in `map_library/travel.json`, so `world.json` doesn't change.
- **Rendering rules, elevation, sea level and the downhill tracer** are written in JavaScript, since they run in the browser. Their pytest tests run them under Node, as `test_overlays.py` and five other files already do. Without Node those tests skip, as today.
- **Pins and regions linked to a card** get a right-click menu in the `panes` job's pattern (Open card beside, then the card's menu).
- **Card names in map labels** are not scanned for mentions. Labels are names, not prose.
- **Each phase's record** goes in a new section 20 of `PROGRESS.md`, as every job's does.

## 3. Where the code differs from the prompt

- **The app is FastAPI,** not Flask. Routes are `/api/worlds/{world_id}/…`; files are served from `/worlds/{world_id}/…`.
- **The server's card index already exists** (`storage/snapshot.py`, since F3). It keeps every card in memory, sweeps the folder's times and sizes on each call (about 4 ms at 2,000 cards) and takes the app's own writes directly. Phase 1's server work is therefore smaller than the prompt describes:
  - move the GETs that still read every card file onto it (`/tags`, card dates, the title list, the canvas check);
  - add the same cache for documents. Every document file is re-read and checked on each document listing today, and a map's files must never be part of that.
- **The graph's layout already never blocks the page:** a big layout runs in 12 ms slices with a progress bar and Cancel. The worker replaces the slices.
- **There is no multi-step undo system.** `undo.js` offers one Undo for about 10 s after a delete or a folder move (a toast and Alt+Z), backed by the trash. Text fields use the browser's Ctrl+Z. Section 5 says how map undo fits.
- **Timeline entries belong to each timeline document** and are drawn in the browser. "Sorted per World" becomes sorted per timeline, in `timeline_axis.js`. The server doesn't change.
- **"The existing backlinks index" is three things:** card links ("Referenced by"), text mentions, and appearances in plans and timelines. "On maps" follows the appearances index (section 7).
- **The Manuscript branch** was merged into `master` on 2026-11-04. Nothing in this job touches it.
- **`PROGRESS.md` has no single module-to-tests table.** Each job's brief carried its own, with corrections recorded per section. I'll start one table in section 20 and add every new module to it.
- **Your data folder is inside OneDrive.** Each save rewrites the region files that changed (up to about 0.5 MB each with 8 × 8 chunks), which OneDrive then uploads. `atomic.py` already retries when OneDrive or a virus scanner holds a file. Save times will be measured on scratch data outside OneDrive, so the real folder may be slower; the manual checklist will cover it.

## 4. Storage layout

A world's folder today holds `world.json`, `cards/`, `documents/`, `images/`, `languages/`, `manuscript/`, `history/` and `trash/`. As decided:

```
<world>/documents/<map_id>.json                  kind "map"; data = the manifest
<world>/maps/<map_id>/overlays.json              overlay layers, stamp instances, rivers
<world>/maps/<map_id>/ground/r.<rx>.<ry>.bin
<world>/maps/<map_id>/political/base/r.<rx>.<ry>.bin
<world>/maps/<map_id>/political/<keyframe_id>/r.<rx>.<ry>.bin     Phase 6
<world>/map_library/terrains.json, travel.json, stamps/, pin_icons/, patterns/
```

- **Region files** follow the prompt's format (magic, version, chunk size, chunks per side, kind, a chunk table with CRC32, zlib payloads), with 8 chunks per side: 64 table entries, 512 × 512 cells, at most about 0.53 MB each. A 4096² map has 64 region files per layer kind.
- **`overlays.json` stays out of the document** on purpose. With 2,000 pins and 20,000 stamps it is one to two megabytes, and documents are read whole for every listing.
- **Atomic writes** reuse `atomic.write_bytes` (temp file, `fsync`, `os.replace`, the app's change counter).
- **Paths and ids** go through `storage/paths.py`, with a name rule for each new file, as images and language files have.
- **Uploads** (patterns, stamps, pin icons) are checked with Pillow, as card images are: header first, size limits, a generated file name.
- **Memory:** 4096² cells of terrain, elevation and territory are 64 MiB of typed arrays. Chunk images at 1× add at most 64 MiB if every chunk is cached; the LRU's byte budget keeps the total under the 300 MB target.

## 5. Undo

- **Painting and overlay edits:** a stack per open map, one step per stroke or edit, holding only the changed cells (chunk, cell index, old and new value). It has a byte budget; the oldest steps are dropped past it, and the Phase 3 report says what the budget is.
- **Keys:** Ctrl+Z and Ctrl+Y (also Ctrl+Shift+Z) act only while the map has focus. In a text field (a label being typed, a name, a number box) Ctrl+Z stays the browser's own. Alt+Z stays the app's one-step Undo and never touches the map's stack; `map2_paint` checks all three.
- **Deleting a map** goes to the trash with the usual Undo toast, as every document does.
- **Limits:** the stack lasts while the map is open and is lost on a reload, like text undo. It is cleared when another pane takes over editing.

## 6. Backups, restore, trash and export

- **Backups** copy every file of a world except `trash/` and temp files, so `maps/` and `map_library/` are included with no change. Two additions: `.bin` files are stored uncompressed (they're already compressed), and the counts list maps.
- **Restore refuses any file it doesn't know.** It gets a rule for each new file: region files by name, header and every chunk's CRC; `overlays.json` and the library's JSON against their models; uploaded pictures by name.
- **Recovering one item from a backup:** a map comes back as a copy with its folder, as a language does.
- **Trash:** deleting a map moves its document and its `maps/<id>/` folder into one trash entry, as a language's folder moves today. Restore brings both back.
- **A corrupt chunk** is reported by name, loaded as absent, and its region file is not rewritten until you confirm.
- **Markdown export** lists a world's maps in the README and adds `Maps/<title>.md` with each map's pins, regions, paths and labels as text, with links to their cards. The picture comes from the PNG export (Phase 7).

## 7. Backlinks and search

- **"On maps" on a card's page:** a new per-world index (`app/map_index.py`) of which cards are linked from which pins, regions and paths. It's rebuilt only when a map's files change, as the appearances index is. `GET /cards/{id}` gains a `maps` list, and the card page shows it under "On timelines". A click opens the map centred on the item.
- **Search (Ctrl+K):** map names are found as document titles once the kind is registered. Label text becomes a new kind of result. `f3_search` counts the kind chips, so that check changes by one.
- **A linked card deleted:** its pins, regions and paths stay and lose the link, as timeline entries do. The trash records each as a fragment, so restoring the card links them again.
- **Nested maps:** `parent_map_id` is checked on save; a chain that would loop is refused.

## 8. Files to add or change

New shared modules sit flat in `static/js/`, as `dom.js` and `menu.js` do. Workers go in a new `static/js/workers/`; map code in a new `static/js/map/`.

| Phase | Add | Change |
|---|---|---|
| 1 | `workerpool.js`, `spatialgrid.js`, `virtuallist.js`, `lrucache.js`, `workers/graphlayout.js`, `storage/docsnapshot.py` | `sidebar.js`, `timeline_axis.js`, `timeline_overlays.js`, `kinds/relations.js`, `routes/api.py`, `storage/docs.py`, `workspace.css` |
| 2 | `app/maps.py` (models and checks), `app/map_format.py`, `storage/maps.py`, `routes/maps.py`, `kinds/map.js`, `map/model.js`, `map/format.js`, `map/renderer.js`, `map/view.js`, `map/session.js`, `workers/mapchunks.js` | `doc_kinds.py`, `storage/paths.py`, `storage/docs.py`, `storage/trash.py`, `storage/restore.py`, `storage/backups.py`, `documents.py`, `search.py`, `main.py`, `tests/synthetic_world.py` (`--map`) |
| 3 | `map/tools.js`, `map/terrain.js`, `map/stamps.js`, `map/undo.js`, `map/library.js`, `workers/mapfill.js`, `app/map_library.py`, the built-in terrain and stamp data | `routes/maps.py`, `storage/maps.py`, `storage/restore.py`, `workspace.css` |
| 4 | `map/elevation.js`, `map/shading.js`, `map/rivers.js` | `map/renderer.js`, `workers/mapchunks.js`, `app/maps.py` |
| 5 | `map/overlays.js`, `map/pins.js`, `map/scale.js`, `app/map_index.py` | `app/maps.py`, `documents.py`, `kinds/card.js`, `search.py`, `storage/docs.py` (`sweep_card`), `storage/trash.py`, `itemmenus.js`, `export.py` |
| 6 | `map/timeline.js`, `map/political.js` | `storage/maps.py`, `map_format.py`, `map/renderer.js`, `overlays.js` (reused, not changed in behaviour) |
| 7 | `map/export.js` (PNG) | `PROGRESS.md`, the manual checklist |

## 9. Tests

**Existing Edge checks by area (confirmed with one grep):**

| Area | Checks |
|---|---|
| Graph | `f6_graph`, `f6_oldtree` (old trees draw identically; compares with a capture from the build before), `f6_limit` (full tier), `f6_speed`, `styles_extremes`, `pa2_context` |
| Timeline | `s4_timeline`, `s5_overlays`, `s5_echo`, `s4_oldtimeline` and `s5_toolbar` (old timelines identical, against an older build), `b5_export`, `s4_speed`, `s5_speed` |
| Sidebar | `keyboard`, `f1_tags`, `f2_filters`, `d3`, `d5`, `s1_plans`, `pa2_context`, `b3_trash`, `cards_regress` |
| Backup and export | `b1_backups`, `b2_restore`, `b5_export` |
| Backlinks and search | `f3_search`, `f4_mentions`, `m4_backlinks` |
| Timeline overlays | `s5_overlays` |

**New checks and tests:**

| Phase | Edge checks | pytest |
|---|---|---|
| 1 | `pf1_sidebar` (the virtual list: keys, folders, drag, right-click, focus kept; numbers on 2,000 cards) | the shared modules under Node; `test_read_cache` extended to documents |
| 2 | `map1_open`; speed script `map_speed` | `test_map_format`, `test_maps`, additions to `test_backups`, `test_restore`, `test_trash`, `test_export` |
| 3 | `map2_paint`, `map0_styles` (all four styles) | `test_map_render` (golden grids), `test_map_library` |
| 4 | `map3_water` | `test_map_water` (hillshade bands, sea level, the tracer) |
| 5 | `map4_links` | `test_map_overlays`, `test_map_index`, additions to `test_search`, `test_trash` |
| 6 | `map5_timeline` | `test_map_keyframes`, positions under Node |

**Baseline before any change (Phase 1):** `perf_reads`, `perf_search`, `perf_mentions`, `perf_plans`, `s2_speed`, `s4_speed`, `s5_speed`, `f1_tags`' timings. Two gaps to fill first: nothing measures sidebar scrolling, and `f6_speed` reports a graph of 0 cards (a known item in section 5 of `PROGRESS.md`), so it is fixed before it's used.

**Known numbers today** (from `PROGRESS.md`, to be re-measured): a pan step on a 2,000-entry timeline takes about 560 ms; a full sidebar redraw on 2,000 cards about 0.5 s; the document list 38 to 49 ms warm.

## 10. Risks

- **Old drawings must not move.** `f6_oldtree`, `s4_oldtimeline` and `s5_toolbar` compare every item's position with an older build. The worker layout and the timeline's windowing have to give the same positions for what's in view. If one can't, I stop and report.
- **Rows and items that aren't drawn can't be found by the browser's own Ctrl+F.** The sidebar's search and Ctrl+K still find them. Screen readers get each row's position in the full list.
- **Checks that click a particular card in the 2,000-card sidebar** (`f1_tags`, `f2_filters`) may need to search or scroll first. Their meaning doesn't change.
- **Headless Edge measures script and frame times,** not what your screen shows. The frame-rate targets get a manual check as well.
- **Shortcuts, checked against the code:** B, E, G, L, R, O, I, M, `[`, `]`, `,` and `.` act only while the map has focus and no modifier is held. The only bare-key handlers today are on the canvas, graph and timeline surfaces (N, +, -, =, 0), each only while that surface has focus. Ctrl+. (the name tooltip) and Ctrl+K keep their meaning, since they need Ctrl. Whether Edge lets a page take Ctrl+Y is verified in Phase 3, with a manual check.
- **`f6_limit`** adds about 800 s to the final full tier, as the prompt says.
