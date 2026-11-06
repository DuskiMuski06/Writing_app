// Reading mode (manuscript, M2): the chapter's text shown formatted, read-only.
// Writing mode shows the text as typed; this only displays it. Built with h() from
// the blocks format.js finds in the text, never as HTML, the same blocks the
// printable page draws (app/compile.py, app/manuscript_format.py). A link reads as
// words (links.js, flatten): [[Name|shown]] as "shown", [[Name]] as "Name", [[#tag]]
// as "tag", and an id form by its card's or chapter's name (`label(kind, id)`). Each
// line is its own paragraph, as it was written.
import { h } from "../dom.js";
import { parseBlocks } from "./format.js";
import { flatten } from "./links.js";

const TAGS = { b: "strong", i: "em", u: "u" };

function inline(nodes, label) {
  return nodes.map((node) => {
    if (typeof node === "string") return node;
    if (node.k === "link") return h("span", { class: "ms-link-text" }, flatten(node.raw, label));
    return h(TAGS[node.k], {}, inline(node.kids, label));
  });
}

// A line's or a passage's layout, as classes. A passage's alignment and first-line
// indent pass to its lines by inheritance, so a line's own wins; indents add.
function classes(layout, base = "") {
  if (!layout) return base ? { class: base } : {};
  const names = [base, layout.align ? `ms-align-${layout.align}` : "", layout.first ? "ms-first" : "", layout.indent ? `ms-indent-${layout.indent}` : ""];
  return { class: names.filter(Boolean).join(" ") };
}

function draw(blocks, label) {
  return blocks.map((block) => {
    if (block.k === "break") return h("hr", { class: "ms-break", "aria-label": "Scene break" });
    if (block.k === "passage") return h("div", classes(block.layout, "ms-passage"), draw(block.blocks, label));
    if (block.k === "h") return h(`h${Math.min(6, block.level + 1)}`, classes(block.layout, "ms-read-heading"), inline(block.kids, label));
    if (block.k === "list") return h(block.ordered ? "ol" : "ul", { class: "ms-read-list" }, block.items.map((item) => h("li", classes(item.layout), inline(item.kids, label))));
    if (block.k === "quote") return h("blockquote", classes(block.layout, "ms-read-quote"), inline(block.kids, label));
    return h("p", classes(block.layout), inline(block.kids, label));
  });
}

export function renderReading(text, label = () => "") {
  return draw(parseBlocks(text), label);
}
