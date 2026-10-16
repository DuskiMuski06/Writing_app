// Reading mode (manuscript, M2): the chapter's text shown formatted, read-only.
// Writing mode shows the text as typed; this only displays it. Built with h()
// from the text, never as HTML: # headings, **bold**, *italic* (or _italic_),
// > quotes, - or * lists, 1. numbered lists, and --- on its own line as a scene
// break. A link reads as words (links.js, flatten): [[Name|shown]] as "shown",
// [[Name]] as "Name", [[#tag]] as "tag", and an id form by its card's or chapter's
// name (`label(kind, id)`). Each line is its own paragraph, as it was written.
import { h } from "../dom.js";
import { flatten, LINK_SOURCE } from "./links.js";

const INLINE = new RegExp(String.raw`(\*\*[^*\n]+\*\*|\*[^*\s][^*\n]*\*|_[^_\s][^_\n]*_|${LINK_SOURCE})`, "g");

export function inline(text, label = () => "") {
  const out = [];
  let last = 0;
  for (const m of text.matchAll(INLINE)) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const token = m[0];
    if (token.startsWith("**")) out.push(h("strong", {}, token.slice(2, -2)));
    else if (token.startsWith("[[")) out.push(h("span", { class: "ms-link-text" }, flatten(token, label)));
    else out.push(h("em", {}, token.slice(1, -1)));
    last = m.index + token.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

export function renderReading(text, label = () => "") {
  const nodes = [];
  let list = null;  // the open <ul>/<ol>
  const close = () => { list = null; };
  for (const line of String(text || "").split("\n")) {
    const heading = /^(#{1,6})\s+(.*)$/.exec(line);
    const bullet = /^\s*[-*]\s+(.*)$/.exec(line);
    const numbered = /^\s*\d+[.)]\s+(.*)$/.exec(line);
    if (/^\s*(-{3,}|\*{3,})\s*$/.test(line)) {
      close();
      nodes.push(h("hr", { class: "ms-break", "aria-label": "Scene break" }));
    } else if (heading) {
      close();
      nodes.push(h(`h${Math.min(6, heading[1].length + 1)}`, { class: "ms-read-heading" }, inline(heading[2], label)));
    } else if (bullet || numbered) {
      const tag = bullet ? "ul" : "ol";
      if (!list || list.nodeName.toLowerCase() !== tag) {
        list = h(tag, { class: "ms-read-list" });
        nodes.push(list);
      }
      list.append(h("li", {}, inline((bullet || numbered)[1], label)));
    } else if (line.startsWith(">")) {
      close();
      nodes.push(h("blockquote", { class: "ms-read-quote" }, inline(line.replace(/^>\s?/, ""), label)));
    } else if (!line.trim()) {
      close();
    } else {
      close();
      nodes.push(h("p", {}, inline(line, label)));
    }
  }
  return nodes;
}
