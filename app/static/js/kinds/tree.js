// Saved relation trees: named documents holding the relations view's settings
// (see app/doc_kinds.py TreeData). They're listed in the sidebar and filed in
// folders like cards; opening and saving them comes in the next step.
import { registerKind } from "./index.js";

registerKind("tree", {
  label: "Relation trees",
  singular: "Relation tree",
  icon: "tree",
});
