// Characters on a map at a date (Phase 6), worked out (pure: no page, no
// requests; tests/js/map_positions_test.mjs runs it under Node).
//
// Who is where comes from the map's "Positions from" timeline exactly as that
// timeline's overlays work it out (overlays.js): its followed cards (at most
// 8), its entries about them that have a place, the dated scenes of the plans
// it shows, and its "stays where last known" switch. Nothing here invents a
// place: a card with no known place at the date is listed as unknown.
//
// Where a place is on this map: a pin linked to the place's card, else a
// region linked to it (its middle). Else, if the card is placed on a map
// nested under this one (at any depth), the pin (else region) on this map
// that opens the child map on the way down: the character shows there.
import { position, unitEnd } from "../calendar.js";
import { bands, itemsFor, readAt } from "../overlays.js";

// The followed cards with what's known of where they are, as the timeline's
// overlays have them. cardOf(id): { id, title, fields } or null (gone).
export function followedCards(calendar, data, plans, cardOf) {
  const out = [];
  for (const follow of data?.overlay_cards || []) {
    const card = cardOf(follow.card_id);
    if (!card) continue;
    const birth = follow.birth ? card.fields?.[follow.birth] || null : null;
    const death = follow.death ? card.fields?.[follow.death] || null : null;
    const items = itemsFor(calendar, card.id, { entries: data.entries || [], plans });
    const deathEnd = death ? unitEnd(calendar, death) : null;
    out.push({
      id: card.id, title: card.title, birth, death, items,
      bands: bands(items, { assume: Boolean(data.overlay_assume), limit: deathEnd ?? Infinity }),
    });
  }
  return out;
}

// A finder: (place card id) -> { x, y, item, layer, via, on } where it shows
// on this map (`via`: the child map whose pin it shows on, "" when it's here;
// `on`: the map the card is placed on), { missing: child map id, on } when it's
// on a nested map that no pin or region here opens, or null.
//   here: this map's pins and regions, [{ kind, item_id, layer_id, x, y, card_id, map_id }],
//         in drawing order (the first linked one wins)
//   nested: { parents: { map id: parent id }, places: [{ map_id, card_id, kind, item_id, x, y }] }
export function placeFinder(mapId, here, nested = {}) {
  const byCard = new Map(), opens = new Map();
  for (const kind of ["pin", "region"]) {
    for (const place of here) {
      if (place.kind !== kind) continue;
      if (place.card_id && !byCard.has(place.card_id)) byCard.set(place.card_id, place);
      if (place.map_id && !opens.has(place.map_id)) opens.set(place.map_id, place);
    }
  }
  const parents = nested.parents || {};
  // The map just under this one on the way up from `id`, and how deep `id` is.
  const wayUp = (id) => {
    const seen = new Set();
    for (let at = id, depth = 1; at && !seen.has(at); depth += 1) {
      seen.add(at);
      const parent = parents[at] || "";
      if (parent === mapId) return { child: at, depth };
      at = parent;
    }
    return null;
  };
  const deep = new Map();
  for (const place of nested.places || []) {
    if (!place.card_id || place.map_id === mapId) continue;
    const way = wayUp(place.map_id);
    if (!way) continue;
    const best = deep.get(place.card_id);
    // The shallowest map wins; on one depth a pin before a region, then the first.
    if (!best || way.depth < best.depth || (way.depth === best.depth && place.kind === "pin" && best.place.kind !== "pin")) {
      deep.set(place.card_id, { place, ...way });
    }
  }
  return (cardId) => {
    const direct = byCard.get(cardId);
    if (direct) return { x: direct.x, y: direct.y, item: direct.item_id, layer: direct.layer_id, via: "", on: mapId };
    const found = deep.get(cardId);
    if (!found) return null;
    const door = opens.get(found.child);
    if (!door) return { missing: found.child, on: found.place.map_id };
    return { x: door.x, y: door.y, item: door.item_id, layer: door.layer_id, via: found.child, on: found.place.map_id };
  };
}

