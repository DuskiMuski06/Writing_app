"""Accessibility probes run inside the page: unnamed controls and text contrast.

UNNAMED returns visible interactive elements with no accessible name (aria-label,
aria-labelledby, a <label>, text or title). CONTRAST returns visible text whose
colour against its effective background (alpha-blended up to the page) is below
4.5:1, or 3:1 for large text (24px, or 18.66px bold).
"""

UNNAMED = r"""(root) => {
  const scope = root ? document.querySelector(root) : document;
  const visible = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && !el.closest("[hidden],[aria-hidden='true']"); };
  const name = (el) => {
    if (el.getAttribute("aria-label")?.trim()) return el.getAttribute("aria-label");
    const by = el.getAttribute("aria-labelledby");
    if (by) return by.split(/\s+/).map((id) => document.getElementById(id)?.textContent || "").join(" ").trim();
    if (el.id && document.querySelector(`label[for="${el.id}"]`)) return document.querySelector(`label[for="${el.id}"]`).textContent.trim();
    if (el.closest("label")) return el.closest("label").textContent.trim();
    if (["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName)) return el.getAttribute("placeholder") || el.title || "";
    return (el.textContent || "").trim() || el.title || "";
  };
  const sel = "button, a[href], input:not([type=hidden]), textarea, select, [role=switch], [role=tab], [role=textbox], [role=img], [tabindex]:not([tabindex='-1'])";
  return [...scope.querySelectorAll(sel)].filter((el) => {
    if (el.type === "file") return false;
    if (el.classList.contains("lx-script-radio")) return !el.closest("label")?.textContent.trim();
    return visible(el) && !name(el);
  }).map((el) => el.outerHTML.slice(0, 140));
}"""

CONTRAST = r"""(root) => {
  const scope = root ? document.querySelector(root) : document.body;
  const probe = document.createElement("canvas").getContext("2d");
  const rgba = (value) => {
    // Let the canvas parse any CSS colour (rgb(), color(srgb …), color-mix results).
    probe.clearRect(0, 0, 1, 1); probe.fillStyle = "#000"; probe.fillStyle = value; probe.fillRect(0, 0, 1, 1);
    const [r, g, b, a] = probe.getImageData(0, 0, 1, 1).data; return [r, g, b, a / 255];
  };
  const page = rgba(getComputedStyle(document.body).backgroundColor);
  const over = (top, under) => [0, 1, 2].map((i) => top[i] * top[3] + under[i] * (1 - top[3])).concat(1);
  const background = (el) => {
    const layers = [];
    for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
      const c = getComputedStyle(n).backgroundColor; const v = rgba(c);
      if (v[3] > 0 && c !== "rgba(0, 0, 0, 0)") layers.push(v);
      if (n.tagName === "DIALOG") break;
    }
    let colour = page;
    for (const layer of layers.reverse()) colour = over(layer, colour);
    return colour;
  };
  const lum = ([r, g, b]) => { const f = (c) => { c /= 255; return c <= .03928 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4; };
    return .2126 * f(r) + .7152 * f(g) + .0722 * f(b); };
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + .05) / (y + .05); };
  const out = [];
  const walker = document.createTreeWalker(scope, NodeFilter.SHOW_TEXT);
  for (let t = walker.nextNode(); t; t = walker.nextNode()) {
    if (!t.data.trim()) continue;
    const el = t.parentElement;
    if (!el || el.closest("[hidden],[aria-hidden='true'],script,style,svg")) continue;
    const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    if (!r.width || !r.height || s.visibility === "hidden" || +s.opacity === 0) continue;
    if (el.closest("button:disabled, [aria-disabled='true']")) continue;  // inactive controls are exempt (WCAG 1.4.3)
    const fg = over(rgba(s.color), background(el)); const bg = background(el);
    const size = parseFloat(s.fontSize); const bold = +s.fontWeight >= 700;
    const need = size >= 24 || (bold && size >= 18.66) ? 3 : 4.5;
    const got = ratio(fg, bg);
    if (got < need) out.push(`${got.toFixed(2)} < ${need}: "${t.data.trim().slice(0, 40)}" (${el.className || el.tagName})`);
  }
  return out;
}"""

# The focused element and whether something shows focus: its own outline or
# box-shadow, or one on a container up to two levels out (focus-within rings).
FOCUS = r"""() => {
  const el = document.activeElement;
  const ring = (n) => { const s = getComputedStyle(n);
    return (s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0) || (s.boxShadow && s.boxShadow !== 'none'); };
  let shown = false;
  for (let n = el, depth = 0; n && depth < 3; n = n.parentElement, depth++) if (ring(n)) { shown = true; break; }
  const label = el.getAttribute('aria-label') || el.textContent.trim().slice(0, 30) || el.placeholder || el.className;
  return { label, tag: el.tagName, ring: shown };
}"""


def open_scenes_menu(page, pane=".pane.is-active"):
    """Open a timeline's "Scenes and overlays" menu: from the toolbar's Overlays
    button when it's shown, else from the pane's ⋯ menu (S5: the button shows only
    where it fits without adding a toolbar row)."""
    button = page.locator(f"{pane} .rel-toolbar button", has_text="Overlays")
    if button.count() and button.is_visible():
        button.click()
    else:
        page.locator(f"{pane} button[aria-label='More actions']").click()
        page.locator("[role=menu] [role=menuitem]", has_text="Scenes and overlays").click()
    page.wait_for_selector("[role=menu][aria-label='Scenes and overlays']")

# Bring a document's row into the sidebar's view. Since the virtual list
# (maps-performance, Phase 1) a row out of view isn't in the page, so a check that
# looks at a particular row in a long list scrolls to it first, as a person would.
# Takes [kind, id]; false when the list doesn't hold that document.
SHOW_ROW = """([kind, id]) => {
  const sidebar = worldbuilder.sidebar;
  const entry = sidebar.order[sidebar.orderIndex.get(`${kind}:${id}`)];
  if (!entry) return false;
  entry.section.reveal(entry.index);
  return true;
}"""

# A second window of a world starts with the new-tab page while another is open
# (workspace-drag P3), so a check that wants the same documents in it opens them:
# TABS_OF (run in the first window) gives its tabs, the active one last;
# OPEN_TABS (run in the second) opens them in that order, each with its state.
TABS_OF = """(() => { const w = worldbuilder.workspace;
  const tabs = w.tabs.filter((t) => !w.isTransient(t)).map((t) => ({ kind: t.kind, id: t.id, state: t.state || null, active: t.key === w.activeKey() }));
  return [...tabs.filter((t) => !t.active), ...tabs.filter((t) => t.active)]; })()"""
OPEN_TABS = """(tabs) => { for (const t of tabs) worldbuilder.workspace.open(t.kind, t.id, t.state ? { state: t.state } : {}); }"""


def open_same_tabs(first, second):
    """Open the first window's documents in a second window (see TABS_OF)."""
    second.wait_for_selector(".doc-group")
    second.evaluate(OPEN_TABS, first.evaluate(TABS_OF))
