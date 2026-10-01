// Kinds that are planned but not built yet. Registering them now means the
// quick-create row and sidebar already have their slots; each becomes real by
// adding `mount` and `create`.
import { registerKind } from "./index.js";

registerKind("canvas", { label: "Canvases", singular: "Canvas", icon: "canvas", placeholder: true });
registerKind("timeline", { label: "Timelines", singular: "Timeline", icon: "timeline", placeholder: true });
registerKind("tree", { label: "Relation trees", singular: "Relation tree", icon: "tree", placeholder: true });
