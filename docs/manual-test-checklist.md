# Manual test checklist: workspace redesign

Run through this in your own browser after starting the app with `python run.py`
(http://127.0.0.1:8000). Tick each box when the result matches.

**Before you start**
- Make a copy of `data/worlds` first if you want to try destructive steps (deleting cards, folders, a world) without touching your real world. Alternatively, use a throwaway world: create it in step 1.4 and delete it at the end.
- Steps marked ⌨ should be done with the keyboard only.
- "Wait a moment" means about one second, long enough for autosave.

---

## 1. First look and worlds

- [ ] **1.1** Open http://127.0.0.1:8000. It goes straight to your most recently used world, and the page is mostly black, with slate panels and amber highlights.
- [ ] **1.2** The browser tab shows a small amber icon with three dark lines. There are no errors in the browser console (F12 → Console).
- [ ] **1.3** The icon rail on the far left shows a rounded monogram for each world (e.g. "KA"). The current one is filled amber, with a small bar beside it.
- [ ] **1.4** Click **+** in the rail, name the world "Test World" and create it. You land in the new, empty world.
- [ ] **1.5** Click the world name at the top left of the tab bar. A menu lists your worlds with a check on the current one. Switch back to your world.
- [ ] **1.6** Open **World settings** (gear at the bottom of the rail, or the world menu). Rename a world and save. The new name appears in the tab bar, the rail tooltip and the browser tab title.
- [ ] **1.7** Visit http://127.0.0.1:8000/no-such-page. You get a dark "404" page with a "Back to the workspace" button, not a white page.

## 2. Sidebar

- [ ] **2.1** The sidebar lists your cards with their image thumbnail or a type icon tinted in the type's colour.
- [ ] **2.2** Type part of a card's title, an alias, a tag, or a type name ("faction") into **Search documents**. The list filters as you type. Escape clears it.
- [ ] **2.3** Search for nonsense. It says "Nothing matches …".
- [ ] **2.4** Click the panel button at the far left of the tab bar. The sidebar collapses and the button's label changes. Click again to bring it back.
- [ ] **2.5** ⌨ Tab into the search box, press ↓ to reach the list, and use ↑ ↓ Home End. Enter opens the focused card, and Ctrl+Enter opens it in a new pane beside the current one.
- [ ] **2.6** The quick-create row at the bottom has, left to right: **New card**, **Relation trees** (the branching icon, offering **Show relations** and **New relation tree…**), **New timeline**, **New canvas** and **New language** (the speech-bubble icon). Each one works.

## 3. Tabs and panes

- [ ] **3.1** Click a card in the sidebar. It opens in the pane and a tab appears with its icon and title. The active tab has an amber line on top.
- [ ] **3.2** Ctrl-click (or middle-click) another card. It opens in a second pane beside the first, each taking half the width.
- [ ] **3.3** Click the first card in the sidebar again. Its existing pane gets focus (amber line on that pane's header) instead of a duplicate opening.
- [ ] **3.4** Drag the thin line between panes to resize them. Double-click the line to make them equal again.
- [ ] **3.5** ⌨ Tab to the line between panes and press ← / → (Shift for bigger steps). The panes resize.
- [ ] **3.6** Open a third pane. With a narrow window, panes stop at a minimum width and the pane area scrolls sideways instead of squashing.
- [ ] **3.7** Use **Maximize** (the corners icon) in a pane's top-right: only that pane shows. Click it again (now "Restore") to bring the others back.
- [ ] **3.8** Close a pane with its **×**. The remaining panes share the space.
- [ ] **3.9** Drag a tab left or right in the tab bar. Its position changes.
- [ ] **3.10** ⌨ Focus a tab and use ← → to move between tabs, Enter to show one, and Delete to close it.
- [ ] **3.11** Click **+** at the end of the tabs. An "Open something" page appears with search and recent cards, and picking one replaces that tab.
- [ ] **3.12** In a pane's **⋯** menu, choose **Open in split**. The same card shows in two panes.

## 4. Editing a card in place

Use a test card for these. Create one with **New card** → pick a type; its title is selected, ready to type.

- [ ] **4.1** Click the title and change it. "Unsaved" then "Saving…" then "Saved" appears in the pane's top-right. The tab and sidebar update.
- [ ] **4.2** Press Enter in the title. The cursor moves to the first section's text.
- [ ] **4.3** Type in a section heading and its body. Press Enter in the body for a new line. The text box grows with no inner scrollbar.
- [ ] **4.4** Copy some formatted text (bold or coloured, from a web page or Word) and paste it into a section. Only plain text arrives.
- [ ] **4.5** Type `<b>hello</b>` into a section. It stays literally as typed, not bold.
- [ ] **4.6** Hover a section. Move up / move down / delete buttons appear (also when you Tab into the section). Moving keeps focus on the button you pressed.
- [ ] **4.7** Delete a section that has text. An "Undo" toast appears, and Undo brings the section back where it was.
- [ ] **4.8** **Add section** adds a new empty section with the cursor in its heading.
- [ ] **4.9** Reload the page (F5). Every change is still there.
- [ ] **4.10** Clear the title completely and wait. The pane shows "Title can't be empty" with Retry, and your other edits still save. Type a title again and it shows "Saved".

## 5. Card header: aliases, tags, type, visibility, properties, image, links

- [ ] **5.1** ⌨ Next to the tag icon, activate **+ Add**, type an alias and press Enter. A chip appears and the box stays open for another. Type a second alias followed by a comma: another chip.
- [ ] **5.2** Type some text and press Escape. Nothing is added and focus returns to "+ Add".
- [ ] **5.3** Open "+ Add" again and press Backspace in the empty box. The last chip is removed.
- [ ] **5.4** Click a chip's **×**. It's removed and focus moves to the next chip (or "+ Add").
- [ ] **5.5** Do the same with the **#** tags row.
- [ ] **5.6** Click the type badge (e.g. "Faction ▾"). A menu lists your types, each icon in its type colour, with the current one checked. Pick another type: the badge and colour change and an Undo toast appears. Undo switches it back and the properties return.
- [ ] **5.7** Click the eye button. It switches to a crossed-out eye ("Hidden"), and in the sidebar the card's title dims with a small crossed eye. Click again to make it visible.
- [ ] **5.8** **+ Add property**: add a field of each kind your types offer (text, long text, dropdown, link to a card…). Each row is edited in place, and links to cards show an open-link button that opens that card.
- [ ] **5.9** In a number field (if a type has one), type `1e`. The row says "… must be a number" and nothing else is blocked.
- [ ] **5.10** Remove a property row with its **×**. Its value clears, with an Undo toast.
- [ ] **5.11** **+ Add property → Custom property…** adds a row where you can type both the name and the value.
- [ ] **5.12** Click the image (or the empty image box):
  - With an image, a menu offers **Replace image…** and **Remove image**. Remove has Undo.
  - Replacing via the file picker updates the image and the sidebar thumbnail.
  - Dragging an image file from your desktop onto the box uploads it.
- [ ] **5.13** **+ Add link** at the bottom: type a relation (suggestions appear), pick a card and Add. Open that other card: it shows the link under "Referenced by", read from its side (see section 12). Remove the link with its **×**; it disappears from both cards.

## 6. Pane menu actions

- [ ] **6.1** **⋯ → Duplicate card** creates "Copy of …" (with the same text and image) and opens it beside the original.
- [ ] **6.2** **⋯ → Delete card…** asks for confirmation. After deleting, its tabs and panes close and it leaves the sidebar.
- [ ] **6.3** **⋯ → Move to folder…** lists your folders. Choosing one files the card. "New folder…" creates a folder and moves the card into it.

## 7. Folders and the filter/sort menu

- [ ] **7.1** Click the new-folder button next to search. A folder appears with its name ready to type. Type a name and press Enter.
- [ ] **7.2** Drag a card from the sidebar onto the folder. It moves inside (the folder highlights while you drag). Drag it onto the **CARDS** heading to take it out again.
- [ ] **7.3** ⌨ Focus the folder in the list:
  - ← collapses it and → expands it;
  - F2 renames it;
  - the Menu key (or Shift+F10) opens Rename / Delete.
- [ ] **7.4** Double-click a folder to rename it.
- [ ] **7.5** Delete a folder that has cards. The confirmation says the cards will move out, and afterwards they're back at the top level, not deleted.
- [ ] **7.6** Open the filter/sort button:
  - Sort by **Recently updated**: the order changes.
  - Tick a card type: only that type shows, the button gets an amber dot, and the list says "Filtered: n of m · Clear".
  - **Clear** shows everything again.

## 8. Remembering the workspace

- [ ] **8.1** Open three cards across two panes, resize them, collapse the sidebar, collapse a folder and pick a sort order. Reload the page. Everything comes back exactly as you left it.
- [ ] **8.2** Switch to another world and back. Each world remembers its own layout.
- [ ] **8.3** Delete a card that was open (from another window, or via the API). On reload, its tab quietly disappears.
- [ ] **8.4** Open a direct card link (http://127.0.0.1:8000/worlds/<world-id>/cards/<card-id>). Your saved layout loads with that card opened on top.

## 9. Two windows, unsaved work, and conflicts

Open the same world in two browser tabs or windows (A and B), showing the same card.

- [ ] **9.1** Edit the title in A and wait. B's title and sidebar update by themselves.
- [ ] **9.2** In B, type in a section without pausing, then quickly add an alias in A. Both changes end up saved (B shows "Saved"; reload to confirm).
- [ ] **9.3** Turn Wi-Fi off, or stop the server (Ctrl+C in its terminal), then type in B. B shows "Can't reach the server. Retrying in …" and your text stays on screen. Restart the server. B saves on its own (or press Retry).
- [ ] **9.4** With the server stopped, type in B, then reload B. Your typed text is restored and saves once the server is back.
- [ ] **9.5** With the server stopped, type in a section in B. Start the server, then in A change the same section and wait for "Saved". B now shows **"Changed elsewhere · Keep mine · Load theirs"**:
  - **Keep mine** saves B's text over A's.
  - Repeat the step and choose **Load theirs** instead: B shows A's text.
- [ ] **9.6** Make an edit and immediately try to close the tab. The browser asks before leaving if the save hasn't finished.
- [ ] **9.7** Create a folder in A. It appears in B. Delete a card in A: its tab closes in B.

## 10. Card types page and migration

- [ ] **10.1** World menu → **Card types…**: the page matches the dark theme, with icons and type colours. The breadcrumb leads back to the workspace.
- [ ] **10.2** Edit a type:
  - pick a different **Tone** swatch (six palette colours plus Auto);
  - the field rows' ↑ ↓ × buttons work.
  - Save, return to the workspace, and the type's colour has changed on its badge and icons.
- [ ] **10.3** `data/backups/` contains `worlds-20261001-210130/` with your original files (House Ksum still has its old `description` there).
- [ ] **10.4** Run `python -m app.migrations --dry-run`. It says "Everything is already up to date."

## 11. Keyboard-only run ⌨

- [ ] **11.1** Unplug or ignore the mouse and Tab from the top of the page: rail → tab bar → sidebar → pane. Every stop shows a clear amber focus ring.
- [ ] **11.2** Open and use every menu (world, filter, type picker, pane ⋯, add property) with Enter / arrows / Escape. Escape returns focus to the button that opened it.
- [ ] **11.3** In the new-world and settings dialogs, Tab stays inside the dialog, and Escape closes it.
- [ ] **11.4** Optional, if you use a screen reader (NVDA or Narrator):
  - icon-only buttons announce their names ("Close pane", "Remove alias …");
  - tabs announce as tabs with "selected";
  - save status changes are announced.

## 12. Relationships and relation types

Use three throwaway cards: two places (say "Varn" and "Kalud") and two characters ("Ada" and "Bea").

- [ ] **12.1** On Varn, **+ Add link**: the relation box suggests both readings of each type ("located in" and "contains", "parent of" and "child of"…).
- [ ] **12.2** Type "located in" and pick Kalud. The line under the boxes reads **Varn → located in → Kalud**. Add it: the Links list shows "located in Kalud".
- [ ] **12.3** Open Kalud. Under "Referenced by" it reads **contains Varn**, not "located-in".
- [ ] **12.4** On Kalud, add "contains" → Varn. A message says **Already linked: Kalud → contains → Varn**, the form stays open and nothing is added.
- [ ] **12.5** On Ada, add "ally of" → Bea (the preview uses — instead of →). On Bea, adding "ally of" → Ada says it's already linked.
- [ ] **12.6** On Ada, type a new name such as "sworn to". A checkbox offers **Also save "sworn to" as a relation type**. Tick it and add the link to Bea. On Bea it reads **← sworn to Ada**.
- [ ] **12.7** Give a character a **Home** (a card-link property) pointing at Varn. Varn's "Referenced by" shows **home of** that character.
- [ ] **12.8** World menu → **Relation types…** (also linked from the Card types page, which now lists the types as chips).
  - Give "sworn to" the reverse reading "sworn by" and save.
  - Back in the workspace, without reloading, Bea now shows **sworn by Ada**.
- [ ] **12.9** On the Relation types page, tick **Two-way** on a row: its reverse box greys out. Add a row named "Contains" and save: the page says the name is already used and keeps what you typed.
- [ ] **12.10** Remove a type that links use and save. Those links stay, now reading as plain text ("← …" from the other card).

## 13. Relations view

Use a world with some relationships, e.g. the cards from section 12, plus a few card-link properties (Located in, Faction, Leader…).

- [ ] **13.1** On a card, click **Show relations** (next to the LINKS heading, or in the pane's ⋯ menu). A pane opens beside it titled **Relations · <card>**, as a **Tree** centred on the card (amber outline).
- [ ] **13.2** The tree reads left to right: what the card says about others is on its right, what others say about it is on its left. Lines from properties are dashed, one-way relations have arrows, and two-way ones don't.
- [ ] **13.3** Change **steps** from 2 to 1 and 3. Fewer or more cards appear.
- [ ] **13.4** Click another card in the tree. The tree re-centres on it and the tab title changes. Double-click a card: it opens in a pane beside.
- [ ] **13.5** Click **Graph**. Every related card in the world appears. Click one: its lines turn yellow and show their labels. Hover another to see its labels. Escape (with a card focused) clears the selection.
- [ ] **13.6** Click **Outline**. Relations are listed by type ("located in · reverse: contains"). Clicking a name opens that card.
- [ ] **13.7** Zoom with − / + and **Fit**, and with Ctrl + mouse wheel. Drag the empty background to pan, and use the mouse wheel to scroll around.
- [ ] **13.8** Drag a card in the graph. It moves (and its lines follow) without being selected. It goes back when the layout redraws, e.g. after a filter change.
- [ ] **13.9** Open the filter button:
  - untick a relation type: its lines disappear, the button gets an amber dot, and the summary says "Filtered · Clear";
  - untick **Card-link properties**: the dashed lines go;
  - untick a card type: its cards go;
  - **Clear** restores everything.
- [ ] **13.10** With the view open, add a link on some card in another pane. Within a second the view shows it.
- [ ] **13.11** Reload the page. The relations tab comes back with the same layout, centre card, filters and zoom.
- [ ] **13.12** The **Relation trees** button in the sidebar's bottom row → **Show relations** opens **Relations** for the whole world.
- [ ] **13.13** ⌨ Keyboard only:
  - Tab to **Show relations** on a card and press Enter: focus lands on the centre card.
  - Arrow keys move along relations, and Space centres on the focused card.
  - Enter opens the focused card.
  - "+", "-" and "0" zoom and fit.
  - Shift+Tab walks back through zoom, filter, steps and the layout buttons, each with a visible ring.
- [ ] **13.14** A card with no relationships shows "<card> has no relationships yet." with a **Show the whole world** button.

## 14. Saved relation trees

- [ ] **14.1** In a Relations view (section 13), click **Save as tree…**.
  - The name box starts with a suggestion ("<card> relations"), already selected.
  - Type "Ksum family" and press Enter. The tree opens in a tab named **Ksum family** and appears in the sidebar under **RELATION TREES**.
- [ ] **14.2** In the saved tree, change the layout, steps, a filter and the zoom, then wait a second. Close the tab and reopen it from the sidebar: everything is as you left it.
- [ ] **14.3** Make a change and close the pane straight away. Reopen it: the change was kept.
- [ ] **14.4** Open the same tree in a second browser window. Change the layout in the first window: the second follows within a second or two.
- [ ] **14.5** Pane **⋯ → Rename…**: the tab, the pane title and the sidebar update (also in the second window). Try a name of just spaces: the dialog says **A document needs a name.** and stays open.
- [ ] **14.6** ⌨ In the sidebar, focus the tree and press **F2**: the rename dialog opens. Press **Shift+F10** (or the Menu key): its actions menu opens (Rename, Duplicate, Move to folder, Delete).
- [ ] **14.7** **⋯ → Move to folder…** → a folder (or **New folder…**). The tree moves into it under RELATION TREES. Drag it onto the RELATION TREES heading to take it out again.
- [ ] **14.8** **⋯ → Duplicate tree**: "Copy of …" opens beside, with the same settings.
- [ ] **14.9** **⋯ → Delete tree…**: the question says only the saved view goes, and focus starts on **Cancel**. Delete it: its tab closes (also in the second window), and the cards and their links are untouched.
- [ ] **14.10** The sidebar's **Relation trees** button → **New relation tree…**: it suggests "<world> relations" and opens a whole-world graph.
- [ ] **14.11** Stop the server, change a saved tree's layout, and wait. A message says **Couldn't save "…". Can't reach the server.** with **Retry**. Start the server and press Retry: it saves.
- [ ] **14.12** Delete the card a saved tree is centred on. The tree falls back to the whole world instead of breaking.


## 15. World calendar

Use a throwaway world, or a copy of `data/worlds`: steps 15.4 and 15.5 change dates.

- [ ] **15.1** World menu → **Calendar…** (also linked from the Calendar section of the Card types page). A new world starts with one era, "Year", with no months.
- [ ] **15.2** Build a calendar:
  - Name the first era "First Age", give it the abbreviation "FA" and a length of 1200 years.
  - **+ Add era** "Second Age" ("SA", with no length).
  - **+ Add month** three times: Thawmonth 30, Highsun 60, Frostfall 30.
  - Use the arrow buttons to reorder a row, then put it back.
  - **Save calendar**. The Card types page shows the eras, the months and an example date.
- [ ] **15.3** On the Card types page, give a character type a property of kind **World date** (say "Born"). On a character card, the property shows [c.] · day · month · year · era, and a new date starts in the latest era. Enter 12 Highsun 340 SA and wait a moment. Hovering the property shows "12 Highsun 340 SA". Reload: the date is still there.
- [ ] **15.4** Try a day of 61 in Highsun. The property shows an error, and nothing is saved until it's fixed. Clearing the year clears the date.
- [ ] **15.5** On the calendar page, remove the Second Age and save. The page lists the dates that would no longer fit and offers **Save anyway**. Save anyway: the card keeps its date, shown as an unknown era. Put the era back (same name) and save: the date reads correctly again.
- [ ] **15.6** With a card open in another window, rename a month on the calendar page and save. Within a second or two, the open card shows the new month name.
- [ ] **15.7** **Load the Gregorian calendar** only fills the form (BCE counting down, CE, and twelve months). **Cancel** leaves the calendar as it was.

## 16. Timelines

Use the calendar from section 15 and a few cards. Give two characters a **Born** date, and link them to each other with "ally of".

- [ ] **16.1** The sidebar's **Timelines** button → **New timeline**. It suggests "History of <world>" and opens in a tab, under **TIMELINES** in the sidebar.
- [ ] **16.2** **Add entry**:
  - Title "Founding of Varn", a card, a start year, with **c.** ticked. Add it: a dot appears on the line, with a label above showing the card's icon and the title. The dot is hollow because the date is approximate.
  - Add a span "The Long War" (start 3 SA, end 40 SA, lane "Wars"). It appears as a bar below the line.
  - An end before the start is refused under **End**, and nothing is added.
- [ ] **16.3** **Card dates** → tick **Born**. Both characters' births appear as dots labelled "<card> · Born". Clicking one opens the card beside.
- [ ] **16.4** Add entries whose labels would collide. The labels lift to higher rows on longer stems, and the dots stay on the line. Overlapping spans stack in separate rows, and a bar keeps its row while you zoom.
- [ ] **16.5** Zoom:
  - **Zoom to…** Century, Decade, Year and Month: the ticks change to years, then months, then days. Era starts are taller ticks with the era's name.
  - − / + and Ctrl+mouse wheel zoom.
  - **Whole timeline** fits everything.
- [ ] **16.6** Drag the background to pan, and use the mouse wheel to move sideways. When entries are off-screen, **← n earlier** / **n later →** appear; clicking one brings the nearest entry into view.
- [ ] **16.7** Drag a dot later: its date changes, rounded to the zoom (years, months or days). Drag a bar's end to stretch it, or its middle to move both ends. Reopen the entry: the dates match.
- [ ] **16.8** Double-click empty space: the new-entry dialog opens with the start already filled in at that date.
- [ ] **16.9** An entry with no start shows in the **Undated** tray at the bottom. Clicking it opens the editor.
- [ ] **16.10** **Focus** → a character, with **only that card**: only their entries and dates show, and the summary says what's hidden. **+ 1 step** adds their ally. **Everything** shows all again.
- [ ] **16.11** **List** shows the entries in date order, with card dates mixed in and Undated last. **Order only** numbers them, with earlier/later buttons. In the Axis, Order only spaces the entries evenly, and dragging one reorders it. Switch back to **By date** and **Axis**.
- [ ] **16.12** Edit an entry and delete it. A message offers **Undo**, which puts it back. On a linked card, the footer's **On timelines** lists the entry.
- [ ] **16.13** Pan and zoom, then reload the page. The timeline comes back with the same layout, zoom and position.
- [ ] **16.14** Open the timeline in a second window. Add an entry in the first window: the second shows it within a second or two. Rename, duplicate, move to folder and delete work from the pane's ⋯ menu, as for relation trees (section 14).
- [ ] **16.15** Delete a card that an entry links to. The entry stays, keeping its title, and is no longer linked.
- [ ] **16.16** ⌨ Keyboard only:
  - Tab from the toolbar into the timeline: all the entries are one Tab stop, with an amber ring around the label (or the bar).
  - ← → go through the entries in time order (above and below the line alike), Home and End go to the first and last, and an entry off-screen scrolls into view.
  - **+**, **-** and **0** zoom and fit. Moving through a fitted timeline doesn't shift it.
  - Enter edits the entry (or opens the card, for a card date). Escape returns focus to the same entry.
  - Change the year and press Enter to save: the dot moves, and focus is back on that entry.
  - Add a new entry from **Add entry**: focus returns to **Add entry**, and the next Tab into the timeline lands on the new entry.
  - Delete an entry from its dialog: focus goes to **Add entry**.
- [ ] **16.17** Optional, if you use a screen reader: an entry reads as "<title>, <date>[, lane …]". Approximate dates say "c.", spans say "… to …", and card dates end "from the card". Moving an entry announces its new date.

- [ ] **16.18** Click the line (Axis, By date):
  - over an empty stretch of the line the cursor turns into a pointer, and a faint dot with the date follows it;
  - zoomed out it shows years, closer in months, closer still days;
  - hover just either side of an era start: the label names the era ("1200 FA" / "1 SA");
  - left of the first era there's no dot and clicking does nothing.
- [ ] **16.19** Click the line: a solid dot appears where the faint one was, with a small box (Title, Link a card, the date, **More…**). Type a title and press Enter: the entry appears at exactly the date the box showed, and keyboard focus is on it.
- [ ] **16.20** Escape in the box: the dot and the box go, and nothing is saved. Enter with nothing typed: "Type a title or pick a card." Click elsewhere with a title typed: it saves; with nothing typed: it just closes (and that click doesn't start another one).
- [ ] **16.21** In **Link a card**, type part of a name: matching cards are listed. ↓ / ↑ choose and Enter picks. Enter again saves an entry named after the card and linked to it. **More…** opens the full dialog with the title and date filled in.
- [ ] **16.22** Drag along the line: it pans, and no box opens. Clicking an existing dot (or label, or bar) still edits it. Double-clicking empty space away from the line still opens the full dialog.

- [ ] **16.23** Give a card a picture and link it to an entry (or show its date with **Card dates**): the entry's label shows the picture in a small circle instead of the type icon. Cards without a picture still show their type icon. The **Link a card** search shows the pictures too.

## 17. Canvases

Use a few cards, two of them with a picture, and some relations between them (an "ally of" link, a "located in" link and a card-link property such as Home).

- [ ] **17.1** The sidebar's **Canvases** button (bottom row) → name it → it opens empty, saying how to add cards, and appears under **CANVASES**.
- [ ] **17.2** **Add cards…**: the search narrows the list (try part of a name, without accents). Tick three and add them: they appear in the middle of the view, in a grid, selected. Cards with a picture show it on a taller tile. Cards without one are compact.
- [ ] **17.3** Drag a card from the sidebar onto the board: it lands under the pointer. Drag the same card again: the one already there is selected, with "… is already on this canvas".
- [ ] **17.4** Double-click empty space: the same picker opens, and the chosen cards land there.
- [ ] **17.5** Drag a card: it moves and comes to the front. Ctrl- or Shift-click a second card, then drag either: both move together. Shift-drag on empty space: a box selects the cards it touches. Click the board: the selection clears.
- [ ] **17.6** Double-click a card: it opens beside the canvas.
- [ ] **17.7** Select two cards and press Delete (or **Remove from canvas** in the summary line). A message offers **Undo**, which puts them back where they were. The cards themselves are never deleted.
- [ ] **17.8** Zoom with − / +, the percentage button (50%, 100%, 200%) and Ctrl+mouse wheel. **Fit** shows every card. Pan by dragging the board or with the mouse wheel.
- [ ] **17.9** **Relation lines**:
  - related cards are joined: two-way relations have no arrow, one-way ones point, and card-link properties are dashed;
  - hover, select or focus a card: its lines light up and show their names;
  - dragging a card drags its lines with it;
  - turn **Relation lines** off and reload: still off. Turn it back on.
- [ ] **17.10** Pan and zoom, then reload the page: the same view. Open the canvas in a second window and move a card in the first: the second follows within a second or two.
- [ ] **17.11** Change a card's picture or name in its own pane: the tile updates. Delete a card: it leaves the canvas.
- [ ] **17.12** Pane **⋯** menu: Rename (also F2 in the sidebar), Duplicate canvas, Move to folder, Delete canvas (only the board goes).
- [ ] **17.13** ⌨ Keyboard only:
  - Tab from the toolbar into the canvas: all the cards are one Tab stop, with an amber ring.
  - Arrow keys move to the nearest card in that direction ("No card to the left" when there's none).
  - Shift+arrows move the card by a step, and Ctrl+Shift+arrows move it a little; after a pause, "Moved …" is announced and the position is saved.
  - Space selects; Shift+arrows on a selected card move the whole selection.
  - Enter opens the card beside; Delete takes it off; Escape clears the selection; + − 0 zoom and fit.
- [ ] **17.14** Optional, if you use a screen reader: a card reads as "<title>, <type>[, selected]", then its relations on this canvas ("Related here: Varn located in Kalud Reach.").

## 18. Dictionary (invented languages)

Use a throwaway world (step 1.4), so the intro in 18.1 shows. Have a picture and, if you like, a font file of your own (.ttf, .otf, .woff or .woff2) to hand. Type any spellings you like: nothing here is filled in for you.

**Making a language**
- [ ] **18.1** **New language** (bottom row of the sidebar) opens a **New language** tab with the four-step intro. **Start** leads to the form, with the cursor in the name. **Back** returns to the intro.
- [ ] **18.2** The form:
  - type a name: each script card shows it written in that script, and "Latin letters only" shows it as typed;
  - choose a script with a click or the arrow keys;
  - add a picture as the icon (**Remove** takes it off again);
  - **Or upload a font of your own…** adds a "Your font" card, previewed in the font before anything is uploaded.
- [ ] **18.3** Clear the name and press **Create**: "A language needs a name." appears under the field, with the cursor back in it. Type a name and **Create**: the language replaces the tab and appears under **LANGUAGES** in the sidebar, with its icon.
- [ ] **18.4** **New language** again: with a language already there, it goes straight to the form, and the link reads **Cancel**, which closes the tab.

**Words**
- [ ] **18.5** The empty language shows "No words yet", with **New word** and **Paste a list**. **New word**: type a spelling, press Enter. The word is listed and opened, with the cursor in its first definition.
- [ ] **18.6** **New word** with a spelling that already exists: "… already exists … Open it" appears. **Open it** opens that word; Enter instead adds a second word with the same spelling. In the list, both show their part of speech and first definition so you can tell them apart.
- [ ] **18.7** **Paste a list**: paste a few lines as `word = meaning`, including one already in the language and one without "=". The preview counts new, skipped and unreadable lines, line by line. **Import** adds the new words, and a message says how many were skipped.
- [ ] **18.8** Search by part of a spelling, then by part of a meaning: the list narrows. Nonsense says "No words match". With many words, the script on the right of each row appears as you scroll.

**The word editor** (everything is edited in place; "Saved" shows in the pane's header)
- [ ] **18.9** The headword is drawn in the script and follows as you change the spelling. A character with no glyph (a digit, say) is named in a note under it. Emptying the spelling shows "A word needs a spelling." and isn't saved.
- [ ] **18.10** Pronunciation between bars; Enter moves spelling → pronunciation → first definition. Spellcheck doesn't underline the spelling, pronunciation or section headings.
- [ ] **18.11** The part-of-speech chip: pick one from the list, or **Other…** to type your own (it's offered from then on in this language); **None** clears it.
- [ ] **18.12** Senses: type a definition and an example (italic), **+ sub-sense**, **+ another sense** (now numbered 1., 2. with sub-senses a), b)). Remove one with its ×: **Undo** brings it back.
- [ ] **18.13** **Add a section**: a heading (e.g. Origin) and text with line breaks. Delete it: **Undo**.
- [ ] **18.14** Links: **+ Add link**, choose a type and find a word (words from other languages show their language; same spellings show part of speech and meaning). **Link**. The other word shows the link from its side ("Derives" for "Derived from"). Click a linked word to open it (another language opens its own tab). Remove a link from either word: **Undo** restores it.
- [ ] **18.15** **Delete word** asks inline, naming how many links go with it, with **Cancel** focused. Delete: the next word opens, and the word's links disappear from the other words.
- [ ] **18.16** Open the same language in a second window and edit a word in the first: the second follows. Edit the same definition in both at once: "Changed elsewhere" offers **Keep mine** / **Load theirs**.

**Settings**
- [ ] **18.17** **Settings** (top right of the language): rename it (the tab and sidebar follow); replace or remove the icon (**Undo** after removing).
- [ ] **18.18** Switch scripts: the word list and the open word are redrawn. Upload a font: it's used at once, and its card shows its name and number of characters. Remove the font: the language shows Latin letters, the message says so, and **Undo** brings the font back.
- [ ] **18.19** Letter map, built-in script: **Add a row**, type two letters (e.g. a pair your language writes as one sound), press its glyph button and pick a glyph with the arrow keys and Enter. **Try a word** shows the change. A duplicate or a five-letter row is flagged and not saved until fixed. **Reset to default**, then **Undo**.
- [ ] **18.20** Letter map, your font: each row's output is shown in the font; **Pick…** lists the font's characters by Unicode block (search for a code like E000). A character the font doesn't have is warned about.
- [ ] **18.21** Fused pairs (built-in scripts): type two letters (or pick two glyphs); the joined sign shows before **Add pair**. Remove it: **Undo**.
- [ ] **18.22** **Delete language** in Settings asks inline, with the number of words. Use it on a throwaway language only: the tab closes and it leaves the sidebar.

**Detect in writing**
- [ ] **18.23** Turn on **Detect in writing** for a language. In a card's section and in a long-text property, type one of its words: it gets a dotted underline at once, in any case ("Word", "WORD"), but not inside a longer word. A language with detection off isn't marked.
- [ ] **18.24** Hover a marked word: it brightens, and after a moment a tooltip shows it in the script, its pronunciation, part of speech, first one or two meanings and the language. A spelling shared by two languages lists both.
- [ ] **18.25** ⌨ Put the cursor inside a marked word and press **Ctrl+.**: the same tooltip appears (and is read out by a screen reader). **Escape** closes it. Elsewhere, Ctrl+. does nothing.
- [ ] **18.26** In the dictionary, a word's examples and sections mark *other* words, never the word's own spelling. Definitions are never marked.
- [ ] **18.27** Add, rename or delete a word, or turn detection off, in one pane or window: the marks in the others follow within a second or two, without reloading.
- [ ] **18.28** Marks never change your text: copy a marked paragraph and paste it elsewhere; it's plain text. Undo (Ctrl+Z) works as usual.
- [ ] **18.29** In a very long section (several thousand words), marks stay smooth to type around; while you type in such a section its own marks pause and come back a moment after you stop.

**Keyboard**
- [ ] **18.30** ⌨ The whole of 18.1–18.21 works from the keyboard: Tab shows an amber ring at every stop; the word list and the script cards are one Tab stop each (arrow keys inside); menus and pickers close with Escape and return to the button that opened them.


## 19. World styles and custom card-type colours

Your existing worlds stay **Classic** until you pick another style, so start with a throwaway world (step 1.4): new worlds open in **Ember Tide**. Use any colours you like in 19.13–19.18.

**Styles**
- [ ] **19.1** Your existing worlds look exactly as before: dark, slate panels, amber highlights.
- [ ] **19.2** The new world opens in Ember Tide: the rail, the sidebar and the workspace are separate rounded glass panes over amber, teal and plum glows, with a gap around them. The selected document in the sidebar is teal with a teal bar.
- [ ] **19.3** Open **World settings**. Under Description, **Style** shows four tiles, each drawn in its own style. Click one, or use the arrow keys ⌨: the whole page switches at once.
- [ ] **19.4** With another style showing, press **Cancel**: the world's own style comes back. Again with **Escape**, and with the × button.
- [ ] **19.5** Pick a style and **Save**. A screen reader hears "World settings saved." Reload (Ctrl+F5): it stays.
- [ ] **19.6** Give two worlds different styles and switch between them in the rail: each opens in its own style, with no flash of another style while it loads.
- [ ] **19.7** In each style, open **Card types…**, **Relation types…** and **Calendar…**: the page shows its content on a glass pane (Ember Tide, Mirage Dusk) or a sheet of paper (Weathered Folio) over the dark page. A link to a world that doesn't exist (e.g. /worlds/nothing) shows the error page in Classic.
- [ ] **19.8** **Mirage Dusk**: titles and section headings in wide capitals; the sidebar and controls in a narrow sans-serif; squarer corners; the selected document is orange, with no bar.
- [ ] **19.9** **Weathered Folio**: creased, mottled paper behind the sidebar and the workspace; a dark leather rail; card text sits on faint ruled lines, with a double red margin line on the left when the pane is wide enough; the graph and canvas show graph-paper lines instead of dots.
- [ ] **19.10** In each style, open the world menu, a card's ⋯ menu, World settings and a timeline entry popover: every one is easy to read over whatever is behind it.
- [ ] **19.11** Glass styles: collapse the sidebar (button at the top left). The world name joins the tab bar as one pane. Expand it again.
- [ ] **19.12** ⌨ In each style, Tab through the rail, sidebar, tabs and a card: the focus ring is always visible, including on Folio's dark rail.
- [ ] **19.13** Turn off Wi-Fi (or unplug the network) and reload in each style: the fonts still look the same (they're local files).
- [ ] **19.14** With Windows **Settings → Accessibility → Visual effects → Animation effects** off, switching style in World settings changes the page instantly, with no fade.

**Custom card-type colours** (Card types… → Edit a type, the **Tone** row)
- [ ] **19.15** The row shows **Auto**, six circles in the current style's tones (hover for their names), and a seventh circle, **Custom**, drawn as a small wheel.
- [ ] **19.16** Click **Custom**: a popover opens with a colour picker, a hex field and a preview chip (the type's icon and name) on the style's sidebar and pane colours. Change either the picker or the hex: the other follows, and so does the preview. Rename the type or change its icon: the preview chip follows.
- [ ] **19.17** Type an invalid hex (e.g. `#12zz45`): a message appears under the field, and **Save type** won't save until it's fixed.
- [ ] **19.18** Save with a valid colour. In the workspace, the type's icon in the sidebar, tabs, card chip, links, graph, canvas and timeline uses the colour. Reopen the type: **Custom** is selected and its circle shows the colour.
- [ ] **19.19** Try a very light colour (`#f5f0e0`) and a very dark one (`#101010`), switching through all four styles: the type's icons, and in Ember Tide its chip text, stay readable everywhere.
- [ ] **19.20** Pick one of the six circles (or **Auto**) and save: the custom colour is gone, and Custom shows its wheel again.
- [ ] **19.21** ⌨ The Tone row is one Tab stop (arrow keys inside). Arrow onto **Custom**: the popover opens. **Escape** closes it and returns to the circle.


## 20. Tags

Use a throwaway world (step 1.4) with three or four cards, or a copy of your data: the tag manager changes every card that has a tag.

**Typing tags** (the **#** row on a card)
- [ ] **20.1** ⌨ Activate **+ Add** in the # row. A list of the world's tags opens under the box, most used first, each with its card count.
- [ ] **20.2** Type the start of a tag: the list narrows. ↓ and ↑ move through it (the chosen one is highlighted), Enter adds it. Enter with nothing highlighted adds what you typed.
- [ ] **20.3** Type a tag the world already has in another case or with/without accents (e.g. "#MAGIC" when "Magic" exists): the chip uses the world's spelling, "Magic". The leading # is dropped, and runs of spaces become one.
- [ ] **20.4** Type a tag the card already has, in any case: nothing is added. Type 41 characters: a message says tags can be at most 40 characters, and the text stays so you can shorten it.
- [ ] **20.5** Escape closes the list first; a second Escape closes the box and returns to **+ Add**.

**Filtering by tag**
- [ ] **20.6** Click a tag chip's text (not its ×): the sidebar shows only cards with that tag, in any case or accents, and other documents are hidden. The note reads "Filtered: n of m · #Tag · Clear". If the sidebar was collapsed, it opens.
- [ ] **20.7** Ctrl+click another tag chip: it joins the filter ("#A, #B"), showing cards with either.
- [ ] **20.8** ⌨ Tab to a tag chip's text and press Enter: same as a click.
- [ ] **20.9** Open the filter/sort button. Under **Tags**, each tag has a count; ticking several keeps the menu open. **All of these tags** shows only cards with every ticked tag; **Any of these tags** shows cards with at least one.
- [ ] **20.10** Reload: the tag filter is still on. **Clear** (in the note or the menu) clears tags along with the other filters.
- [ ] **20.11** Type a tag's name into **Search documents**: cards with that tag appear even if their titles don't match.

**The tag manager** (filter/sort button → **Manage tags…**)
- [ ] **20.12** Every tag is listed with how many cards have it. Spellings that differ only by case or accents are on one row ("Also spelled magic (1), Mágic (1)"). **Find a tag** narrows the list.
- [ ] **20.13** **Rename**: type a new name and confirm. The confirmation says how many cards change. Every card, open cards included, shows the new name; so does another window of the same world. A sidebar tag filter follows the new name.
- [ ] **20.14** Rename a tag to one that already exists: the confirmation says the two will merge, and the cards take the existing spelling.
- [ ] **20.15** **Merge into**: pick another tag from the list. A card that had both keeps one.
- [ ] **20.16** **Delete**: the confirmation (Cancel has focus) says how many cards lose the tag; the cards themselves stay.
- [ ] **20.17** **Tidy variants…** gives every tag with several spellings its most-used one, listing a few examples ("magic → Magic") and the card count first.
- [ ] **20.18** After any of these, the line under the list says what happened, with **Undo**. Undo puts the old tags back on cards nobody has changed since; any that were changed are named and left as they are.
- [ ] **20.19** ⌨ The whole manager works from the keyboard: Find, Tidy and each row's Rename / Merge into / Delete are Tab stops with a visible ring; Escape closes it and returns focus to the filter/sort button.


## 21. Saved filters

Use a throwaway world (step 1.4) with a few cards of two types, some tags, one hidden card and one link between two cards.

**Making one**
- [ ] **21.1** The quick-create row ends with **New saved filter** (the funnel icon). Name it and Save: it opens in a tab with the **Text** field focused, and the sidebar gets a **Saved filters** group listing it. The "+" tab's Create buttons offer it too.
- [ ] **21.2** With nothing set, the results show every card, with a count ("4 cards") above them.

**Editing in place** (no Edit button; changes save themselves after a moment)
- [ ] **21.3** Type in **Text**: the results narrow as you type, ignoring case and accents. Words found in a title are emphasised in it; words found elsewhere show a line saying where ("Notes: …the matched words…") with the match emphasised. A screen reader hears "n cards match".
- [ ] **21.4** Toggle card types: only those types show. With exactly one type chosen, **Properties of <Type>** appears: **Add condition**, pick a property, a test (contains, is, is any of, =, <, >, is a card of type, is empty, has a value, depending on the property) and a value. Conditions narrow the results together; at most 6.
- [ ] **21.5** Choose a second type: the conditions are kept but a note says they apply only with exactly one type.
- [ ] **21.6** Tags work like a card's tag row (suggestions, Enter), with **Any**/**All**. **Folder**, **Shown to readers**, **Relations** (has / none), **Picture** (has / none), **Referenced** (somewhere / isn't referenced anywhere, see 23.16) and **Saved in the last n days** each narrow the results.
- [ ] **21.7** **Sort**: Title, Recently updated, Type, Recently created. Close the tab and reopen the filter from the sidebar: everything you set is still there.

**Results**
- [ ] **21.8** Click a result: the card opens. Ctrl+click (or middle-click) opens it beside.
- [ ] **21.9** ⌨ Tab reaches the results as one stop; ↑ ↓ Home End move through them; Enter opens; Ctrl+Enter opens beside.
- [ ] **21.10** Open a canvas beside the filter and drag a result onto it: the card is placed there.
- [ ] **21.11** With the filter open, change a card elsewhere (add a matching tag, rename it, create or delete a card): the results follow within a second.

**Kept, not dropped**
- [ ] **21.12** Delete a card type, folder or tag that a filter uses: the filter still opens. Under the count, an **Ignored:** line names what no longer exists, and the rest of the filter still works. A deleted type shows as a "Deleted type" chip with ×; removing it saves.

**From the sidebar**
- [ ] **21.13** Set a sidebar filter (a tag, a type, Visible only) and type a search. In the filter/sort menu choose **Save as filter…**: the suggested name comes from the tags (or the search), and the new filter shows the same cards.
- [ ] **21.14** Open the same saved filter in two windows; change it in one: the other follows. ⋯ offers Rename, Duplicate, Move to folder and Delete; deleting it never touches cards.


## 22. Search everything (Ctrl+K)

**New keyboard shortcut: Ctrl+K** (⌘K on a Mac) opens search from anywhere in a world, even while typing in a card. It takes over the browser's own Ctrl+K (search the web from the address bar). Nothing else in the app uses it; the app's other shortcuts are F2, Shift+F10 / Menu, Ctrl+Enter, Ctrl+. and the arrow keys in lists.

- [ ] **22.1** ⌨ Press **Ctrl+K** while typing in a section. The Search box opens with the cursor in it, and nothing is typed into your text. The magnifier button next to the world name opens it too.
- [ ] **22.2** Before typing, it lists up to 8 documents you opened most recently, newest first. Reload the page: the list is still there.
- [ ] **22.3** Type part of a name. Results appear as you type: cards, dictionary words, timeline events and other documents (trees, timelines, canvases, languages, saved filters), with the matching letters underlined. An exact title comes first, then titles starting with what you typed, then aliases, tags, section headings and the rest of the text; among equals, the most recently changed first.
- [ ] **22.4** Accents and case don't matter ("aela" finds "Aëla"). Several words must all appear, in any order. A word found in a card's text shows a line saying where ("Notes: …") with the words underlined.
- [ ] **22.5** Each result says what it is: a card's type (and folder), a word's language, an event's timeline, a document's kind.
- [ ] **22.6** The **Cards / Words / Events / Documents** buttons turn each kind on or off. **Filter** shows a card type and a tag to narrow to; "Cards only · …" appears with **Clear**. Typing `#tag` does the same for a tag.
- [ ] **22.7** ⌨ ↑ ↓ move through the results (the highlighted one is read out by a screen reader). **Enter** opens it; if it's already open, its tab comes forward instead. **Ctrl+Enter** opens it beside. **Esc** closes search and puts you back where you were.
- [ ] **22.8** Open a dictionary word from search: its language opens on that word. Open a timeline event: its timeline opens with that entry selected.
- [ ] **22.9** Change something (rename a card, add a word, add a timeline entry), then search for it at once: the change is already found. Edit a card's file by hand in the data folder, then search again: the hand edit is found too.
- [ ] **22.10** The sidebar's **Search documents** box works as before (titles, aliases, tags, type names).


## 23. Tags that name cards, and "Mentioned in"

Use a throwaway world (step 1.4): a place card "Varn", another "Varn City", two cards both titled "Keep", and a card "Holder" whose section says "We left Varn for Varn City." Mentions are only ever shown; nothing here changes your text.

**Tags that name a card**
- [ ] **23.1** On Holder, add the tag "varn". The chip gains Varn's type icon in its colour, as a small button. Hover it: "Varn · Place". Click it: Varn opens. Ctrl+click: Varn opens beside.
- [ ] **23.2** Click the chip's text instead: the sidebar filters to the tag, as before (Ctrl+click adds it).
- [ ] **23.3** A tag "Varn Cit" or "Var" names nothing (whole names only). A tag "VARN", "  varn " or "Várn" names Varn (case, spaces and accents don't matter). A tag of one or two letters names a card with that exact title (tags have no minimum length).
- [ ] **23.4** Give another card the alias "Varn": the tag still names the card *titled* Varn (a title beats an alias). Tag "Keep": its button opens a menu listing both Keep cards with their types; pick one.
- [ ] **23.5** A card's own tags never name itself. Turn off **Find mentions of this card** on Varn (below): Holder's "varn" chip loses its button at once; turn it back on and the button returns.
- [ ] **23.6** In the tag box, type "varn c": among the suggestions, "Varn City" appears with its type icon. Choose it: the tag is added spelled exactly "Varn City".
- [ ] **23.7** In **Manage tags…**, "#varn" shows "names [icon] Varn" beside its count. Search (Ctrl+K) results for Holder list its tags with the same icons. In a saved filter's results, a row's tags show the icon buttons too (⌨ → from the row reaches them, ← goes back).
- [ ] **23.8** Rename Varn to "Varn Harbour" and wait a moment: a message says "1 card is tagged “varn”. Update it to “Varn Harbour”?". **Update** asks to confirm with the count, then renames the tag on those cards (with **Undo**). Ignore it and nothing changes. Adding or removing an alias while the title still names the tag shows no message.

**Mentioned in** (in the card's footer, below "Referenced by")
- [ ] **23.9** Varn's footer shows **Mentioned in (n)**: first **Tagged with this card (n)** (the cards whose tags name it, with the tag), then **Named in text** (each card, dictionary word or timeline entry that names it in its text, with how many times and the words around each, the name underlined). Text in titles, aliases and tags isn't counted here; Varn's own text never counts.
- [ ] **23.10** "Varn City" in Holder's text counts for Varn City, not for Varn (the longest name wins). "Varnish" doesn't count for Varn.
- [ ] **23.11** Each source opens on click (Ctrl+click beside): a card, a dictionary word in its language, a timeline entry on its timeline.
- [ ] **23.12** For a card that isn't related to Varn yet, **Link…** opens the link picker with both ends fixed ("Holder — ally of — Varn"). Save: the link is stored on Holder, and the row now says "related".
- [ ] **23.13** With more than 10 sources, **Show all n** lists the rest.
- [ ] **23.14** Change some text that names Varn (here or in another window): Mentioned in follows within a second, without reloading. Edit a card file by hand: it's noticed too.
- [ ] **23.15** Turn off **Find mentions of this card** (for a card named with a common word): Mentioned in says mentions aren't looked for, and its tags stop naming it.
- [ ] **23.16** In a saved filter, **Referenced: Isn't referenced anywhere** shows the cards no other text or tag names; **Referenced somewhere** shows the rest.
- [ ] **23.17** ⌨ All of it works from the keyboard: the chip's card button (Enter; the ambiguous menu with ↑ ↓ Enter), the suggestions, the switch (Space), each source, Link… (the picker focuses the relation), Show all, and the rename message's Update (Tab to it, Enter; the confirmation focuses Cancel).


## 24. Card names marked in writing

Use the world from section 23, with a language whose **Detect in writing** is on (section 18). The marks are only shown; nothing changes your text.

**New keyboard shortcut: Ctrl+Enter** (Cmd+Enter on a Mac) with the cursor inside a marked card name opens that card beside. Anywhere else, Enter and Ctrl+Enter do what they did before. **Ctrl+.** (section 18) also works on card names.

- [ ] **24.1** In a card's section, type another card's title or alias: it gets a thin **solid** underline at once (any case, whole words only: "Varn" yes, "Varnish" no). Dictionary words keep their **dotted** underline. A card's own name isn't marked in its own text, and names shorter than 3 letters aren't marked.
- [ ] **24.2** Rest the pointer on a marked name: after a moment a preview shows the card's type, title, aliases, the first lines of its first section and its picture. The name brightens while hovered. The preview never gets in the pointer's way.
- [ ] **24.3** Edit the card in another pane (without waiting for it to save), then hover its name elsewhere: the preview already shows what you typed.
- [ ] **24.4** ⌨ Put the cursor inside a name and press **Ctrl+.**: the preview shows and a screen reader reads it. **Ctrl+Enter**: the card opens beside ("Opened Varn beside" is announced). A name two cards share opens a small menu first; Escape puts the cursor back where it was.
- [ ] **24.5** Ctrl+click (Cmd+click) a name: the card opens beside.
- [ ] **24.6** Where a card name and a dictionary word cover the same words, the card name is marked; its preview adds "Also in <language>: …" with the word. Where one is inside the other ("Zub River" around "zub"), the longer, outer one is marked. Where they only partly overlap, the longer one is marked (the card name if they're the same length).
- [ ] **24.7** Rename a card or add an alias: its marks follow at once, without reloading. Turn off **Find mentions of this card** on it: its name stops being marked.
- [ ] **24.8** A hidden card's name is marked too; its preview says "Hidden from readers".
- [ ] **24.9** Hover a tag chip's card button (section 23): the same preview shows.
- [ ] **24.10** World menu → **Mark card names in writing** turns the marks off (dictionary words stay). Reload: still off for this world. Turn it back on.
- [ ] **24.11** Open and close a pane beside a card with marks: the marks (card names and dictionary words) stay.
- [ ] **24.12** In each style, card-name and dictionary underlines are easy to tell apart. In Weathered Folio the underline doesn't touch the ruled lines.
- [ ] **24.13** In a very long section full of names and words, typing stays smooth; while you type in it, both kinds of marks pause and come back a moment after you stop.


## 25. The relations graph: connections, groups, mentions, scope

Use the world from sections 23–24: a few cards related by links, a couple with no relations at all, one whose text names another card, and a saved filter. Open **Show relations** for the whole world (Relation trees button → Show relations), in **Graph**.

**Connections**
- [ ] **25.1** Cards with more relations are drawn bigger (filter button → **View: Size by connections**, on by default; turn it off and every card is one size).
- [ ] **25.2** ⌨ **Most connected** (toolbar) lists the top 10 cards with their counts; choosing one selects it in the graph, with focus on it. The toolbar then reads "Selected Varn · 3 relations".
- [ ] **25.3** The toolbar always says how many cards have **no relations** ("3 with no relations"). Press it: those cards appear in a tray under the graph, labelled "No relations (3)", drawn quieter. They select like any card. Press it again to hide them.
- [ ] **25.4** **n groups** lists the separate groups of related cards by size. Choose one: the view fits it and the rest is dimmed. **All groups** brings everything back.

**Mentions** (filter button → **Mentions**, off by default)
- [ ] **25.5** Cards that name each other in their text or tags are joined by **long-dashed arrows**, from the card that does the naming. (Card-link properties keep their short dashes.)
- [ ] **25.6** Select a card: the toolbar adds "7 mentions (2 by tag)", and its mention arrows are labelled with their counts. Relations and mentions are counted apart.
- [ ] **25.7** With mentions on, a card that's only named (no relations) is no longer counted as having no relations.

**What's shown** (filter button)
- [ ] **25.8** **Cards from**: the whole world, or a saved filter (only the cards it matches). **Tags (any of)**: only cards with one of the ticked tags. Card types as before. Delete the saved filter in use: the graph says it no longer exists and shows everything again; nothing else breaks.

**Outline** (the screen-reader path)
- [ ] **25.9** ⌨ After the relations, the Outline lists **Most connected** (each with its counts and **Select in graph**), **Groups** (each a disclosure listing its cards, with **Show in graph**), **Isolated** (the cards with no relations, or a **List them** button) and, with mentions on, **Mentions** (who names whom, with counts). Long lists show 50, then **Show all**.
- [ ] **25.10** Centred on a card (Tree, or a selection), the Outline ends with **Connections → Show the whole world**.

**Saved trees**
- [ ] **25.11** A relation tree saved before this update looks exactly as it did (no sizing, no tray, no mentions). New options chosen in a tree are saved with it and come back after a reload.

**Selecting and big graphs** (F6 tuning)
- [ ] **25.12** In Graph, click a few cards in turn: each lights up its relations, and **no card moves**.
- [ ] **25.13** In a world where the graph would draw a great deal (the mentions layer in a big world, for example), the graph asks first: "This graph has N cards and M lines to draw. Drawing that many may freeze this tab for several seconds, and moving around the graph afterwards will be slow. Narrow it with a filter or a group, or Show anyway." **Filter…** and **Group…** open the toolbar's menus; choosing a group draws only that group, and the summary says so. **Cancel** goes back to the graph as it was (or to the Outline when there's nothing to go back to). Smaller graphs never ask, however many cards they have.
- [ ] **25.14** ⌨ **Show anyway**: a progress bar shows while the cards are laid out, the page stays responsive, and **Cancel** stops it with nothing changed (it asks again). Let it finish: the graph is drawn (this may take several seconds, as it said). Then widen a filter, turn on the tray or the mentions layer, or choose a bigger group: it asks again, with the new size. Narrow it until it's small: it draws without asking, and growing it again asks again.

## 26. Opening a card name with a click

Use the world from section 24: a card whose text names other cards, one name shared by two cards, a place card with a long-text property naming a card, and a dictionary word whose example names a card. Leave both world-menu switches on (they are by default).

- [ ] **26.1** Point at a marked card name in a section: the pointer becomes a hand. Move off it (or onto a dictionary word): it's the text cursor again.
- [ ] **26.2** Rest on the name: the preview ends with "Click to open · Alt+click to place the cursor".
- [ ] **26.3** Click the name once: after a moment (about a third of a second) the card opens in the same pane, and a screen reader hears "Opened <title>".
- [ ] **26.4** With that card already open in another pane, click its name again in the first card: the other pane comes forward; no second copy opens.
- [ ] **26.5** Ctrl+click (Cmd+click on a Mac) and Ctrl+Enter inside a name still open the card beside.
- [ ] **26.6** Click a name two cards share: a menu asks which one. Escape closes it and nothing opens.
- [ ] **26.7** Double-click a name: the word is selected and nothing opens. Triple-click: the line is selected and nothing opens.
- [ ] **26.8** Drag to select text, starting inside a name, and again across one: the text is selected and nothing opens.
- [ ] **26.9** Alt+click inside a name: the cursor goes there and nothing opens. A click on plain text, on a dictionary word, or in the empty space after a line's last name only places the cursor.
- [ ] **26.10** Type a few words, then click a name straight away: the card opens, and going back shows what you typed (it was saved).
- [ ] **26.11** The same works in a long-text property and in a dictionary word's example or section.
- [ ] **26.12** ⌨ World menu → **Open card names with a click** (under "Mark card names in writing"): turn it off. A click on a name now only places the cursor, the pointer stays the text cursor, the hint reads "Ctrl+click to open beside", and Ctrl+click still opens beside. Reload: it stays off. Turn "Mark card names in writing" off: the new switch is greyed out. Turn both back on.

## 27. Story plans: the document (S1)

Use a world with at least three cards. This section checks the document kind; section 28 the planner.

- [ ] **27.1** The sidebar has a **Plans** group ("No plans yet." when empty), and the quick-create row ends with a **New story plan** button (a board icon of three columns).
- [ ] **27.2** ⌨ New story plan: a name dialog opens with the name field focused. Save: the plan opens in a tab, says "No chapters yet.", and is listed under Plans.
- [ ] **27.3** Make a second plan: several plans per world are fine.
- [ ] **27.4** Reload: the plan's tab comes back.
- [ ] **27.5** Pane ⋯ menu: **Rename…** (also F2 in the sidebar), **Duplicate story plan** (opens "Copy of …" beside), **Move to folder…** (it then shows in that folder under Plans), **Delete story plan…** (asks first and says the cards it names stay). With a second window open on the same world, its sidebar and tabs follow each of these.
- [ ] **27.6** ⌨ Ctrl+K and type the plan's name: it's found and labelled "Story plan". Enter opens it.
- [ ] **27.7** Delete a card that a plan's scene names (as point of view, place or present): the scene no longer shows it, and nothing else in the plan changes.

## 28. Story plans: the planner (S2)

Use a world with a few cards (a character or two, a place), a dictionary word with "Detect in writing" on, and a calendar with at least one era.

**Board**
- [ ] **28.1** Open a new story plan: it says "No chapters yet." and **New scene** is greyed out. **New chapter** adds "Chapter 1", selects it, and puts the cursor in its title in the details panel on the right. Type a title: the column heading follows ("Chapter 1: …").
- [ ] **28.2** Click **Add scene** at the bottom of the column: scene 1.1 appears with the cursor in its title. Its status is the plan's first one (Idea).
- [ ] **28.3** In the details panel set the **Status**. For **Point of view** and **Place**, type part of a card's name (any case, accents ignored, aliases too): a list offers matching cards with their type; ↓ and Enter pick one. **Cards present** takes several; each chosen card is a chip with a remove ×.
- [ ] **28.4** Give the scene a **Start** and an **End** before it: "The end comes before the start." shows under End and nothing is saved. Fix it: the dates save and show on the card.
- [ ] **28.5** Type a note naming a card and a dictionary word: both are marked as in a card's text, the preview shows on hover, and a click on the card's name opens it (F7).
- [ ] **28.6** The scene's card shows its number and title, the status as an outlined pill, "POV" then the card, a pin then the place, up to four small marks for cards present (then "+n"), and its dates. Nothing is told apart by colour alone.
- [ ] **28.7** Drag a scene to another place in its chapter, and to another chapter: a line shows where it will land, and it moves there. Near the board's edge the board scrolls. Escape during a drag cancels it.
- [ ] **28.8** ⌨ The board is one Tab stop. ↑ ↓ move within a chapter (heading, scenes, Add scene), ← → to the next chapter at the same height, Home and End to a chapter's ends. **Alt+↑ / Alt+↓** move the focused scene (past a chapter's end into the next one), **Alt+← / Alt+→** move it to the neighbouring chapter, and on a heading move the chapter. Each move is announced and focus stays on what moved.
- [ ] **28.9** ⌨ **Shift+F10** (or the Menu key, or the ⋯ button) opens a scene's actions: Edit details, Move up, Move down, **Move to…** (a chapter; the scene goes to its end), Duplicate scene, Delete scene…. On a heading: Edit details, Add scene, Move chapter earlier or later, Delete chapter….
- [ ] **28.10** **Duplicate scene** puts a copy just after it, selected. **Delete** (the key or the menu) asks first, with Cancel focused; deleting a chapter says how many scenes go with it. The cards they name stay.
- [ ] **28.11** **Status** (the filter button): untick a status, and its scenes leave the board; the summary says how many are hidden, and the menu stays open for more. "Other statuses" covers statuses no longer in the list. **Show all** brings them back. The filter is remembered with the plan.
- [ ] **28.12** **Statuses…**: rename one, remove one, reorder, add one, and Save. Scenes with the renamed status show the new name. Scenes with the removed one keep it, shown "· other" in a dashed pill, until you choose another.

**Outline**
- [ ] **28.13** **Outline** lists every chapter and scene in telling order, with the same chips. It's one Tab stop: ↑ ↓ Home End move, Enter edits, Alt+↑ ↓ move a scene, Alt+↑ ↓ on a chapter moves the chapter, Delete deletes.
- [ ] **28.14** **Story time** lists dated scenes by date (telling order breaks ties), then "Undated". Alt+arrows there say to switch back to Telling order. The view and the order are remembered with the plan.

**Elsewhere**
- [ ] **28.15** ⌨ Ctrl+K and type a word from a scene's note: the scene is found ("Scenes" chip), labelled with the plan and its number. Enter opens the plan with the scene selected. The same works for a chapter's note.
- [ ] **28.16** Open a card named in a scene's note: its **Mentioned in** lists "<plan> · 1.1 <title>", and a click opens the plan at that scene.
- [ ] **28.17** With the plan open in a second window, edit a scene's title and move a scene: the other window follows.
- [ ] **28.18** Reload: the plan reopens in the same view with the same scene selected.
- [ ] **28.19** Make the pane narrow (under about 760 px): the details panel moves under the board, and the page doesn't scroll sideways.

## 29. Where a card appears (S3)

Use a plan with three or more chapters, where one card is the point of view in one scene, present in another and the place of a third, a second card that skips a chapter between two appearances, and a card that appears nowhere. Give some scenes dates.

**On a card**
- [ ] **29.1** Open the first card: below "Mentioned in", **Appears in** lists each plan it's in, with "n scenes in m of k chapters", **First** and **Last** (in telling order) and, when scenes are dated, the first and last in story time with their dates and how many of its scenes are undated.
- [ ] **29.2** The strip has one cell per chapter: a filled square for POV, an outlined square for present, a hatched square for the setting, a faint box for absent. A key above says which is which. Hover a cell: it names the chapter, the roles and the scene count.
- [ ] **29.3** ⌨ The strip is one Tab stop: ← → Home End move along it, Enter opens the plan at the card's first scene in that chapter (or at the chapter, if it isn't there).
- [ ] **29.4** **Scenes (n)** lists them grouped by chapter, with their roles. A click opens the plan with that scene selected in the same pane; Ctrl+click opens it beside. Lists over 12 start folded.
- [ ] **29.5** The card that appears nowhere has no "Appears in". Name it in a scene: the section appears without reloading.

**The plan's Matrix**
- [ ] **29.6** Switch the plan to **Matrix**: a row per card that appears, a column per chapter, the same marks. Rows are in order of first appearance; the count says how many cards appear.
- [ ] **29.7** ⌨ The grid is one Tab stop: arrows move cell to cell (scrolling as needed), Home and End go to a row's ends (with Ctrl, to the corners), Page Up and Page Down go a screen at a time. Each cell is read as its chapter, roles and scene count.
- [ ] **29.8** Enter (or a click) on a cell lists its scenes under the grid; a scene there selects it in the details panel. On an empty cell it says the card isn't there, and whether that's between its first and last chapters. Enter on a card's name opens the card beside.
- [ ] **29.9** **Highlight gaps**: chapters a card misses between its first and last get a bar across their box, and say "a gap".
- [ ] **29.10** Narrow the rows by **Card type**, **Tag** and **Saved filter**, and sort by **First appearance**, **Most scenes** or **Title**. The count says "n of m cards that appear". The choices are saved with the plan. Delete the saved filter chosen: it's ignored, and the count line says so.
- [ ] **29.11** With a large plan (a few hundred cards, a hundred chapters), scrolling the grid both ways and moving with the arrow keys stays smooth.

**Saved filters**
- [ ] **29.12** In a saved filter, **Story plans**: "Appears in no scene" lists the cards in no plan; "Appears in <plan>" the cards in that plan. Deleting that plan flags the condition as ignored.

## 30. Timelines: places and scenes (S4)

Use a timeline with a few entries, a place card, and a story plan with some dated scenes (one a span), one approximate and one undated.

**Places**
- [ ] **30.1** A timeline made before this update looks exactly as it did, at any pane width. The toolbar gains one button, **Overlays**, only where it fits on the rows the toolbar already had; otherwise it's left out and the pane's ⋯ menu has **Scenes and overlays…** (31.13).
- [ ] **30.2** ⌨ **Add entry**: the dialog has a **Place** field. Type part of a card's name, pick it with ↓ and Enter; save. Reopen the entry: the place shows as a chip with a remove ×; remove it and save.
- [ ] **30.3** Give an entry a place: on the axis, its spoken name (and tooltip) says "at <place>"; in the List, the row reads "· at <place>" with the place as a link.
- [ ] **30.4** Open the place's card: **On timelines** lists the entry with "happens here". Delete the place card: the entry stays, without a place.

**Scenes**
- [ ] **30.5** ⌨ **Overlays** (toolbar), or ⋯ → **Scenes and overlays…**, starts with **Scenes**: the world's story plans; tick one. Under the entries, a lane named "Scenes · <plan>" shows its dated scenes as outlined pills with a dot ("3.2 Title"); a span is as wide as its dates; an approximate one is hatched. The choice is saved with the timeline.
- [ ] **30.6** Scenes can't be dragged. A click (or Enter, when one has focus) opens the plan beside, with the scene selected; Ctrl+click opens it in this pane.
- [ ] **30.7** ⌨ The arrow keys step through entries, card dates and scenes together, in time order. Each scene is read as "3.2 Title, <date>, a scene in <plan>".
- [ ] **30.8** Scenes without a date are under **Undated scenes (n)** below the axis, folded; each opens the plan there. The summary counts the scenes shown and the undated ones.
- [ ] **30.9** Change a scene's date in the planner: the timeline follows. Tick a second plan: it gets its own lane.
- [ ] **30.10** **Focus** on a card: only scenes naming a card in reach stay. **Order only**: no scenes are drawn (the List says they show only on timelines ordered by date).
- [ ] **30.11** **List**: scenes are rows among the entries by date, with "Scene in <plan>"; undated scenes are folded at the end.
- [ ] **30.12** Delete a plan the timeline shows: its lane goes, and the **Scenes** part of the Overlays menu offers "A deleted plan" (ticked) to untick.

## 31. Timeline overlays (S5)

Use a calendar with months, a card type with two World date properties (say Born and Died), two or three such cards with dates, two place cards, a story plan whose dated scenes name those cards (point of view or present) at places, and a timeline with entries about them at places. Tick the plan under **Scenes** in the **Overlays** menu.

**Choosing**
- [ ] **31.1** A timeline that never used overlays looks as before (only the toolbar has an **Overlays** button, where it fits).
- [ ] **31.2** ⌨ **Overlays** → **Choose cards to follow…**: add up to 8 cards. For each, **Birth** and **Death** list its World date properties, guessed from their names (Born, Died); change them if needed. A 9th card is refused. Save. Until a card is followed the other switches are greyed out.

**Ages and places**
- [ ] **31.3** **Ages**: under the entries, each followed card has a row with its name and a lifespan bar (outlined; a bar that runs to the edge when there's no death), with age ticks that space out as you zoom.
- [ ] **31.4** **Locations**: the card's row shows bands of where it is, each named after the place with its type's icon and tone; two places side by side differ in strength as well as name. Places come only from entries about the card with a place and dated scenes where it's the point of view or present and that have a place.
- [ ] **31.5** **Assume a card stays where it was last known** (off by default): the gaps after a known place fill with hatched bands labelled "assumed: <place>", never on top of a known band. Off again: they go.

**The date cursor**
- [ ] **31.6** ⌨ **Date cursor**: a line with a handle on the axis. Tab to the handle: ← → move it by the zoom's unit (year, month or day), Shift+← → by ten, Home and End to the ends. Drag the handle with the mouse too.
- [ ] **31.7** The readout under the summary reads like "At 5 Thaw 345 SA: Kira, 23, in Varn (scene 1.1) · Doran, not yet born", and a screen reader hears it once the cursor stops. Dates known only to the year give "c." ages; after a death, "died aged 60"; a card without a birth date, "age unknown"; two places at once say so; an assumed place says "(assumed)".
- [ ] **31.8** **List** layout: a **Read the cards at** date gives the same readout.

**Checks**
- [ ] **31.9** **Checks**: a panel under the timeline lists, in plain words, a card **in two places** (two places that overlap in time; one stay ending the day the next begins doesn't count), and **before birth** / **after death** (a dated scene or entry with the card present outside its life). Each says "definite" or "possible" (possible when a date is less precise than days, or approximate) and has markers on the axis: a filled diamond for definite, an outlined one for possible.
- [ ] **31.10** Each flag's items open: a scene opens its plan at the scene, an entry its dialog.
- [ ] **31.11** **Not a conflict** moves a flag to **Dismissed (n)**; **Restore** brings it back. Delete the entry or scene a dismissed flag names, or the card: the dismissal goes.
- [ ] **31.12** Delete a followed card: it's no longer followed.

**The toolbar in a narrow pane**
- [ ] **31.13** Split the window until a timeline's pane is narrow. The toolbar keeps the rows it had before this update: the **Overlays** button disappears rather than starting a new row, and ⋯ (the pane's menu) → **Scenes and overlays…** opens the same menu. Widen the pane: the button comes back. While overlays or scenes are on, the button is marked like an active filter.

## 32. Data and backups (B1)
Do these on a scratch copy of your data first (a copy of `data/worlds` served with `WORLDBUILDER_DATA`), never on the only copy.

**The dialog**
- [ ] **32.1** ⌨ The world menu → **Data and backups…** opens a dialog with focus on **Back up now**. It covers every world, not only the one open.
- [ ] **32.2** The list shows each backup: when it was made, its kind (Automatic, Manual, Before a restore, Before a migration), its label, its size, each world with its cards, documents and words, and its status.
- [ ] **32.3** The folder copies made before earlier migrations (`data/backups/worlds-…`) are listed as **Before a migration · Folder copy, read-only**, with their worlds counted and no buttons.

**Backing up**
- [ ] **32.4** ⌨ Type a label and press Enter (or **Back up now**). A progress bar shows while it works, and the dialog says "Backup made and verified: <date>." The new backup is on top with your label, and a file `backup-<date>-<time>-manual.zip` is in `data/backups/`.
- [ ] **32.5** While a backup runs, keep working in the world (edit a card, move a scene): nothing waits on it.
- [ ] **32.6** **Download** saves the zip. Open it with Windows' zip viewer: a `manifest.json` and a `worlds` folder holding each world's files. No `.tmp` files.

**Checking**
- [ ] **32.7** **Verify** on any backup says "Every file in it matches", and the row says when it was checked.
- [ ] **32.8** (Scratch copy only.) Change one byte inside a backup's zip with another program, then **Verify** it: the row says it's damaged and names the file.

**Deleting**
- [ ] **32.9** Only manual backups have **Delete**. It asks first, naming the date and label, with Cancel focused; your worlds aren't touched.

**Automatic backups**
- [ ] **32.10** Start the app: within a few seconds a `…-automatic.zip` appears, and the app is usable at once. The dialog shows "Last automatic backup: <time>".
- [ ] **32.11** Restart without changing anything: no new automatic backup ("Nothing changed since the last automatic backup"). Change a card and restart: a new one.

**A second copy**
- [ ] **32.12** ⌨ **Choose a folder…**: a folder that doesn't exist, or one inside the worlds folder, is refused with the reason under the field. A folder outside OneDrive is accepted, and each new backup is also copied there.
- [ ] **32.13** Rename or remove that folder, then back up: the backup is still made and verified, and the dialog warns that the copy failed. **Stop copying** clears the setting.

## 33. Restore and recover (B2)
Try every step here on a scratch copy of your data (a copy of the `data` folder served with `WORLDBUILDER_DATA`) before trusting restore on the real one.

**Restoring a world**
- [ ] **33.1** ⌨ Data and backups → a backup's **Restore…**. Each world in it is listed with its counts, beside the world of the same id now (its counts and when it last changed). The world open in this window is ticked, and **As a new world** is chosen and focused.
- [ ] **33.2** **Restore…** as a new world: the dialog says "Restored as a new world, “<name> (restored <date>)”", names the safety backup taken first, and has **Open it**. The original world is exactly as it was.
- [ ] **33.3** Change a card, then **Restore…** choosing **Replace “<world>”**. The next step says what will be lost (the counts now, and when it last changed) and that the safety backup keeps it, and asks you to type the world's name. The button stays disabled until the name is typed exactly.
- [ ] **33.4** Replace: the world is the backup's copy; your change is gone from it. Open the safety backup (Browse…) and find the change there.
- [ ] **33.5** With the same world open in a second window: after the replace, both windows say "This world was restored from a backup" and offer **Reload now**.
- [ ] **33.6** A pre-migration folder copy (`worlds-…`) can be restored as a new world the same way.

**From a file**
- [ ] **33.7** **Download** a backup, then **Restore from a file…** and choose it: its worlds are offered as above. (This is how a world moves to another computer: restore it there as a new world.)
- [ ] **33.8** Choose a file that isn't a backup (any other zip, or a renamed text file): it's refused with the reason, and nothing changes.

**Recovering items**
- [ ] **33.9** ⌨ A backup's **Browse…**: search, Kind, Type and Order narrow and sort the list; ↑ ↓ Home End move; Enter shows a read-only preview.
- [ ] **33.10** **Restore as copy** brings it back as "Restored: <title>" with a new id, pictures included, and says references from other items aren't put back. **Open it** opens it.
- [ ] **33.11** Delete a card, then Browse…: it says "It's not in this world now" and offers **Restore with its original id**, which brings it back under its old id.
- [ ] **33.12** A word whose language is gone can't be recovered until the language is (it says so). A language recovered as a copy comes with its words and files.

## 34. Trash and Undo (B3)
Try these on a scratch copy of your data first. Nothing here deletes for good, except **Delete for good** and **Empty trash** (each asks first) and the purge after 60 days.

**Deleting, and Undo**
- [ ] **34.1** ⌨ Delete a card that other cards link to, that a scene has as its point of view, and that sits on a canvas and a timeline. The confirmation says it goes to the trash for 60 days with those links. A toast says "Moved “<title>” to the trash. Alt+Z undoes it." with **Undo**, and it's announced.
- [ ] **34.2** Within about 10 s, press **Alt+Z** (anywhere): the card is back and reopened, and each link, the scene's point of view, the canvas spot and the timeline entry's card are back too. Ctrl+Z inside an editor still undoes typing only.
- [ ] **34.3** Delete it again and wait more than 10 s: the toast has gone, and Alt+Z does nothing. It's still in **Trash…**.
- [ ] **34.4** The same for a story plan, a timeline, a canvas, a relation tree, a saved filter, a language (with its words, font and icon) and a word. A word comes back selected in its language.
- [ ] **34.5** Move a card or document to a folder (menu or drag in the sidebar): the toast offers **Undo**, and Alt+Z puts it back where it was.
- [ ] **34.6** The tag manager says its changes don't go to the trash, and are undone there, straight after.

**The Trash view** (world menu → **Trash…**)
- [ ] **34.7** ⌨ Each deleted item: kind, title, when it was deleted, when it'll be removed for good, **Restore** and **Delete for good…**. Focus starts on the first Restore.
- [ ] **34.8** Delete a card, then edit another card's link to something else, or give a scene a different point of view, before restoring. **Restore** puts back only what's still missing and names what it left as it is ("it now has another point of view, so it was left as it is").
- [ ] **34.9** **Delete for good…** and **Empty trash…** each ask first, with Cancel focused, and say it can't be restored after.
- [ ] **34.10** Nothing in the trash shows anywhere else: not in the sidebar, search, the card picker, mentions, filters, the graph, or a new backup.

**Worlds**
- [ ] **34.11** Delete a world (World settings → Delete world): the next page offers **Undo** (Alt+Z) for about 15 s. Later, another world's **Trash…** lists it under **Deleted worlds**, with Restore.
- [ ] **34.12** Delete your only world: the start page offers its Undo, and **Deleted worlds…** there lists it, with Restore opening it again.

## 35. Version history (B4)
Try these on a scratch copy of your data first.

**Versions being kept**
- [ ] **35.1** Edit a card for a while. Its **Version history…** (the card's ⋯ menu) lists **Now** and the earlier versions: about one every 5 minutes of editing, plus one each time something was removed (a section deleted, a property cleared, a long passage cut).
- [ ] **35.2** Restart the app, then make one small edit: the version before it is kept too (the first save after starting).
- [ ] **35.3** Changing a tag in the tag manager, or deleting a card that others link to, keeps a version of every card it changes first.

**The dialog** ⌨
- [ ] **35.4** ↑ ↓ Home End move through the list; each row has its time and a one-line summary ("Title changed, 1 section changed.").
- [ ] **35.5** **Changes from now**: removed words struck through, added ones underlined, the other changes in a table (this version | now). ← → on the tabs switch to **Preview**.
- [ ] **35.6** **Preview** is read-only and still marks card names and dictionary words (hover or Ctrl+. for their tooltips).
- [ ] **35.7** **Copy** beside a text, and **Copy all its text**, put the old text on the clipboard; selecting text in the preview and Ctrl+C works too.

**Restoring**
- [ ] **35.8** Type in the card, then at once open Version history and **Restore this version…**: it asks first, and says what's there now is kept as a version. After it, the open card shows the restored text in place, and the newest version in the list holds what you'd just typed.
- [ ] **35.9** Restoring that newest version undoes the restore.
- [ ] **35.10** With the same card open in a second window, restore in one: the other updates like any save from elsewhere.
- [ ] **35.11** A plan, a timeline, a canvas, a tree, a saved filter and a language (its settings) each have **Version history…** in their ⋯ menu; a word has the button under its entry; **World settings** has one for card types, relation types, the calendar, folders and style.
- [ ] **35.12** Restoring world settings from before a card type or folder was added keeps that type or folder if anything uses it, and says so.

**Where history goes**
- [ ] **35.13** Back up, then restore that backup as a new world: its items' histories come with it.
- [ ] **35.14** An item deleted for good from the trash loses its history; one still in the trash keeps it.

## 36. Export and print (B5)
Exporting and printing only read; nothing in the app changes.

**Export as Markdown**
- [ ] **36.1** ⌨ World menu → **Export as Markdown…** (or Data and backups → Export as Markdown…): the open world is ticked, **Include cards hidden from readers** is ticked, and **Export (.zip)** has focus. Exporting downloads a zip and says so.
- [ ] **36.2** Unzip it somewhere with a short path. A folder for the world holds `README.md` (a link to every file), `Reference.md` (calendar, card types, relation types), `Cards/`, `Plans/`, `Timelines/`, `Dictionaries/` (each sorted into your folders) and `images/`.
- [ ] **36.3** Open the folder in a Markdown reader (VS Code's preview, Obsidian, or GitHub). A card shows its properties as a table, its sections in order, its pictures, **Links**, **Linked from** and **Appears in**; clicking a link opens the other card, the plan at that scene, or the timeline entry.
- [ ] **36.4** A plan reads as an outline (chapters, scenes with status, dates, point of view, place, cards present, notes); a timeline as a dated table, with undated entries after it; a dictionary as its words in order, with senses, examples and links.
- [ ] **36.5** Untick **Include cards hidden from readers** and export again: hidden cards are gone, with every link, property, scene and entry naming them. Text you wrote that mentions them is unchanged.
- [ ] **36.6** A card with a very long title, a name like "CON" or one with `:` or `?`: the files still unzip on Windows and their links work.

**One item**
- [ ] **36.7** A card's, a plan's or a language's ⋯ menu → **Export as Markdown** downloads one `.md`. Other items are named in plain text (no links), and pictures are named but not included.
- [ ] **36.8** Type in a card and export it straight away: the typing is in the file.

**Printing**
- [ ] **36.9** **Print…** on a card, a plan (its outline), a timeline (as a list) and a language (**Print the dictionary…**) opens the browser's print dialog. The preview is ink on white in the world's own fonts, with no marks or tooltips; headings stay with what follows; table headings repeat on each page.
- [ ] **36.10** **Save as PDF** from that dialog gives a readable PDF.

## 37. The manuscript (M1–M5)
A chapter's written text, in its own page. Use a throwaway world and type only filler (the steps never need real writing).

**Writing and saving**
- [ ] **37.1** ⌨ In a plan, a chapter's ⋯ menu (or its details panel) → **Write** opens its writing page in a pane, with the chapter's title, the plan above it, and Previous and Next.
- [ ] **37.2** Type: the footer says "Not saved yet", then "Saved HH:MM" a second after you stop. Ctrl+S saves at once and says so.
- [ ] **37.3** Ctrl+B adds no bold; Enter and Shift+Enter each start a new line; pasting from a web page pastes plain text, and one Ctrl+Z takes the whole paste back.
- [ ] **37.4** Type Spanish with a dead key and ¿ ¡ ñ: every character comes out as typed.
- [ ] **37.5** Stop the app (Ctrl+C in its window) and keep typing: the footer says "Not saved, retrying…" and the text stays. Start the app again: it saves, and says "Saved …".
- [ ] **37.6** Stop the app, type a few words, close the tab, start the app, open the chapter: it offers the text kept on this computer, with its word count; **Recover it** saves it.
- [ ] **37.7** Open the same chapter in two windows and type in both: the second save shows "changed in another window" with **Keep mine**, **Use theirs** and **Compare…**; both texts are in Version history, labelled.
- [ ] **37.8** **Display**: text size, line width and spacing change and are kept after a reload. **Focus** hides the sidebar and the side panel; again, shows them.
- [ ] **37.9** **Language** → Spanish: the browser's spellcheck uses Spanish. **Word target…** 10: the footer shows the count against it and a bar; past it, "Target reached".
- [ ] **37.10** ⌨ Ctrl+F finds in the chapter, Enter goes to the next, **Replace all…** asks with the count, keeps the chapter in Version history, and one Undo puts it back.
- [ ] **37.11** **Read** shows the text formatted: headings, bold, italic, quotes, lists, and a line of `---` as a scene break.

**Links and marks**
- [ ] **37.12** A card's name typed as spelled on the card is underlined; the same word in lower case isn't. Hovering it shows the card's preview; a click opens it.
- [ ] **37.13** ⌨ Type `[[`: a list of cards, this plan's chapters and tags appears; keep typing to filter it; Enter inserts the link. Nothing adds `]]` on its own.
- [ ] **37.14** A link to something that doesn't exist has a dashed underline and its tooltip says **Missing target**; one to a name two cards share has a double underline and says **Ambiguous**. The side panel's **Links** lists both first, in words; choosing a card for the ambiguous one fixes it (one Ctrl+Z puts it back).

**Backlinks and search**
- [ ] **37.15** A card named in chapters shows **Written in chapters** (apart from **Appears in**), with snippets; a snippet opens the chapter at that place, outlined for a moment.
- [ ] **37.16** In the chapter, the side panel's **Mentions here** lists the cards by count, Linked and By name; Next and Previous select each use in the text.
- [ ] **37.17** Link to this chapter from another chapter of the plan: **Linked from** lists it; its row opens that chapter at the link.
- [ ] **37.18** ⌨ Ctrl+K and a word from the chapter's text: a **Chapters** result with a snippet; Enter opens the chapter at the word.

**Renaming and deleting**
- [ ] **37.19** Rename a card that chapters link to: nothing in the text changes, and a message offers **Update links**. Choosing it asks with the count; afterwards the links reach the new name and still read as before; Undo puts every chapter back.
- [ ] **37.20** Rename a chapter that another chapter links to: the same offer, for that plan.
- [ ] **37.21** Delete a chapter that has text: the question gives its word count and says the text goes to the trash; **Undo** brings back the chapter, its scenes and its text. Delete one without text: it's gone as before.
- [ ] **37.22** Delete a plan with written chapters: the question says how many words go with it; Trash… restores the plan with its text.
- [ ] **37.23** Duplicate a plan with written chapters: it asks whether the copy takes the text (the plan only by default).
- [ ] **37.24** Restore an older version of a plan from before a chapter was added: that chapter's text is listed in Trash… under **Chapter text without a chapter**, never deleted; **Attach to a chapter…** gives it a new chapter, **Export** saves it as a file.

**The planner and compiling**
- [ ] **37.25** The outline's and the board's chapter headings show the words written (and the target, when set); the plan's summary shows the total.
- [ ] **37.26** The Matrix shows a bar under a cell where the chapter's text names the card; a card only written there gets a row; each cell says "planned and written", "planned only" or "written only". **Written** turns it off.
- [ ] **37.27** ⌨ A plan's ⋯ menu → **Compile manuscript…**: it says how many chapters have text; **Export (.md)** downloads one file with the chapters in order, their titles, `* * *` for scene breaks and links written as words.
- [ ] **37.28** **Print…** there: each chapter starts on a new page; scene breaks are centred. Untick **Chapter titles** or change the scene-break marker: the file and the print follow.
- [ ] **37.29** **Export as Markdown…** (the world zip) holds `Manuscripts/` with each plan's compiled text, listed in README.md.

## 38. A card's images (P1)
A card's images, under its sections. Use a throwaway world and throwaway pictures.

**Adding and captions**
- [ ] **38.1** ⌨ A card with no images shows only **Add images** under its sections. Choose several files: each appears, in order, and the first becomes the main image if the card has none. Dropping files on the gallery adds them too.
- [ ] **38.2** Choose a file that isn't a picture: it's named in a message, and the others are still added.
- [ ] **38.3** ⌨ Type in a caption: it saves by itself, and **Enter** saves at once without adding a line. Reload: it's there.
- [ ] **38.4** Paste more than 300 characters into a caption: a message says how many, the text stays in the field, and nothing is saved. Shorten it: the message goes and it saves.

**Moving, and the main image**
- [ ] **38.5** ⌨ **By hand, in a normal Edge window (automated checks can't press the browser's own Back):** go to the app from another page, Tab to a tile and press **Alt+Left** and **Alt+Right**: the image moves, its position is announced, and the browser does **not** go Back, even with the first image at the start of the list.
- [ ] **38.6** ⌨ Press **Alt+Left** with the cursor in a caption or in a section's text: no image moves, and the browser treats it as its usual Back (a question about leaving may appear; stay on the page).
- [ ] **38.7** Drag a tile to another place: a marker shows where it lands, and it stays there after a reload. **Escape** during a drag cancels it.
- [ ] **38.8** ⌨ A tile's **⋯** (or Shift+F10 on the tile): **Set as main image**; the picture at the top of the card and in the sidebar follows. **Move earlier** and **Move later** are off at the ends.

**The larger view**
- [ ] **38.9** ⌨ **Enter** on a tile opens the image larger, with "Image 2 of 5" and its caption. **Left** and **Right** go through them, **Escape** closes, and focus is on the tile last shown.

**Deleting, the trash and history**
- [ ] **38.10** ⌨ **Delete** on a tile (or the **⋯** menu): it's gone at once, with a toast offering Undo; **Alt+Z** or **Undo** brings it back at its place with its caption, as the main image if it was.
- [ ] **38.11** Delete one again, and open **Trash…**: "Image from “the card”", with the date it's removed for good, the same as everything else. **Restore** puts it back.
- [ ] **38.12** Delete a card that has an image in the trash, then restore that image: it says to restore the card first. Do that, and the image restores.
- [ ] **38.13** **Version history:** change a caption, change the order, delete an image. Choose an earlier version: **Changes** lists them. **Restore this version**: the caption, order and main image come back, and the deleted image with them. An image added since stays.
- [ ] **38.14** Delete an image, **Delete for good…** in Trash…, then restore a version that had it: the note names it.

**Export and print**
- [ ] **38.15** **Export as Markdown…:** each caption is a line of text under its picture, and the pictures are in the gallery's order, the main image first. Untick **Include cards hidden from readers**: a hidden card's images and captions are left out with it.
- [ ] **38.16** **Print…** on a card with images: each one with its caption under it, none split across pages. A card without images prints as before.
- [ ] **38.17** Check the gallery, the larger view and the **⋯** menu in all four styles.

## 39. Notes on a canvas (P2)
Free text on a canvas. Use a throwaway world and type only filler.

**Writing**
- [ ] **39.1** ⌨ On a canvas, **Add note** (or **N** with a card focused) opens a note in the middle of the view. Press **Escape** with nothing typed: nothing is left behind.
- [ ] **39.2** ⌨ Type a few lines: they save by themselves, and **Enter** starts a new line. **Escape** finishes; focus is on the note. Reload: it's there.
- [ ] **39.3** ⌨ **Enter** on a note, or a double-click, edits it. Click elsewhere: it saves and finishes.
- [ ] **39.4** Paste more than 5,000 characters: a message says how many, the text stays, nothing is saved, and the note stays open until it's shortened.

**Clearing and deleting**
- [ ] **39.5** ⌨ Edit a note, select all its text and delete it, then finish: the note **stays where it was**, saying "Empty note", and the toast offers Undo. **Alt+Z** or **Undo** brings the words back.
- [ ] **39.6** Reload with an empty note on the canvas: it's still there. Write in it again, or delete it.
- [ ] **39.7** ⌨ **Delete** on a note: it's gone, with Undo (or Alt+Z), which brings it back in place. **Version history** also has it.

**On the board**
- [ ] **39.8** ⌨ Arrows step between cards and notes; **Shift+arrows** nudge a note; **Space** selects. Dragging moves a note, alone or with others selected.
- [ ] **39.9** A note holding a very long text shows its start; editing shows all of it.
- [ ] **39.10** Cards on the canvas work as before: Add cards…, relation lines, Enter opens one, and the summary counts both ("3 cards, 2 notes").

**Reaching a note**
- [ ] **39.11** Write a card's name in a note: it's marked. Click it: the card opens. **Ctrl+Enter** on the name while editing opens it beside.
- [ ] **39.12** On that card, **Mentioned in** lists the note; its button opens the canvas at the note, selected.
- [ ] **39.13** **Ctrl+K:** a word from a note finds it ("Note on the canvas “…”"), under **Notes** too; **Enter** goes there. An emptied note isn't found.

**Export and safety**
- [ ] **39.14** **Export as Markdown…:** a canvas **with notes** has a file under `Canvases/`, its notes as typed, top to bottom then left to right, and its cards listed. A canvas **without notes isn't exported**, and README.md says so.
- [ ] **39.15** Untick **Include cards hidden from readers:** a hidden card isn't listed on the canvas's file; a note's text stays as typed, even if it names that card.
- [ ] **39.16** Delete a canvas with notes, then restore it from **Trash…**: the notes are back. Delete a card on it: the notes stay.
- [ ] **39.17** Check a note, an empty note and the editor (with the message showing) in all four styles.

## 40. Card names in headings and one-line properties (P3)
Names and aliases in short fields. Use a throwaway world.

- [ ] **40.1** Give a card an alias. In another card, type that alias in a **section heading**, in a **one-line text property** and in a **custom property's value**: each is underlined as you finish the word (any case, whole words).
- [ ] **40.2** Rest the pointer on one: the preview shows the card, and its hint says "Ctrl+click to open beside". The pointer stays a text cursor there.
- [ ] **40.3** A **plain click** on it opens nothing: the cursor goes there, ready to edit. Do it in a property whose whole value is the name.
- [ ] **40.4** ⌨ **Ctrl+click**, or the cursor in the name and **Ctrl+Enter**, opens the card beside. **Ctrl+.** shows the preview.
- [ ] **40.5** In a section's body nothing changed: a plain click on a name still opens the card.
- [ ] **40.6** A dictionary word with detection on isn't marked in those three places, and still is in section bodies and long-text properties.
- [ ] **40.7** A card's own name and aliases aren't marked in its own heading or properties.

## 41. Contrast (P4)
- [ ] **41.1** In each style, placeholder text is easy to read: **Search documents**, an empty section, an input in a dialog, and **Ctrl+K**. It's still fainter than typed text.
- [ ] **41.2** In Classic, Ember Tide and Mirage Dusk, input borders stand out at rest, in a dialog and on a pane. In Ember Tide and Mirage Dusk, cards on a canvas have a clear outline.
- [ ] **41.3** Disabled buttons and menu items still look disabled next to enabled ones.
- [ ] **41.4** Dialog and menu frames, chips and scrollbars don't look too heavy, Classic especially.

## 42. Formatting while writing: bold, italic, underline (§18, P1)

Open a chapter in a scratch world. Nothing here needs real text.

**Only a real Spanish keyboard can check these (automation only simulates dead keys)**
- [ ] **42.1** In a line, press **Ctrl+B** on a selected word, then click inside the bold word. Type **´** then **a**, and **¨** then **u**. You get **á** and **ü**, once each, the word stays bold, and the caret doesn't jump.
- [ ] **42.2** Type a word, then ´ then a straight after a closing `**`. The accented letter lands after the marker, not bold, and the next letters follow it.
- [ ] **42.3** Type `**word*`, then the last `*` with your normal key (Shift and +). The word turns bold as the marker closes, with the caret just after it. Then press Ctrl+Z until the text is back to how it started: every press changes the text, and nothing is lost.
- [ ] **42.4** Press ´ on its own (the accent is waiting), then press **Ctrl+B** or click **B**: nothing is added. Press **a**: you get **á**.

**Only a real browser can check these (automation can't press the browser's own keys)**
- [ ] **42.5** With the caret in the text, press **Ctrl+U**. The word underlines, and no "view source" tab opens.
- [ ] **42.6** Press **Ctrl+B** and **Ctrl+I**. Each only adds markers: no favourites panel or anything else from the browser opens.
- [ ] **42.7** Right-click in the text and use the browser's **Undo** after pressing **Ctrl+B**. It takes back the markers in one go, like Ctrl+Z.

**How it looks**
- [ ] **42.8** In each of the four styles, the row under the toolbar is easy to read, **B**, **I** and **U** show a bar when the caret is in text with that formatting, and the markers look fainter than the words but can still be read.
- [ ] **42.9** Turn **Focus** on: the row is quieter, and comes back in full when you point at it or Tab to it. In **Read** it's gone.
- [ ] **42.10** Hover **B**, **I** and **U**: the tooltip gives the shortcut.

**The same text everywhere**
- [ ] **42.11** Write `**bold**`, `*italic*`, `_italic_` and `++underline++`. Reading mode shows all four formatted, with no markers. **Print…** in the planner's compile dialog shows the same. In the exported Markdown, bold and italic stay as typed and underline is `<u>…</u>`.
- [ ] **42.12** The word count doesn't count `---`, `***`, `#`, `>`, list bullets and numbers, but counts the words inside formatted text.

**Two limits you accepted (2026-11-05): not faults**
- [ ] **42.13** In `very **bold** word`, Find and Ctrl+K don't find the phrase `very bold word`. They do find `bold` on its own, and `**bold**` with its markers.
- [ ] **42.14** A card name split by a marker (`**First** Last` for a card called "First Last") isn't marked as that card. A whole name inside a marker (`**First Last**`) is.

## 43. Alignment and indentation (§18, P2)

Open a chapter in a scratch world. Nothing here needs real text.

**Only a real browser can check these (automation can't press the browser's own keys)**
- [ ] **43.1** With the caret in a line, press **Ctrl+E**. The line centres, and the address bar doesn't take the focus.
- [ ] **43.2** Press **Ctrl+M**. The line indents, and the tab doesn't mute (no muted icon on the tab).
- [ ] **43.3** Press **Ctrl+Shift+M**. The indent goes down a level, and no switch-user or guest window opens. If one does, tell me: decrease indent becomes a button only.

**A line that freezes the page was fixed here (§18, P2): please try these**
- [ ] **43.4** Make a line that is only `**word**`. Put the caret after the first star and press Backspace. The page stays responsive and the line turns plain. Ctrl+Z brings the bold back.
- [ ] **43.5** Do the same on a line that is only `::: center`, and on a line that is only `{center} ` (with nothing after it, then type some words: they aren't faded).

**Only a real Spanish keyboard can check this**
- [ ] **43.6** In a centred line and inside a passage, type ´ then a, and ¨ then u. You get **á** and **ü**, once each, and the line stays as it was.

**How it looks**
- [ ] **43.7** In each of the four styles, the row shows three groups, the icons say what they do, and the alignment in effect has a bar under it. **Decrease indent** looks disabled on a line with no indent.
- [ ] **43.8** A centred line's faded marker counts in the centring, so in Writing mode the line sits slightly off. In **Read** it's truly centred, with no marker. That's expected.
- [ ] **43.9** Make the window narrow: the row wraps, and no button is cut off.

**One line, several lines, a passage**
- [ ] **43.10** With the caret on a line, use each alignment button. Pressing the one already on goes back to left. The caret stays on the same letter, and one Ctrl+Z takes back each press.
- [ ] **43.11** Select across several lines and press **Centre**. `::: center` and `:::` appear around them, faded. Press **Justify** with the caret inside: the opening line changes. Press **Align left**: both fences go.
- [ ] **43.12** Select from a line above a passage into the middle of it, and press an alignment button. It becomes one passage over all of it.
- [ ] **43.13** Press Enter inside a passage: the new line is formatted like the rest. Press Enter on a `{center}` line: the new line is left-aligned.
- [ ] **43.14** Delete a character from a closing `:::`. The passage goes plain straight away. Ctrl+Z brings it back.

**The same text everywhere**
- [ ] **43.15** **Print…** in the planner's compile dialog shows the same alignment and indents as Reading mode.
- [ ] **43.16** In the exported Markdown, open it in a Markdown viewer you use: `**bold**` inside a centred line and inside a centred passage comes out bold.
- [ ] **43.17** Alignment on a list item or a quote shows in Reading mode and print, but not in the Markdown export: that line stays a plain `- ` or `> ` line. Expected.

**A marker's words aren't your words**
- [ ] **43.18** With a card called "Right": `{right} some text` isn't marked as that card and isn't counted under Mentions here. The word Right in the text itself is.
- [ ] **43.19** **Find** doesn't count the `right` in `{right}` or `::: right`, and **Replace all** leaves them alone. Searching for `{right}` itself does find it.

## 44. Blocks and page layout (§18, P3)

Open a chapter in a scratch world. Nothing here needs real text.

**Only you can judge these**
- [ ] **44.1** Print a chapter with a `{pagebreak}`, on paper or to PDF: the text after it starts a new page, and a `{pagebreak}` on the chapter's last line prints no blank page.
- [ ] **44.2** Print a chapter with a drop cap on, an in-world document and an epigraph. The drop cap sits well beside the paragraph, the document has its rule, the attribution is on the right.
- [ ] **44.3** A pixel-art picture as the scene-break ornament, at 2× or 3×, on screen and printed: it's sharp, not blurred.
- [ ] **44.4** A paragraph starting with a dash (`— Hola`) with the drop cap on: the browser enlarges the dash, not the H. Say if you'd rather it skipped to the first letter.
- [ ] **44.5** In each of the four styles, the epigraph, the document's surface and the faded lines look right, in Write and Read.

**Your choices to look at (Decided without Jose, §18)**
- [ ] **44.6** To use a picture as an ornament, it has to be attached to a card first, and that card shows in your lists. Is that acceptable, or do you want an upload of its own?
- [ ] **44.7** The ornament is set per story plan, not per world.

**One action, one Ctrl+Z, the caret where it was**
- [ ] **44.8** With a word selected, use **Block → Verse** from the keyboard: Tab to the row, arrow keys to **Block**, Enter, Enter. The fences appear, the selection is on the same word, the caret is back in the text.
- [ ] **44.9** **Scene break** with the caret in a line: `---` appears on the next line, the caret doesn't move. On an empty line: it appears above, and you go on typing below it.
- [ ] **44.10** Press ´ on its own, then click **Block**: no menu opens until the accent is finished.
- [ ] **44.11** Verse keeps two leading spaces, and a blank line, in Read, print and the exported Markdown.
- [ ] **44.12** An epigraph whose only line is `— ¿Quién?` is a quote, not an attribution. With a line of quote before it, it's the attribution.

**Ornament details**
- [ ] **44.13** Remove the picture chosen as the ornament: Read and print use the text marker, and both the ornament dialog and the compile dialog say it's gone.
- [ ] **44.14** The world export's Markdown shows the picture beside the text. A single **Export (.md)** uses the text marker, and the dialog says so.

## 45. Writing in a script (§18, P4)

Open a chapter in a scratch world that has a language with a built-in script, and one with an uploaded font.

**Only you can judge these**
- [ ] **45.1** Print a chapter with script spans, on paper or to PDF: the glyphs print, at a size that sits well in the line, for a built-in script and for an uploaded font.
- [ ] **45.2** A long span in Read wraps across lines, a word at a time, and nothing runs off the page.
- [ ] **45.3** With your Spanish keyboard: type ´ then a, and ¨ then u inside a span's letters. You get **á** and **ü**, the span stays a span, and the tooltip names any letter the script can't draw.

**How it behaves**
- [ ] **45.4** Select a word, **Script →** a language. The word is marked by a dotted underline on a soft surface, with `{{script:…|` and `}}` faded. Hover it, or press Ctrl+. inside it: the language's name, a glyph preview. One Ctrl+Z takes it off.
- [ ] **45.5** In **Read**, the glyphs. A word holding a letter the script can't draw stays in Latin letters, with a dotted underline, and hovering it names the letter. Digits and punctuation stay as typed.
- [ ] **45.6** Choose another language with the caret in the span: only the language changes. **Remove script** takes the markers off, the letters stay.
- [ ] **45.7** Select something holding a bold word or a link, then **Script →** a language: nothing changes, and it says why (a screen reader hears it). Formatting round a span works: Ctrl+B with the caret in it.
- [ ] **45.8** With no language that has a script, the menu says so, and **Remove script** is still there.
- [ ] **45.9** Type `}` inside a span's letters, or delete its last letter: it stops being a span and shows as plain text, in Write, Read, print and Markdown alike. Ctrl+Z brings it back. Expected, as with a fence that isn't closed.
- [ ] **45.10** A dictionary word inside a span isn't marked as a word. The span has its own mark.
- [ ] **45.11** Rename the language: spans follow, since they hold its id. Delete it: the letters show plain, and the tooltip says the language isn't here.
- [ ] **45.12** The exported Markdown shows the Latin letters, with "Written in …" as a tooltip where the viewer supports it.
- [ ] **45.13** A paragraph starting with a script span, with the drop cap on: the browser doesn't enlarge a drawn glyph. Expected.

## 46. Editor comfort (§18, P5)

Open a chapter in a scratch world. Nothing here needs real text.

**Font**
- [ ] **46.1** **Display → Font:** try each. The text in Write and Read changes; headings in Read keep the style's own heading font; print and export don't change. **The style's own** puts it back. The choice is remembered after a reload.
- [ ] **46.2** Each face beside its note: in IM Fell English, bold is thickened by the browser; in Barlow, italic is slanted; in Syncopate, bold doesn't show at all, as the menu says.

**Typewriter scrolling**
- [ ] **46.3** **Display → Typewriter scrolling**, then type in a long chapter: the line you're typing stays at the middle of the pane. Enter, arrows, Page Up and Page Down keep it there. Lines near the very top can't reach the middle.
- [ ] **46.4** Clicking somewhere, or dragging a selection, doesn't jump. Nor do Shift+arrows or Ctrl+A.
- [ ] **46.5** With the link list open (`[[`), the page doesn't move under it.

**Smart punctuation**
- [ ] **46.6** Write `"word"`, `it's`, `--`, `...` in a new chapter. Writing mode shows what you typed. **Read**, **Print…** and the exported Markdown show curly quotes, an em dash and an ellipsis.
- [ ] **46.7** Set the chapter's language to each of Spanish `es`, `es-ES` and `es-MX`: `“word”`, with `‘word’` inside, the same as English. German: `„word“`. Check `¿"Qué"?` and `"Espera--"` read right. No language turns quotes into `« »`, though ones you type yourself stay as typed.
- [ ] **46.8** **Display → Smart punctuation (this chapter):** off, and Read shows straight quotes again at once. Reopen: it's remembered for the chapter.
- [ ] **46.9** A chapter you wrote before this job has it off. A new one has it on. **A book mixing the two compiles mixed:** there's no switch for a whole book, so each chapter has to be set.
- [ ] **46.10** Open the chapter's file or Version history: the stored text still has the straight quotes.

## 47. Moving panes (§19, P1)

A scratch world with two or three cards. Nothing here needs real text.

**What Playwright can't press or see**
- [ ] **47.1** With two panes, press **Alt+Shift+Page Up** and **Alt+Shift+Page Down** with the real keyboard, in a card's text and on the sidebar. The pane moves, and Edge does nothing of its own: no tab switch, no menu bar, no favorites bar. Windows doesn't switch the keyboard layout (Alt+Shift alone does; with Page Up in between it shouldn't).
- [ ] **47.2** The same with your Spanish keyboard's **left Alt**. With AltGr nothing should happen (AltGr counts as Ctrl+Alt).
- [ ] **47.3** On a laptop keyboard without Page Up and Page Down keys: **Fn** with the arrow keys that carry them.
- [ ] **47.4** With a screen reader (Narrator or NVDA): move a pane from its ⋯ menu. It reads "Moved *name* to position *n* of *m*." The menu reads the shortcut as "Alt+Shift+Page Up".

**Dragging by hand**
- [ ] **47.5** Drag a pane by its title onto the other pane. The marker line is easy to see in all four styles, and the pane lands where it showed. Esc during the drag, or dropping back on the pane itself, changes nothing.
- [ ] **47.6** Type a sentence in a card, then drag *that* pane by its title somewhere else. The caret is back where you left it, and Ctrl+Z still undoes the sentence.
- [ ] **47.7** Ctrl+click a card name to open it beside a long chapter or card you're writing in: the page you were on doesn't jump to the top. Click back into it: Ctrl+Z still undoes what you typed. Then press Ctrl+K and Esc, and open a card from the sidebar: it replaces the pane beside, not the one you were writing in.
- [ ] **47.8** Firefox, if you use it: the same drag and the same open-beside. Firefox may lack the browser feature that keeps a moving pane intact; the app then puts its scroll position back itself.

## 48. Right-click menus (§19, P2)

A scratch world with a card that has an image, a plan with a scene, and a folder. Nothing here needs real text.

**What only a real browser shows**
- [ ] **48.1** Right-click a sidebar row, a pane's bar and a pane's empty space. Only the app's menu opens; Edge's own menu doesn't appear behind or on top of it.
- [ ] **48.2** Press the **Menu key** (or Shift+F10) on a sidebar row and on a scene on the planner board. Only the app's menu opens. (Before P2, Edge's menu also opened on top after the Menu key.)
- [ ] **48.3** Right-click a misspelt word in a card's text, a caption and a chapter: Edge's menu, with spelling suggestions and "Add to dictionary". Select a few words of a card's "Links" heading and right-click them: Edge's menu, with Copy.
- [ ] **48.4** **Shift+right-click** anywhere, a pane's bar included: always Edge's menu.

**How it feels**
- [ ] **48.5** Type in a card, then right-click the other pane's bar and press Esc. You're back in your text, caret where it was, and the pane you were in is still the active one.
- [ ] **48.6** While a right-click menu is open, its item (row, scene, image or pane) shows a thin outline in all four styles. The outline goes away when the menu closes.
- [ ] **48.7** Right-click near the right edge and the bottom of the window: the menu opens away from the edge and stays whole.
- [ ] **48.8** With a screen reader: a right-click or the Menu key reads the menu's name ("Pane actions", "Actions for *name*", "Scene actions") and its first item.

## 49. Right-click menus on items (§19, P3)

A scratch world with two cards linked, a tag and an alias on one, a canvas with a card and a note, a timeline with an entry, a plan with a scene, and a filter. Nothing here needs real text.

- [ ] **49.1** Right-click a tab, a canvas tile, a timeline entry, a node in "Show relations", a filter row and a card name in Links. Each opens its own menu (the item's actions, then a line, then the document's menu), and Edge's menu never shows as well.
- [ ] **49.2** On a canvas, select two tiles, then right-click one of them: "Remove 2 cards from canvas". Choose it: both go, and the toast's Undo brings both back. Right-click a third tile outside the selection: "Remove from canvas", and the selection is still the two.
- [ ] **49.3** Remove link, Remove tag, Remove alias, Delete note: each does what its × or Delete does, with the same Undo or question. Each is last in its group, in the danger colour, in all four styles.
- [ ] **49.4** Right-click a card name inside a card's Links: the menu is about *that* card ("Duplicate card" duplicates the linked card, not the one you're in).
- [ ] **49.5** In a saved relation tree, right-click a node and choose "Centre on this card": the tree centres on it, as a click does.
- [ ] **49.6** Select some words in a card's text and right-click, or Shift+right-click a tile: Edge's menu.
- [ ] **49.7** With a screen reader: the Menu key on a tile, a tab and a filter row reads the menu's name and first item.

## 50. Speed groundwork: sidebar, timeline, graph (§20, Phase 1)

A scratch world with a few hundred cards is best (`python -m tests.synthetic_world <scratch folder>` writes one of 2,000 with placeholder names). Nothing here needs real text. Headless Edge measures script and frame times, not what your screen shows: these are the checks only your screen can make.

**The sidebar (only the rows in view are in the page)**
- [ ] **50.1** Scroll the list with the wheel, and by dragging the scrollbar fast from top to bottom and back. Rows are always there: never an empty stretch, never a row out of place.
- [ ] **50.2** Arrow down through the list past the bottom of the view, then End, then Home. Tab away and Shift+Tab back: you return to the row you left.
- [ ] **50.3** Drag a card from far down the list up to a folder near the top (hold it near the top edge so the list scrolls). It lands in the folder.
- [ ] **50.4** The browser's own Ctrl+F no longer finds a card that isn't in view in the sidebar. The sidebar's search box and Ctrl+K do. (Known, section 20.)
- [ ] **50.5** With a screen reader: a row reads its place in its list ("70 of 212").

**The timeline (only what's in view is in the page; a pan slides what's drawn)**
- [ ] **50.6** Pan by dragging and with the wheel: entries, ticks and bars move together, with no flicker and nothing left behind. A long bar crossing the edge keeps its name inside the view.
- [ ] **50.7** On a timeline tall enough to scroll, scroll the stacks up and down: labels appear as they come into view.
- [ ] **50.8** With the arrow keys, walk from an entry in view to ones that aren't: the view follows. "← n earlier" and "n later →" still count and jump.

**The graph (lines painted on a canvas; cards in the page only while in view, past 200 cards)**
- [ ] **50.9** Open "Show relations" for the whole world in each of the four styles. The lines look as they did: thin, in the edge colour; a card-link property's line short-dashed; arrowheads on one-way relations; a selected or hovered card's lines in the second accent, with their labels, and the rest dimmed.
- [ ] **50.10** Zoom in and out, and try Edge's own zoom at 125% and 150% (or a high-resolution screen): the lines stay sharp at every size.
- [ ] **50.11** Drag a card: its lines follow it. Turn on Mentions: long-dashed arrows; the dashes don't crawl along the lines as you pan.
- [ ] **50.12** In a graph of more than 200 cards, zoom in and pan: the cards are there as the view reaches them.
- [ ] **50.13** In a graph of more than 100 cards, change a filter so it lays out again: the progress bar and Cancel show, and you can type in another pane while it works.
- [ ] **50.14** How panning feels on your screen, zoomed out, in Ember Tide against Classic. Since 2026-11-14 (your choice) the two glass styles drop the blur behind each card while more than 200 cards are in view, and bring it back below 160: zoom in and out across that and look at the cards. They keep their tint and outline; lines passing behind a card show sharper without the blur. Say if card names get harder to read at any zoom.

## 51. Maps: opening and looking (§20, Phase 2)

The Edge check `map1_open` and the speed script `map_speed` had their first runs on 2026-11-14 (section 20 of `PROGRESS.md` lists the faults they found); what's here is what only your screen and hands can confirm. A scratch world is best: `python -m tests.synthetic_world <scratch folder>` then `python -m tests.synthetic_world <scratch folder> --map <world id>` adds a painted 4096 × 4096 map with placeholder names. Painting comes in Phase 3, so a map made with New map stays a blank sheet for now.

**Making and opening**
- [ ] **51.1** The sidebar has a Maps group, and the quick-create row a New map button. It asks for a name, a width and a height (64 to 4096 cells); a size outside that is refused in words.
- [ ] **51.2** The new map opens in a tab as a blank sheet with a thin border, its size under the toolbar. It can sit in a pane beside a card.
- [ ] **51.3** The synthetic map opens: something shows within about a second and a half, and all of it within about four. Areas of flat colour, one per terrain (texture, edges and shading come in Phases 3 and 4).

**Looking around**
- [ ] **51.4** Drag with the middle button to pan; with the main button too when the Move tool (H) is chosen, while Space is held, or in a pane that can only look (since Phase 3 the main button paints). The arrow keys pan (Shift further). The map can't be dragged wholly out of view.
- [ ] **51.5** The mouse wheel zooms where the pointer is, one step a notch: 12.5%, 25%, 50%, 100%, 200%, 300%, 400%, 600%, 800%, 1200%, 1600%. Plus and minus do the same; 0 fits the whole map; the percentage in the toolbar opens a menu of the steps.
- [ ] **51.6** **Wheel and touchpad** (the wheel zooms here by your choice of 2026-11-14; on the canvas and the graph it pans). The page can't ask what kind of device a scroll came from; it guesses from how the scroll arrives, so this needs your hands:
  1. Put the pointer over a corner of the sheet. Roll the mouse wheel one notch away from you: the zoom goes up one step and that corner stays under the pointer. One notch back returns. Several notches fast: one step a notch, never a pan.
  2. Hold Ctrl and roll: the same zoom.
  3. On the touchpad, slide two fingers in any direction: the map pans and the zoom doesn't change. Pinch: it zooms.
  4. Pan with the touchpad, then roll the mouse wheel within a third of a second: that first notch may pan (the page holds its guess for 300 ms).
  5. With a mouse that scrolls smoothly or spins freely, roll slowly. If the map pans instead of zooming, say which mouse.
- [ ] **51.7** At 100% and above every cell is a sharp square, the same size as its neighbours, with no blur, also at Windows display scaling of 125% and 150%. (Zoom counts screen pixels, so at 150% scaling a map at 100% looks smaller than you might expect.)
- [ ] **51.8** Below 100% the picture is still crisp: no smeared colours between two terrains.
- [ ] **51.9** Panning at each zoom is smooth on your screen, including across parts not seen yet (they show coarse for a moment, then sharpen).
- [ ] **51.10** The minimap (bottom right) shows when part of the map is out of view, with a frame around what's in view; clicking or dragging on it moves the view.
- [ ] **51.11** Cell grid, at 600% and above: a line between cells. In all four styles the grid, the sheet and the border can be told apart.
- [ ] **51.12** Close the map and open it again, and reload the page: it's where you left it, at the same zoom, with the grid as it was.

**One editor at a time**
- [ ] **51.13** Open the same map in a second pane (and in a second window). The second says it's being edited elsewhere and offers "Take over editing"; the first says nothing. Take over: the notice changes sides. Close the editing pane: the other stops saying it. (There is nothing to edit yet but the size; this is the groundwork for painting.)

**Resize, delete**
- [ ] **51.14** The pane's ⋯ menu has Rename, Move to folder, Resize map and Delete map, and no Duplicate or Version history.
- [ ] **51.15** Resize the synthetic map larger with each corner kept in place: the picture stays whole and sits where the choice says. Then smaller: it asks first, saying how much is cut off, that it can't be undone, and that the map as it is goes to the trash first. Cancel leaves everything as it was. Agree: the trash lists "<the map's name> (before it was cut down)"; restoring it brings the whole map back as a second map beside the cut one.
- [ ] **51.16** Delete a map, then Undo from the toast; also restore one from the trash later. It comes back with its picture.

**Your real data folder (OneDrive)**
- [ ] **51.17** Once painting exists (Phase 3) this matters more, but note now: a map's picture is in `maps/<map id>/` as files of up to about half a megabyte, and OneDrive uploads each one that a save rewrites. Save times were measured on a scratch folder outside OneDrive (section 20).
- [ ] **51.18** Make a backup with a map in the world, and look at the backup list: the world's line counts its maps (only maps with something painted or placed are counted).

## 52. Maps: painting (§20, Phase 3)

The Edge checks `map2_paint` and `map0_styles` cover what a script can. These need your screen, hands and keyboard. A scratch world is best (a new map there starts as a blank sheet); nothing here needs real names.

**Tools and how they feel**
- [ ] **52.1** The tool row under the toolbar: Move, Brush, Eraser, Fill, Line, Rectangle, Ellipse, Eyedropper, Select, Stamp. Each letter (H B E G L R O I M S) picks its tool while the map has focus; in the size box or a dialog the letters type as usual.
- [ ] **52.2** **Brush latency:** paint fast and slowly with a mouse, and with a pen or touchpad if you have one. The cells should appear under the pointer with no visible lag and no gaps in a fast stroke. Say if a stroke ever lags or skips cells.
- [ ] **52.3** Brush size with `[` and `]` on your Spanish keyboard (AltGr), and with `,` and `.`: the outline under the pointer grows and shrinks; it stops at 1 and 64. Round tip: size 3 is a plus, 5 a small disc.
- [ ] **52.4** Pixel-perfect (size 1): a slow diagonal drag gives a clean one-cell line with no doubled corners. Turned off, corners appear.
- [ ] **52.5** Line, Rectangle and Ellipse show a preview while dragging and are painted on release; Shift keeps a rectangle square and an ellipse round; Filled switches between outline and solid.
- [ ] **52.6** Fill on a large area (a whole 4096 × 4096 map, or most of the synthetic one): the page stays responsive (you can pan while it works) and the fill appears within about a third of a second.
- [ ] **52.7** Eyedropper (I): click a painted cell and you're back on the tool you had, painting with that terrain.

**Selection, copy and paste**
- [ ] **52.8** Select (M): drag a box; drag inside it to move the cells; Enter puts them down, Escape puts them back. Delete makes the box unpainted.
- [ ] **52.9** Ctrl+C on one map, then Ctrl+V on another (in another pane, and in another window): the cells arrive with the same terrains, though the second map numbers them differently. A selection larger than 512 × 512 cells can be pasted in the same window only.

**Undo**
- [ ] **52.10** Ctrl+Z undoes a whole stroke (not cell by cell), Ctrl+Y and Ctrl+Shift+Z redo, only while the map has focus. **Check that Edge doesn't take Ctrl+Y for itself** on your computer.
- [ ] **52.11** In the size box, Ctrl+Z undoes your typing, not the map. With the Undo toast showing (delete a card), Alt+Z brings the card back and leaves the map as it is.
- [ ] **52.12** Take over editing in a second pane: the first pane's undo steps are gone (they'd undo over the other's work). Reload: the steps are gone too, like text undo.

**Terrains and stamps**
- [ ] **52.13** The built-in terrains look like what their names say, in every style: grassland, forest, jungle, desert, steppe, tundra, snow, swamp, rock, mountains, sand, farmland, shallow water, lake. Their colours are data (`app/map_data/terrains.json`): say which to change.
- [ ] **52.14** Where two terrains meet, the higher-priority one's colours spread a little into the other (a fine checker); land beside water gets a sand-coloured shore and water beside land a pale foam line. Say if an edge looks wrong.
- [ ] **52.15** ⋯ beside the terrain list: New terrain (a name, 3 to 6 colours, priority, water, an outline, an optional PNG pattern up to 32 × 32). It appears under "This world's" and paints. Edit it: every map using it redraws. Deleting it is refused while a map uses it.
- [ ] **52.16** Stamps: S, pick one, click: it stands on the clicked cell. Alt+click takes the top one away. Scatter: drag to scatter it, with density and spacing; dragging over the same place again adds nothing. Random flip mirrors some.
- [ ] **52.17** Upload a stamp of your own (a PNG up to 128 × 128; one pixel is one cell): it's listed under "This world's" and can be placed. A stamp in use can't be deleted.

**Saving**
- [ ] **52.18** The pane's header says Unsaved after a stroke and Saved about a second and a half after you stop. Switch to another window: it saves at once.
- [ ] **52.19** Paint, then close the tab within a second: the browser asks before leaving; stay or leave, and the stroke is on disk when you open the map again.
- [ ] **52.20** In your OneDrive folder: after a few strokes, only the region files you painted in (`maps/<map id>/ground/r.x.y.bin`) change, and OneDrive syncs them without conflict copies.

## 53. Maps: elevation and water (§20, Phase 4)

The Edge check `map3_water` covers what a script can. These need your eyes and hands. A scratch world is best; nothing here needs real names.

**Height**
- [ ] **53.1** The tool row has Height (U) and River (W). With Height chosen, its row shows Raise, Lower, Flatten, Smooth and Set to, a strength box (levels for Raise and Lower, percent for Flatten and Smooth) and, for Set to, the height to paint.
- [ ] **53.2** Raise a round blob a few times, then Smooth over its edge: a hill grows stroke by stroke. Going back and forth inside one stroke doesn't raise it further; a new stroke does. Say whether you'd rather a stroke kept raising while you scrub (it's one rule to change).
- [ ] **53.3** Alt and click with Height takes that cell's height into the Set to box.
- [ ] **53.4** **Height map** (top toolbar): the map turns grey, dark low and light high, stamps hidden; painting still works; off brings the colours back. Another pane on the same map isn't affected.

**Light, shade and contours** (the **Relief** button opens the row)
- [ ] **53.5** With a hill on the map, Hillshade at 2, 3, 4 and 5 bands: slopes facing the light get lighter, the far side darker, in steps of the terrain's own colours; flat ground doesn't change. Say whether the shading is too faint or too strong (two numbers: how steep a slope counts, and how much light makes a step).
- [ ] **53.6** Light from each of the eight directions: the lit side moves round the hill.
- [ ] **53.7** Contours every 4, 8 and 16 levels: thin dark lines follow the hill's heights, one cell wide at 100%.

**The sea**
- [ ] **53.8** Drag the sea-level slider slowly from 0 up: the sea rises over low ground as you drag, in bands from light (shallow) to dark (deep), with sand on the shore and foam on the water's edge. Say if it lags on your screen, and on a 4096 map.
- [ ] **53.9** A terrain of your own with "Stays dry below the sea level" ticked, painted in low ground, stays dry when the sea rises past it.
- [ ] **53.10** The sea's colours, the shore, the foam and the river colour are a first pass (data in `app/map_data/terrains.json`): say which to change, in each of the four styles.

**Rivers**
- [ ] **53.11** River (W): click a few points, double-click (or Enter) to finish. The river is drawn cell by cell, the same width all along, under any stamps. Backspace takes the last point back, Escape drops the river being drawn.
- [ ] **53.12** `[` and `]` (and `,` `.`) change the river's width from 1 to 8 while the River tool is on. A river one cell wide never doubles up at its turns.
- [ ] **53.13** Alt and click on a river takes it away; Ctrl+Z brings it back.
- [ ] **53.14** **Trace downhill** on, one click on a hillside: a river runs down to the nearest sea, lake, river or the map's edge, through any hollow on the way. Say if a course looks wrong to you (the cell you clicked and roughly where it went).
- [ ] **53.15** Zoomed out to the whole map, rivers still show as a line one pixel wide.

**Water animation**
- [ ] **53.16** Relief row, **Animate water**: a few pixels of the water sparkle; it stops while you pan or zoom and starts again a moment after. It's off by default and remembered in this browser only. Say if it's distracting or too subtle.

**Saving**
- [ ] **53.17** The sea level, light, hillshade and contour choices are the map's own: close and reopen the map (or open it in another window) and they're as you left them. A pane that can only look shows them but can't change them.

## 54. Maps: places, layers, links and distances (§20, Phase 5)

The Edge check `map4_links` covers what a script can. These need your eyes and hands. A scratch world is best; nothing here needs real names.

**Placing**
- [ ] **54.1** The tool row has Pin (P), Region (A), Path (D), Label (T), Arrange (V) and Ruler (K). Choosing one opens the side panel (the **Layers** button opens and closes it).
- [ ] **54.2** Pin: click to place one; its settings appear in the side panel (name, shape or icon, colour, a card, a map it opens). Try each of the eight shapes in a few colours on light and dark terrain: each should be easy to see.
- [ ] **54.3** Region: click its corners, double-click or Enter closes it. Path: click its points, double-click or Enter ends it; try Dashed and Dotted and widths 1 to 8. Label: click, type, choose a size. Say if any of them is hard to read on your terrain.
- [ ] **54.4** Arrange (V): click one place, Shift and click more, or drag a box round several; drag them to move them; Delete removes them; Ctrl+Z puts them back. With one region or path chosen: drag a corner, Alt and click a corner to take it away, double-click its edge to add one.
- [ ] **54.5** Many pins close together (zoom out): they become one round badge with a count; clicking it in Arrange zooms in.

**Layers**
- [ ] **54.6** New layer; click a layer's name to choose where new places go; hide (the eye) and lock (the padlock); ⋯ → Rename, Opacity and zoom range, Move up and down, Delete layer (Ctrl+Z brings it back with its places).
- [ ] **54.7** A layer limited to a zoom range disappears and comes back as you zoom past its ends.

**Links**
- [ ] **54.8** Link a pin to a card. On the card's page, **On maps** lists it; clicking it opens the map beside, centred on the pin, with the pin chosen.
- [ ] **54.9** Right-click a linked pin: Open card beside, Open card here, then the card's own menu.
- [ ] **54.10** Ctrl+K finds a label's text and a named pin, region or path under **Map places**; choosing one opens the map there.
- [ ] **54.11** Delete the linked card: the pin stays, unlinked. Restore the card from the trash: the pin is linked again.
- [ ] **54.12** A region linked to another map (Map it opens): Arrange and double-click it opens that map. That map's ⋯ → Parent map… set to the first: its toolbar shows "Up to …". Setting the first map's parent to the second is refused (a loop).
- [ ] **54.13** Upload a pin icon (a PNG up to 32 × 32) from a pin's "Pin icons" menu: the pin shows it at its size on screen, sharp at your display scaling.

**Distances**
- [ ] **54.14** Ruler (K): click points along a road; the length shows by the pointer and in the panel. "Set the map's scale from this line…" with a distance you know: from then on lengths are in that unit, and a path's settings show its length too.
- [ ] **54.15** Travel modes…: add the modes your world uses (a distance a day or an hour, in km, mi, m, ft or a unit of your own). The ruler lists how long each takes. None are built in: say if you'd like any to be.

## 55. Maps: the timeline, territories and characters (§20, Phase 6)

The Edge check `map5_timeline` covers what a script can. These need your eyes and hands. A scratch world is best, with a timeline that has a few dated entries and a few cards followed; nothing here needs real names.

**The bar and the date**
- [ ] **55.1** The **Timeline** button opens and closes a bar under the toolbar: Base, previous and next arrows, a slider, the date, and a line saying what painting changes now ("Editing the base, before the first keyframe." at Base).
- [ ] **55.2** Next and previous step through the dated things on the map in order, and the date follows; at the first one, Previous is greyed out. Base takes you back before everything.
- [ ] **55.3** Drag the slider: the date changes as you drag. Keyframes show as diamonds and other events as small ticks. Dragging close to a keyframe catches on it; it doesn't get in the way of reaching dates between.
- [ ] **55.4** Click the date: **Go to date** asks for one. A date in your calendar moves the slider there; a date the calendar doesn't have is refused with a message.

**Painting territory**
- [ ] **55.5** With a painting tool chosen (brush, fill, rectangle...), a **Terrain / Territory** switch appears. Choose Territory: a territory picker and a ⋯ menu replace the terrain choices.
- [ ] **55.6** At Base, paint some territory: it shows as a soft tint of the territory's colour with a stronger edge where it meets another territory (or open ground). Reload the map: it's still there.
- [ ] **55.7** Move to a date between keyframes (or after the first one, where you are not on a keyframe) and try to paint territory: it says it can't there and offers **Add keyframe here**. Terrain painting is not stopped.
- [ ] **55.8** Click **Add keyframe here**, then paint territory. The line says "Editing the keyframe at" and the date. Go back to an earlier date: the old territory is unchanged. Go to a later date: your new painting shows there, and what you didn't touch still shows as before.
- [ ] **55.9** Paint at a later keyframe, then at an earlier one: the later keyframe's own painting isn't overwritten by the earlier change.
- [ ] **55.10** The keyframe's ⋯ menu: **Change this keyframe's date…** moves the diamond to the new date, and the territory with it. Two keyframes can't share a date.
- [ ] **55.11** **Delete this keyframe…** asks first and says how many parts of the map go. After you confirm, the map from that date shows what the keyframe before it showed. Ctrl+Z on the map brings the keyframe back with its painting, while the map stays open.
- [ ] **55.12** Make a territory change at one date, move to another date, then press Ctrl+Z: the timeline goes back to the date where you made it, and the change is undone.

**Territories**
- [ ] **55.13** ⋯ → **New territory** adds the next one to the picker. ⋯ → **Edit** changes its card (a card from your world) and its colour; the map redraws in the new colour. A territory with no colour gets one of its own.
- [ ] **55.14** Delete a card that a territory uses: the territory stays and is called "Territory" and its number. Restore the card from the trash: the name comes back.
- [ ] **55.15** The **Territories** button hides and shows the tint on this pane only; a second pane on the same map keeps its own choice.

**Who is where**
- [ ] **55.16** **Positions from** lists your world's timelines and None. Choose a timeline: the list under the bar shows each followed card and where it is at the date. Choose None: the list and the badges go away. Reload: None is still chosen.
- [ ] **55.17** The list's wording reads sensibly: "in Place C (on Map 02)", "...which isn't on this map", "no pin here opens it", "place unknown", "not yet born", "dead by then". Clicking a card centres the map on it.
- [ ] **55.18** With **Characters** on, a card in a place that has a pin on this map shows a round badge beside the pin with the card's initial. Several cards in one place show one badge with a number. Characters off hides them.
- [ ] **55.19** A card in a place on a map nested under this one (even a few levels down) shows on the pin that opens the way to it.
- [ ] **55.20** With **Routes** on, a card with two or more known places has straight lines between them in time order: solid up to the date, dashed after it. A card's **Route** checkbox in the list hides only its route; a card with fewer than two places on this map has none.
- [ ] **55.21** Badges and routes are easy to read beside pins, zoomed out to 25% and in to 400%. Say if any are too small or too faint.

**Two panes, and smoothness**
- [ ] **55.22** Open the same map in a second pane. Paint territory in the editing pane: the second pane shows what was saved. Add or delete a keyframe in the editing pane: the second pane reloads and shows it.
- [ ] **55.23** On a big map (4096 cells) with a few keyframes, drag the slider back and forth with a mouse, then with a touchpad. The territory should change smoothly while you drag, at the whole map and at 100%. Say if it stutters or catches keyframes too eagerly.

**The look**
- [ ] **55.24** In each of the four styles, the territory tint (about a third of the colour) and its border show clearly over the terrain without hiding it, and the badges are readable. Say which style needs a stronger or fainter tint.

## 56. Maps: a picture of the map (§20, Phase 7)

The Edge check `map6_export` covers what a script can. These need your eyes and hands. A scratch world is best; nothing here needs real names.

**The dialog**
- [ ] **56.1** The toolbar has **Export picture…**. It opens a window with three sizes (1×, 2×, 4×), each with its pixel count (a 4096-cell map at 4× reads 16,384 × 16,384), the things to include, and the layers of places by name.
- [ ] **56.2** A size too long for the picture format is greyed out and can't be chosen.

**What the picture shows**
- [ ] **56.3** The ground is always in, with its relief and rivers as on screen. **Territories** is a tick box labelled with the timeline's date ("as at" that date, or "the base"); move the timeline, open the window again, and the date in the label changes.
- [ ] **56.4** Export with Territories ticked and unticked, with Stamps ticked and unticked: each appears or not as chosen. Untick all but the ground to see the plain terrain.
- [ ] **56.5** Choose only some of the layers of places: only those layers' pins, regions, paths and labels are in the picture, drawn at the picture's size.
- [ ] **56.6** The grid, the chosen place, the selection, the characters' badges and the routes are never in the picture, however the map looks on screen.
- [ ] **56.7** Cells with no ground painted are transparent: open the picture over a coloured background to see it show through.
- [ ] **56.8** A layer limited to a zoom range follows it at the picture's size: at 1× it behaves like 100% on screen, at 2× like 200%, at 4× like 400%.

**Making it**
- [ ] **56.9** Press **Export**: a progress bar fills while the picture is made, and the page stays usable (you can scroll the world list and move the mouse over the buttons without it freezing).
- [ ] **56.10** **Cancel** while it works stops it, says so, and saves no file.
- [ ] **56.11** When it finishes the file is saved by the browser, named after the map and the size, like "Map 01 (2x).png", and the window closes.
- [ ] **56.12** Export a 4096-cell map at 4× and open it in an image viewer: it is 16,384 pixels a side. Zoom right in: each cell is a sharp square (no blur between cells). Say how long it took and how big the file is.
- [ ] **56.13** If the map's data folder is in OneDrive, exporting still works. The file goes to your Downloads folder (a big download is fine), and nothing is written into the world's folder.

## 57. Forest styles and card-type icons (§21)

A scratch world with two or three cards, a graph, a timeline, and one card type to try icons on. Nothing here needs real text.

**Style picker and the two new styles**
- [ ] **57.1** In World settings, the Style field shows six tiles in two rows of three.
- [ ] **57.2** Click Clearing, then Firefly Hollow: the page previews live before you save. Save and reload: the style you saved stays. Choose another style and press Cancel: the saved style comes back.

**Clearing**
- [ ] **57.3** The sidebar is visibly lighter and greener than the workspace, with a faint sunlit sheen at its top. The sheen runs across the sidebar's header and list as one piece, with no seam between them.
- [ ] **57.4** The current world in the rail is spring green. The selected sidebar item is spring green too.
- [ ] **57.5** The selected graph card and the switches are moss green. Primary buttons are gold.

**Firefly Hollow**
- [ ] **57.6** The panes are near-black glass. Firefly dots show sharply wherever they fall in the gaps between panes, and in the picker's sample tile.
- [ ] **57.7** A faint teal glow rises from the bottom of the sidebar. Behind the panes the blur makes the fireflies all but invisible. That matches the approved preview, so it is not a fault.

**Both new styles**
- [ ] **57.8** Headings and body text are Alegreya. The interface (buttons, labels, menus) is Nunito Sans.
- [ ] **57.9** Turn the network off (offline) and reload: both styles still load, with their fonts.
- [ ] **57.10** Menus, dialogs and the card-type chip stay readable. The chip takes the card type's own colour.

**The four older styles**
- [ ] **57.11** Classic, Ember Tide, Mirage Dusk and Weathered Folio look as they did before this job.

**Card-type icons**
- [ ] **57.12** On the card type form, the Icon field is a grid of icon buttons, with None first. Hover over each one: its name shows.
- [ ] **57.13** Click one: it is marked in the style's selection colour. The arrow keys move between the icons. Save, then reload: the icon is kept.
- [ ] **57.14** A type whose icon was typed by hand before (one that is not in the list) opens with that text shown as a chosen custom entry. Saving keeps it.
- [ ] **57.15** The 12 new icons (leaf, paw, users, castle, mountain, sword, scroll, flask, hourglass, sun, ship, coins) read clearly at sidebar size, on tabs, on graph cards, on the type chip, and as a card's image placeholder.
- [ ] **57.16** Built-in types (Character, Place, Item, Faction) keep their icons.

**With a screen reader**
- [ ] **57.17** The Icon field reads as a group named "Icon". Each choice is read by its name, and None is read as "No icon".

## 58. The card editor: properties, blocks, media, embeds, templates (§22)

A scratch world (a copy, never your own): three or four cards of two types, a few pictures, one canvas, one timeline, one relation tree and one map. Placeholder text only.

**Existing cards**
- [ ] **58.1** A card written before this job opens with the same text in the same order. A section that had a heading shows it as a block title. One that had none shows no title line.
- [ ] **58.2** Search, Mentioned in, export and Version history show the same text as before. An untitled text block is labelled "Text" in Search and Mentioned in.

**Properties**
- [ ] **58.3** "Add property" adds any kind (text, number, date, select, reference and the rest). Click a property's label to rename it, change its kind (with a warning when values won't convert) or delete it.
- [ ] **58.4** A reference property holds several cards as chips. Its picker searches and offers "Create <type>". Subtypes sit under their parent.
- [ ] **58.5** Select options can be made while filling in, given a colour, renamed and removed.
- [ ] **58.6** Properties sit in two columns and move with the mouse and the keyboard. In a narrow pane they fall back to one column.

**Blocks**
- [ ] **58.7** The bar at the end of the body shows Templates, Paste block, then Text, Media, Stats, Map, Canvas, Timeline, Relation tree, Note, Conversation. What doesn't fit goes behind More, and Fewer folds it again.
- [ ] **58.8** "Add block ▸ Above / Below / Left / Right" works. With three blocks in a row, Left and Right are disabled and say "A row holds up to 3 blocks".
- [ ] **58.9** Drag the divider between two blocks: it snaps at a third, a half and two thirds. Double-click it to even them. Focus it and use the arrow keys to step 5%.
- [ ] **58.10** Drag a block by its handle onto another block's edge: a line shows where it lands. Alt+arrows move it by keyboard.
- [ ] **58.11** Hide and show the title bar. Change the title size. Collapse and expand a block.
- [ ] **58.12** Copy a block, then paste it into another card. Delete a block and press Undo: it comes back where it was.
- [ ] **58.13** "Open in panel" opens one block beside the card. Typing in either pane shows in the other at once.
- [ ] **58.14** Under about 640px of width, side-by-side blocks stack.

**Media**
- [ ] **58.15** A media block shows one picture large, or a grid: two columns when narrow, three when wide. Captions are edited in place. "Hide captions" hides them and keeps their text.
- [ ] **58.16** The asset browser offers "This card", "This world" (grouped by card, with a search) and Upload. Dropping files on the block uploads them.
- [ ] **58.17** A picture taken from another card appears in this card's gallery too. Delete it on one card: the other still has its own.
- [ ] **58.18** Removing a picture from a block leaves it in the gallery. Delete a block's picture in the gallery: the block says "No longer on this card". Undo brings it back.

**Embeds**
- [ ] **58.19** Canvas, Timeline, Relation tree and Map open a picker: a search, "New <kind>" and the world's documents of that kind.
- [ ] **58.20** The embed shows "Click to interact" on hover. Once clicked, panning and zooming work, and nothing can be moved, added or edited. Escape, or a click outside, makes it still again.
- [ ] **58.21** Pan and zoom, then close and reopen the card: the embed shows the view you left. The document's own view (opened in its tab) hasn't moved.
- [ ] **58.22** Drag the embed's bottom edge to change its height. "↗" opens the document in its own tab, and "Open in full view" opens it beside the card.
- [ ] **58.23** Delete the embedded document: the block says "Missing <kind>" and offers "Remove block".
- [ ] **58.24** A card with three embeds opens as quickly as one without them. Its embeds fill in just after the text.

**Templates**
- [ ] **58.25** The card's ⋯ menu has "Save as template…". It asks for a name and a type (the card's type is preselected, or Any type). The template keeps the layout and titles, never what's written.
- [ ] **58.26** "Templates" on the bar adds a template after the card's own blocks. Nothing is removed, and Undo takes it all back in one step.
- [ ] **58.27** An empty card shows "Get started with", with a button for each template of its type and "Freeform".
- [ ] **58.28** In Manage templates, rename and delete templates. Tick "Use for new cards": new cards of that type start with that template.

**The old title as an alias, and the sticky header**
- [ ] **58.29** Rename a card and wait a moment: "+ <old title>" appears after the aliases. Click it to add the old title as an alias. It doesn't appear for an "Untitled…" name.
- [ ] **58.30** Scroll a long card until its title is gone: the pane's top bar shows the type icon and the title. Click it to go back to the top. The bar keeps its height.

**Everywhere**
- [ ] **58.31** In each of the six styles, the blocks, menus, the asset browser, the embed picker and Manage templates are readable.
- [ ] **58.32** With a screen reader: block handles, menus, dividers ("Resize the blocks beside it") and embeds ("Click to interact") are named.

## 59. Workspace: a tab onto a pane, stacked panes, panes in other windows (§23)

A scratch world (a copy, never your own): three or four cards (one with long text), a chapter, a map and a timeline. Placeholder text only. Use your Spanish keyboard where keys are named.

**Dragging tabs and panes (what Playwright can't press)**
- [ ] **59.1** Drag a tab from the tab bar onto a pane: its centre shows the tab there (the pane's old tab stays in the bar); its left or right edge opens it beside; its top or bottom edge opens it above or below. The highlighted region shows where it lands, and it lands there. Try it in two or three styles: the region is easy to see.
- [ ] **59.2** Drag a pane's title onto another pane's centre: the two swap places and sizes, and both stay. Onto a top or bottom edge: it stacks there, in that column.
- [ ] **59.3** Type a sentence in a card, then drag *that* pane (by its title, or its tab) somewhere else, into another column too. The caret is back where you left it, and Ctrl+Z still undoes the sentence.
- [ ] **59.4** Start a drag, then press Esc, or drop it outside the panes, or back on its own pane: nothing changes, and the caret is back in your text.
- [ ] **59.5** Drop a tab onto a card's text and onto a chapter's text: nothing is typed into either.
- [ ] **59.6** Touchpad: drag a tab and a pane title with the touchpad. With Windows display scaling at 125% and 150%: the regions still match where things land.

**Stacked panes**
- [ ] **59.7** Drag the gutter between stacked panes, and the one between columns. Double-click each to make them equal. A pane never gets shorter than about a finger's width of content (160 px).
- [ ] **59.8** Split down until the column is full: Split down then turns off, and a tab gets no top or bottom region there.
- [ ] **59.9** Maximize a stacked pane: it fills the whole area. Restore it: everything is where it was, the other panes' scroll included.
- [ ] **59.10** Close panes until one is left: it fills the whole width (the fault found after P2).
- [ ] **59.11** A long chapter in a short stacked pane, in Write and typewriter mode: the empty room below the text fits the pane, not the window.
- [ ] **59.12** Tab and Shift+Tab across columns after moving panes around: focus goes column by column, top to bottom, and leaves the panes at both ends.

**Keys**
- [ ] **59.13** Alt+Shift+Home and Alt+Shift+End with the real keyboard, in a card's text, on the sidebar and on the planner board: the active pane moves up and down its column. Edge does nothing of its own (Alt+Home alone is Edge's home page), and Windows doesn't switch the keyboard layout. With AltGr nothing happens.
- [ ] **59.14** Alt+Shift+Page Up / Page Down: one press moves a pane that's alone in its column into the next column (at the bottom); the next press gives it a column of its own. The words read "column *c* of *n*, row *r* of *k*".
- [ ] **59.15** Ctrl+Enter on a focused tab, and Ctrl+click on a tab: it opens beside.

**Other windows**
- [ ] **59.16** "Move to new window" from a pane's ⋯ menu: Edge opens a separate window (not blocked), the pane shows there, and leaves the first window. Note what the new window looks like (its frame, whether it has a tab strip).
- [ ] **59.17** With two windows side by side, drag a pane title and a tab from one to the other: it moves. Also onto the visible part of a window behind. Dropping outside both windows does nothing.
- [ ] **59.18** Both windows' title bars say "Window 1" and "Window 2" while both are open; closing one, the other's goes back to plain.
- [ ] **59.19** "Move to window…" lists the other window by what it shows ("Card 0001 and 2 more") and its number.
- [ ] **59.20** Type in a card, then move it to the other window straight away: the text is there in the other window, and in the card after a reload.
- [ ] **59.21** Move a map to the other window: you can paint there, and opening the map again in the first window only shows it ("being edited in another pane or window").
- [ ] **59.22** Close one window, reload the other: it keeps its own layout. Close Edge with both open and start it again (with "continue where you left off"): each window comes back with its own layout.
- [ ] **59.23** Open the world in a new tab while a window is open: it starts with the new-tab page.
- [ ] **59.24** With a screen reader: moving a pane to another window reads "Moved *name* to window 2." in the window you're in. Note in which order browse mode reads the panes after moving some (the order they were opened is a known limit).
- [ ] **59.25** Only one menu appears for each right-click and Menu key on the new menu items (tab and pane menus).

## 60. Planning views: the family tree and the hierarchy in the relations view (§24)

Do these on a copy of a world, never the real data. Use a world with a few generations of "parent of" and "partner of", and a few groups linked by "member of" (a Faction with its Leader filled in).

**The family tree**
- [ ] **60.1** Open "Show relations" on a person and press Family. You should see parents and grandparents in rows above, siblings and partners beside, and children and grandchildren below. Each couple sits side by side, with their children's line starting from the middle of the couple.
- [ ] **60.2** Siblings with World dates go from left (elder) to right (younger). Siblings without dates go in title order.
- [ ] **60.3** A card reached two ways (for example, cousins who married) appears once. The second link is a dashed line.
- [ ] **60.4** Change the Parent and Partner pickers to other relations. Then change Generations up and down (1 to 6). Each change redraws straight away, and the depth control stays hidden.
- [ ] **60.5** In an old world with no "partner of" type, the toolbar offers to add one. Add it, then Undo from the toast. The type comes back and goes away again. Dismiss the offer: it stays gone after a reload.
- [ ] **60.6** Keys: Up goes to a parent, Down to a child, Left and Right move along the row, and Enter opens the card. A click recentres on that card.
- [ ] **60.7** Use "Save as tree…", then open the tree in a second window. Change the generations in the first window: the second follows, and the tree reopens as you left it.
- [ ] **60.8** Switch to Outline: the family is listed first (ancestors, centre row, descendants) as nested lists. With a screen reader, the generations read in order.

**The hierarchy**
- [ ] **60.9** Centre on a group and press Hierarchy. You should see the groups it belongs to in a column above it, and its members below, top down. Each group sits centred over its members.
- [ ] **60.10** A Faction's Leader shows under its name on the card.
- [ ] **60.11** A card in two groups stands under the first by title, with a dashed line to the other. Make a loop (a group "member of" one of its own members): the summary says "a loop", and both cards get a dashed ring. Nothing hangs.
- [ ] **60.12** Click the count badge on a card: its branch folds, the badge reads "+N", and the card stays where it was on screen. Click again to unfold it. Fold all and Unfold all behave the same way.
- [ ] **60.13** Keys: Space folds and unfolds. Right unfolds a folded card, and Left folds an open one; otherwise they move along the row. Up and Down move between levels, Shift+Space recentres, and Enter opens the card.
- [ ] **60.14** "Built from" lists only one-way relations. Flip reads the relation the other way round, for example "owns" or "parent of".
- [ ] **60.15** Save as tree: the folds are kept, another window follows, and the Outline lists the chain above and the tree below, with folded branches and their counts.

**Both**
- [ ] **60.16** Check the toolbar, badges, Leader lines and dashed lines in each style you use, at 100% and 150% Windows scaling. Everything should be readable and nothing should overlap.
- [ ] **60.17** Old relation trees and graphs open exactly as before.

## 61. Canvas expansion: connectors, frames, layout, text, drawing (§25)

Do these on a copy of a world, never the real data. Use a canvas with a few cards, two notes and room to spare. Check each part in the styles you use, at 100% and 150% Windows scaling: nothing should be hard to read or overlap.

**Editing (P1)**
- [ ] **61.1** Move, remove, lock, reorder, copy, paste and duplicate items. Each step undoes with Ctrl+Z and redoes with Ctrl+Y. A locked item can't be moved, cut or deleted, and its menu says why.
- [ ] **61.2** Copy items on one canvas and paste them on another. Cards that are already there are skipped, and you're told so.
- [ ] **61.3** Change the canvas in a second window. The first window's Undo list is cleared, and it says so.

**Connectors (P2)**
- [ ] **61.4** Select two items and press C. A line with an arrow joins them, and it follows either item when you move it.
- [ ] **61.5** In Connect mode, drag from an item to empty space. The line ends at that point. Drag its grip onto another item to attach it.
- [ ] **61.6** On a connector, Enter edits its label and F jumps to its other end. Its menu changes the arrows, shape, dashes and colour.
- [ ] **61.7** Between two cards, "Make this a relation…" asks which way round it reads. The relation then shows on both cards. One Ctrl+Z takes it back.
- [ ] **61.8** Delete a card that has connectors. The connectors stay, with their ends left where the card was.

**Frames, colours and sizes (P3)**
- [ ] **61.9** Select some items and press Ctrl+G. A frame goes around them, and you type its title. Moving the frame moves what's inside it, but not locked items.
- [ ] **61.10** Fold the frame. What's inside is hidden, and the Frames menu and Ctrl+K still go to it.
- [ ] **61.11** Resize a note and a frame from the corner, then with Alt+Shift+arrows. Give tiles a colour and make card tiles Small and Large.

**Layout and finding (P4)**
- [ ] **61.12** Turn on Snap to grid and drag an item: it lands on the grid. Turn on Snap to items and drag near another item: a guide line shows and the edges line up.
- [ ] **61.13** With three items selected, try each Align, Distribute and Arrange command. Each one undoes in a single step, and locked items stay where they are.
- [ ] **61.14** Turn on the minimap. A click on it moves the view. Shift+2 zooms to the selection.
- [ ] **61.15** Ctrl+F finds cards, notes, frame titles and connector labels. Enter and Shift+Enter step through them, the count is read out, and Escape focuses the current match.

**Text and status (P5)**
- [ ] **61.16** Edit a note. Use Ctrl+B, Ctrl+I, Ctrl+Alt+1 (heading) and Ctrl+Shift+8 (bullets), then the buttons above the text. Each button shows whether it's on. Enter carries bullets on, and Enter on an empty bullet ends the list.
- [ ] **61.17** Leave the note. The tile shows the formatting. Search and an export read the words without any markers.
- [ ] **61.18** Notes written before this update look exactly as they did.
- [ ] **61.19** Press L. Type a title and some lines, using Enter to add a line and Backspace on an empty line to take it away. Click a box on the tile to tick it. Ctrl+Z unticks it.
- [ ] **61.20** Make two status labels in "Manage labels…", one with a colour. Put them on a card tile, a note and a checklist. A screen reader reads them as part of the tile's name. Rename one: the tiles follow.

**Drawing (P6)**
- [ ] **61.21** Press D. Draw with the pen, a highlighter in a colour, and each shape. Shift keeps a shape square or a line at 45°. Dashed applies to the next stroke.
- [ ] **61.22** Drag the eraser across a few strokes. Only strokes go, and one Ctrl+Z brings them all back.
- [ ] **61.23** From the keyboard: in the drawing tools, arrow to Rectangle and press Enter. A rectangle appears in the middle, focused, and Shift+arrows move it.
- [ ] **61.24** Leave draw mode. A click on a line selects the stroke. Copy, paste, lock and delete work on it as on other items.
- [ ] **61.25** Draw a lot (a few hundred strokes), then pan and zoom. Everything should stay smooth.

**Both old and new**
- [ ] **61.26** An old canvas with only cards and notes opens exactly as before. Saved again, its file is unchanged apart from what you changed.
- [ ] **61.27** Export the world as Markdown. Notes and checklists are there as text. Frames, connectors, labels and drawings aren't, and the export's README says so.

**Panning and removing (canvas-fixes)**
- [ ] **61.28** Hold the middle mouse button and drag: the view pans, over empty board and over any item, in draw mode and Connect mode too. Nothing moves, and no autoscroll icon shows.
- [ ] **61.29** Scroll far from the first item you added, then delete something (Delete, Ctrl+X, the menu, the eraser). The view stays where it was and no other item is focused. Ctrl+Z brings it back.
