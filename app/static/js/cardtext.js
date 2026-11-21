// A card's written text in reading order: the twin of app/cardtext.py (the same
// parts, labels and order; tests/test_card_blocks_js.py runs both on the same cards).
// Every script that reads a card's body goes through here.
//
// Reading order: rows top to bottom, each row's blocks left to right. Per block:
// its title (when it has one), then text and note bodies, conversation lines
// ("speaker: text"), stats rows ("label: value"), media captions. An embed or a
// block of an unknown kind gives only its title.

export const KIND_LABELS = { text: "Section", note: "Note", conversation: "Conversation", stats: "Stats", media: "Media", embed: "Embed" };

const str = (value) => (typeof value === "string" ? value : "");

function valueStr(value) {
  if (typeof value === "boolean" || value == null) return "";
  if (typeof value === "number") return Number.isFinite(value) ? String(value) : "";
  return typeof value === "string" ? value : "";
}

// Every block in reading order. A card as stored before schema 3 (a version in
// history, a card in a backup, read raw) has `sections`: each reads as the text
// block it migrates to (app/schema_upgrade.py section_row).
export function blocks(card) {
  if (!card) return [];
  if (!Array.isArray(card.body) && Array.isArray(card.sections)) {
    return card.sections.map((s) => ({ id: s.id, kind: "text", title: s.heading || "", show_title: Boolean(s.heading),
      title_size: 2, collapsed: false, data: { body: s.body || "" } }));
  }
  return (card.body || []).flatMap((row) => row.blocks || []);
}

// The text parts of one block: { blockId, slot, kind, label, text, heading }.
// `titles` (card id -> title) names card speakers in conversations.
export function blockParts(block, titles = null) {
  const parts = [];
  const kind = block.kind;
  const title = str(block.title);
  const label = title || KIND_LABELS[kind] || "Block";
  const part = (slot, text, heading = false) => parts.push({ blockId: block.id, slot, kind, label, text, heading });
  if (title) part("title", title, true);
  const data = block.data && typeof block.data === "object" ? block.data : {};
  if (kind === "text" || kind === "note") {
    part("body", str(data.body));
  } else if (kind === "conversation") {
    for (const line of data.lines || []) {
      if (!line || typeof line !== "object") continue;
      let speaker = str(line.speaker_name);
      if (!speaker && titles && line.speaker_card_id) speaker = titles.get?.(line.speaker_card_id) ?? titles[line.speaker_card_id] ?? "";
      const text = str(line.text);
      part(`line:${line.id ?? ""}`, speaker && text ? `${speaker}: ${text}` : (speaker || text));
    }
  } else if (kind === "stats") {
    for (const row of data.rows || []) {
      if (!row || typeof row !== "object") continue;
      const name = str(row.label);
      const value = valueStr(row.value);
      part(`stat:${row.id ?? ""}`, name && value ? `${name}: ${value}` : (name || value));
    }
  } else if (kind === "media") {
    for (const image of data.images || []) {
      if (image && typeof image === "object") part(`caption:${image.image_id ?? ""}`, str(image.caption));
    }
  }
  return parts;
}

export function textParts(card, titles = null) {
  return blocks(card).flatMap((block) => blockParts(block, titles));
}

// [label, text] per part, as search, mentions and filters read them.
export function places(card, titles = null) {
  return textParts(card, titles).map((p) => [p.label, p.text]);
}

export function cardText(card, titles = null) {
  return textParts(card, titles).filter((p) => p.text).map((p) => p.text).join("\n\n");
}

// The first block with some body text, for previews: { title, text } or null.
// (Was: the first section whose body wasn't blank, shown as "heading: excerpt".)
export function firstText(card) {
  for (const block of blocks(card)) {
    const body = blockParts(block).filter((p) => !p.heading).map((p) => p.text).join("\n");
    if (body.trim()) return { blockId: block.id, title: str(block.title), text: body };
  }
  return null;
}
