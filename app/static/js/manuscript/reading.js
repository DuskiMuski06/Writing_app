// Reading mode (manuscript, M2): the chapter's text shown formatted, read-only.
// Writing mode shows the text as typed; this only displays it. Built with h() from
// the blocks format.js finds in the text, never as HTML, the same blocks the
// printable page draws (app/compile.py, app/manuscript_format.py). A link reads as
// words (links.js, flatten): [[Name|shown]] as "shown", [[Name]] as "Name", [[#tag]]
// as "tag", and an id form by its card's or chapter's name (`label(kind, id)`). Each
// line is its own paragraph, as it was written.
import { h } from "../dom.js";
import { firstParagraph, parseBlocks, smartBlocks } from "./format.js";
import { flatten } from "./links.js";

const TAGS = { b: "strong", i: "em", u: "u" };

function inline(nodes, label) {
  return nodes.map((node) => {
    if (typeof node === "string") return node;
    if (node.k === "link") return h("span", { class: "ms-link-text" }, node.text ?? flatten(node.raw, label));
    // The Latin letters, until scriptwords.js draws them; and for good if they can't be.
    if (node.k === "script") return h("span", { class: "ms-script-word", dataset: { language: node.language, letters: node.letters } }, node.letters);
    return h(TAGS[node.k], {}, inline(node.kids, label));
  });
}

// A line's or a passage's layout, as classes. A passage's alignment and first-line
// indent pass to its lines by inheritance, so a line's own wins; indents add.
function classes(layout, base = "") {
  if (!layout) return base ? { class: base } : {};
  const names = [base, layout.block ? `ms-${layout.block}` : "", layout.align ? `ms-align-${layout.align}` : "", layout.first ? "ms-first" : "", layout.indent ? `ms-indent-${layout.indent}` : ""];
  return { class: names.filter(Boolean).join(" ") };
}

function sceneBreak(ornament) {
  if (!ornament) return h("hr", { class: "ms-break", "aria-label": "Scene break" });
  return h("div", { class: "ms-break-ornament", role: "separator", "aria-label": "Scene break" },
    h("img", { class: "ms-ornament", src: ornament.url, alt: "", ...(ornament.width && ornament.height ? { width: ornament.width, height: ornament.height } : {}) }));
}

// A page break shows only in print.
function draw(blocks, label, options) {
  return blocks.flatMap((block) => {
    if (block.k === "pagebreak") return [];
    if (block.k === "break") return [sceneBreak(options.ornament)];
    if (block.k === "passage" && block.lines) {
      return [h("div", classes(block.layout, "ms-passage"), block.lines.flatMap((line) => {
        if (line.k === "pagebreak") return [];
        if (line.k === "break") return [sceneBreak(options.ornament)];
        return [h("p", classes(line.layout, "ms-verse-line"), inline(line.kids, label))];
      }))];
    }
    if (block.k === "passage") {
      return [h("div", classes(block.layout, "ms-passage"), draw(block.blocks, label, options),
        block.by ? h("p", { class: "ms-by" }, "— ", inline(block.by, label)) : null)];
    }
    if (block.k === "h") return [h(`h${Math.min(6, block.level + 1)}`, classes(block.layout, "ms-read-heading"), inline(block.kids, label))];
    if (block.k === "list") return [h(block.ordered ? "ol" : "ul", { class: "ms-read-list" }, block.items.map((item) => h("li", classes(item.layout), inline(item.kids, label))))];
    if (block.k === "quote") return [h("blockquote", classes(block.layout, "ms-read-quote"), inline(block.kids, label))];
    return [h("p", classes(block.layout, block === options.drop ? "ms-dropcap" : ""), inline(block.kids, label))];
  });
}

// `options`: dropCap (the chapter's setting), ornament ({ url, width, height }, or none for the
// rule), smart (the chapter's setting) and language (its language, for the quote marks).
export function renderReading(text, label = () => "", { dropCap = false, ornament = null, smart = false, language = "" } = {}) {
  const parsed = parseBlocks(text);
  const blocks = smart ? smartBlocks(parsed, language, (raw) => flatten(raw, label)) : parsed;
  return draw(blocks, label, { ornament, drop: dropCap ? firstParagraph(blocks) : null });
}