// This map's pins and regions as placeFinder takes them, from its overlay
// layers. A region's point is the middle of its bounding box (as the map
// index has it); hidden layers count, since a place is a place.
export function placesOf(layers) {
  const out = [];
  for (const layer of layers || []) {
    for (const pin of layer.pins || []) {
      out.push({ kind: "pin", item_id: pin.id, layer_id: layer.id, x: pin.x, y: pin.y, card_id: pin.card_id || "", map_id: pin.map_id || "" });
    }
    for (const region of layer.regions || []) {
      if (!region.points?.length) continue;
      const xs = region.points.map((p) => p[0]), ys = region.points.map((p) => p[1]);
      out.push({ kind: "region", item_id: region.id, layer_id: layer.id, x: (Math.min(...xs) + Math.max(...xs)) / 2,
        y: (Math.min(...ys) + Math.max(...ys)) / 2, card_id: region.card_id || "", map_id: region.map_id || "" });
    }
  }
  return out;
}

// Who is where at `date`. Returns { rows, groups }:
//   rows: one per followed card, { card, state, placeId, assumed, twoPlaces, where }
//     state: "here" (shown on this map), "elsewhere" (its place isn't on this
//     map), "no-way" (on a nested map no pin here opens), "unknown" (no place
//     known at the date), "unborn", "dead"
//   groups: the cards shown at one place, { x, y, item, layer, rows }, one
//     badge each
export function positionsAt(calendar, cards, date, find) {
  const rows = [], groups = new Map();
  for (const { card, age, places } of readAt(calendar, cards, date, { ages: true, locations: true })) {
    let state = "unknown", where = null;
    const place = places?.[0] || null;
    if (age && (age.state === "unborn" || age.state === "dead")) state = age.state;
    else if (place) {
      where = find(place.placeId);
      state = !where ? "elsewhere" : where.missing ? "no-way" : "here";
    }
    const row = { card, state, placeId: place?.placeId || "", assumed: Boolean(place?.assumed), twoPlaces: (places?.length || 0) > 1, where };
    rows.push(row);
    if (state !== "here") continue;
    const key = `${where.layer}:${where.item}`;
    if (!groups.has(key)) groups.set(key, { x: where.x, y: where.y, item: where.item, layer: where.layer, rows: [] });
    groups.get(key).rows.push(row);
  }
  return { rows, groups: [...groups.values()] };
}

// Each card's route: its known (not assumed) places in time order, where they
// show on this map, one stop per run of the same point. Only cards with two
// stops or more have a route. [{ card, stops: [{ x, y, from, to, placeId }] }].
export function routesFor(cards, find) {
  const out = [];
  for (const card of cards) {
    const stops = [];
    for (const band of card.bands) {
      if (band.assumed) continue;
      const where = find(band.placeId);
      if (!where || where.missing) continue;
      const last = stops.at(-1);
      if (last && last.x === where.x && last.y === where.y) {
        last.to = Math.max(last.to, band.to);
        continue;
      }
      stops.push({ x: where.x, y: where.y, from: band.from, to: band.to, placeId: band.placeId });
    }
    if (stops.length > 1) out.push({ card, stops });
  }
  return out;
}

// The dates the scrubber jumps between: the timeline's dated entries, the
// followed cards' dated scenes, and the keyframes. [{ at, date, kind, label, id }],
// in time order, one per date and kind.
export function eventsOf(calendar, data, cards, keyframes) {
  const found = [];
  for (const entry of data?.entries || []) {
    const at = entry.start ? position(calendar, entry.start) : null;
    if (at != null) found.push({ at, date: entry.start, kind: "entry", label: entry.title, id: entry.id });
  }
  for (const card of cards) {
    for (const item of card.items) {
      if (item.source?.kind === "scene") found.push({ at: item.from, date: item.start, kind: "scene", label: item.label, id: item.key });
    }
  }
  for (const keyframe of keyframes) {
    const at = position(calendar, keyframe.date);
    if (at != null) found.push({ at, date: keyframe.date, kind: "keyframe", label: "Keyframe", id: keyframe.id });
  }
  found.sort((a, b) => a.at - b.at || a.kind.localeCompare(b.kind) || String(a.id).localeCompare(String(b.id)));
  return found.filter((event, i) => i === 0 || !(event.at === found[i - 1].at && event.kind === found[i - 1].kind));
}

// The next event after `at` (direction 1) or the one before it (-1); null if none.
export function stepEvent(events, at, direction) {
  const eps = 1e-9;
  if (direction > 0) return events.find((e) => at == null || e.at > at + eps) || null;
  if (at == null) return null;
  for (let i = events.length - 1; i >= 0; i -= 1) if (events[i].at < at - eps) return events[i];
  return null;
}
