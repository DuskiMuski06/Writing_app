// Registry of document kinds. The sidebar, tabs, quick-create row and panes only
// talk to kinds through this interface, so canvas, timeline and relation-tree
// documents can be added later by registering a new kind:
//
//   registerKind("timeline", {
//     label: "Timeline",          // group heading and tab fallback title
//     icon: "timeline",           // sprite icon name
//     listed: true,               // shown as a group in the sidebar
//     create(ctx, anchor) {},     // quick-create; omit for a disabled placeholder
//     mount(container, id, ctx) { return { destroy() {} } },  // render into a pane
//   });
//
// Optional: `actionLabel` (quick-create button text instead of "New …"),
// `documents: false` (a view, not stored documents: no sidebar group),
// `exists(id, store)` (whether a saved tab can be restored), `fullBleed`
// (fill the pane edge to edge), `title(id, store, state)` (tab title).

const kinds = new Map();

export function registerKind(name, definition) {
  kinds.set(name, { name, listed: true, ...definition });
}

export function getKind(name) {
  return kinds.get(name);
}

export function allKinds() {
  return [...kinds.values()];
}
