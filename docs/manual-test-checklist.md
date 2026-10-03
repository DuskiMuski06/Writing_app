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
- [ ] **2.2** Type part of a card's title, an alias, or a type name ("faction") into **Search documents**. The list filters as you type. Escape clears it.
- [ ] **2.3** Search for nonsense. It says "Nothing matches …".
- [ ] **2.4** Click the panel button at the far left of the tab bar. The sidebar collapses and the button's label changes. Click again to bring it back.
- [ ] **2.5** ⌨ Tab into the search box, press ↓ to reach the list, and use ↑ ↓ Home End. Enter opens the focused card, and Ctrl+Enter opens it in a new pane beside the current one.
- [ ] **2.6** The quick-create row at the bottom has a working **New card** button and a **Relation trees** button (the branching icon) that offers **Show relations** and **New relation tree…**. Canvas and timeline are greyed out ("coming later").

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

