// [[Links]] in a chapter's text (manuscript, M3), marked by the shared mark
// engine (marks.js) beside card names and dictionary words: display only, so the
// text, the caret and undo are untouched.
//
// Only editors watched with a `linkContext` (a chapter's) are scanned; it says
// what a link points at (linking.js) and opens it. A link is drawn by its state,
// in shape, never by colour alone: a solid underline when it reaches one card,
// chapter or tag; dashed when nothing is there ("Missing target"); double when
// several things share the name ("Ambiguous"). Its tooltip says the same in words.
// A plain click opens it when card names open with a click (F7, the same world
// switch); Ctrl+click and Ctrl+Enter open it beside.
import { engine, MarkSource } from "../marks.js";
import { cardNames } from "../mentionmarks.js";
import { LINK_SOURCE, MAX_INNER, parseInner } from "./links.js";

const STATES = ["missing", "ambiguous"];  // besides "ok", which uses the source's own highlights

class LinkMarks extends MarkSource {
  constructor() {
    super("ms-link", "link");
    this.pattern = new RegExp(LINK_SOURCE, "g");
    this.longest = MAX_INNER + 4;
    this.stateOf = new WeakMap();  // range -> its link's state
    if (engine.supported) {
      // The engine adds and removes ranges through `marks` and `hovered`; each
      // range goes to the highlights of its state.
      const sets = { ok: { marks: this.marks, hovered: this.hovered } };
      for (const state of STATES) {
        sets[state] = { marks: new Highlight(), hovered: new Highlight() };
        CSS.highlights.set(`ms-link-${state}`, sets[state].marks);
        CSS.highlights.set(`ms-link-${state}-hover`, sets[state].hovered);
      }
      const byState = (which) => ({
        add: (range) => sets[this.stateOf.get(range) || "ok"][which].add(range),
        delete: (range) => { for (const set of Object.values(sets)) set[which].delete(range); },
      });
      this.marks = byState("marks");
      this.hovered = byState("hovered");
    }
  }

  get clickOpens() {
    return cardNames.clickOpens;
  }

  editorState({ linkContext = null } = {}) {
    return { linkContext };
  }

  patternFor(editor) {
    return editor.linkContext ? this.pattern : null;
  }

  scanContext(editor) {
    return editor.linkContext;
  }

  mark(node, match, context) {
    const link = parseInner(match[1]);
    if (!link || !context) return null;
    const found = context.resolve(link);
    const range = new Range();
    range.setStart(node, match.index);
    range.setEnd(node, match.index + match[0].length);
    this.stateOf.set(range, found.state);
    return { range, link, found, context };
  }

  render(mark) {
    return mark.context.tooltip(mark.link, mark.found);
  }

  spoken(mark) {
    return mark.context.spoken(mark.link, mark.found);
  }

  open(mark, options) {
    mark.context.open(mark.link, mark.found, options);
  }

  // What links point at changed (a card renamed, a chapter added): mark them again.
  refresh() {
    if (engine.supported) engine.rescan(this);
  }
}

export const linkMarks = new LinkMarks();
engine.add(linkMarks);
