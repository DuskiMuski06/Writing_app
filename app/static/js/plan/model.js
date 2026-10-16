// Reading a story plan's data (see app/plans.py): numbers from the order, an
// index by id, the order in story time, and the words a scene is read out with.
// Pure: no DOM, no requests.
import { formatDate, position } from "../calendar.js";

export const chapterLabel = (chapter, index) => chapter.title ? `Chapter ${index + 1}: ${chapter.title}` : `Chapter ${index + 1}`;
export const sceneNumber = (chapterIndex, sceneIndex) => `${chapterIndex + 1}.${sceneIndex + 1}`;
export const sceneTitle = (scene) => scene.title || "Untitled scene";
export const PRESENT_SHOWN = 4;  // cards present shown as marks; the rest are "+n"

// A chapter's written words (manuscript), for a heading: "" when it has none yet,
// "1,234 words", or "1,234 / 3,000 words" with a target.
export function writtenWords(manuscript, chapterId) {
  const row = manuscript?.chapters?.[chapterId];
  if (!row) return "";
  const words = (row.words || 0).toLocaleString();
  return row.target ? `${words} / ${row.target.toLocaleString()} words` : `${words} ${row.words === 1 ? "word" : "words"}`;
}

// Every card id a plan's scenes name, in any role (some may no longer exist).
export function namedCards(doc) {
  const ids = new Set();
  for (const chapter of doc.data.chapters) {
    for (const scene of chapter.scenes) {
      if (scene.pov) ids.add(scene.pov);
      if (scene.place) ids.add(scene.place);
      for (const id of scene.cards) ids.add(id);
    }
  }
  return [...ids];
}

// { scenes: id -> {scene, chapter, c, s}, chapters: id -> {chapter, c}, count }
export function indexPlan(data) {
  const scenes = new Map();
  const chapters = new Map();
  data.chapters.forEach((chapter, c) => {
    chapters.set(chapter.id, { chapter, c });
    chapter.scenes.forEach((scene, s) => scenes.set(scene.id, { scene, chapter, c, s }));
  });
  return { scenes, chapters, count: scenes.size };
}

// Is this status one of the plan's? A removed one stays on its scenes as "other".
export const isKnownStatus = (data, status) => data.statuses.includes(status);

// The status filter's key for a scene: its status, or "" for one not in the list.
export const statusKey = (data, scene) => isKnownStatus(data, scene.status) ? scene.status : "";

// Scenes in story time: dated ones by start date (telling order breaks ties),
// then the undated ones in telling order. Each item is an index entry.
export function storyOrder(data, calendar) {
  const dated = [];
  const undated = [];
  data.chapters.forEach((chapter, c) => chapter.scenes.forEach((scene, s) => {
    const at = scene.start ? position(calendar, scene.start) : null;
    (at === null || at === undefined ? undated : dated).push({ scene, chapter, c, s, at });
  }));
  dated.sort((a, b) => a.at - b.at || a.c - b.c || a.s - b.s);
  return { dated, undated };
}

// "Year 12" or "Year 12 – Year 14"; "" when undated.
export function whenText(calendar, scene) {
  if (!scene.start) return "";
  return scene.end ? `${formatDate(calendar, scene.start)} – ${formatDate(calendar, scene.end)}` : formatDate(calendar, scene.start);
}

const list = (names) => names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;

// What a screen reader hears for a scene: "3.2 Arrival. Drafted. POV Ada. At
// Varn. With Ilan, Kira and 3 more. Year 12 to Year 14."
export function sceneSpoken(store, calendar, data, { scene, c, s }) {
  const title = (id) => store.getDoc("card", id)?.title || "unknown card";
  const parts = [`${sceneNumber(c, s)} ${sceneTitle(scene)}`];
  if (scene.status) parts.push(isKnownStatus(data, scene.status) ? scene.status : `${scene.status} (other status)`);
  if (scene.pov) parts.push(`POV ${title(scene.pov)}`);
  if (scene.place) parts.push(`At ${title(scene.place)}`);
  if (scene.cards.length) {
    const names = scene.cards.slice(0, PRESENT_SHOWN).map(title);
    if (scene.cards.length > PRESENT_SHOWN) names.push(`${scene.cards.length - PRESENT_SHOWN} more`);
    parts.push(`With ${list(names)}`);
  }
  const when = whenText(calendar, scene);
  if (when) parts.push(when.replace(" – ", " to "));
  return `${parts.join(". ")}.`;
}
