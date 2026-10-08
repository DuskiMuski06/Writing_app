// Uploaded fonts in the browser: each language's font is registered with the
// FontFace API under its own family name, which includes the file's id, so
// replacing a font never shows the old one from a cache.
//
// Entries: {family, state: "loading" | "ready" | "error", ready: Promise<boolean>}.
// Words show the Latin spelling until `ready` resolves.

const faces = new Map();  // family -> entry

export function fontFamily(languageId, font) {
  return `wb-lang-${languageId}-${font.id}`;
}

export function fontUrl(worldId, languageId, font) {
  return `/worlds/${encodeURIComponent(worldId)}/languages/${encodeURIComponent(languageId)}/files/${encodeURIComponent(font.file)}`;
}

function register(family, source) {
  if (faces.has(family)) return faces.get(family);
  const entry = { family, state: "loading", ready: null };
  let face;
  try {
    face = new FontFace(family, source);
  } catch {
    entry.state = "error";
    entry.ready = Promise.resolve(false);
    faces.set(family, entry);
    return entry;
  }
  document.fonts.add(face);
  entry.ready = face.load().then(
    () => {
      entry.state = "ready";
      return true;
    },
    () => {
      // The browser refused it (damaged, or its sanitiser rejected a table).
      entry.state = "error";
      document.fonts.delete(face);
      return false;
    },
  );
  faces.set(family, entry);
  return entry;
}

/** A language's uploaded font, loading (once) from the server. */
export function loadFont(worldId, languageId, font) {
  return register(fontFamily(languageId, font), `url("${fontUrl(worldId, languageId, font)}")`);
}

/** A font picked on the create form, from its bytes, before anything is uploaded. */
export function loadFontData(key, buffer) {
  return register(`wb-preview-${key}`, buffer);
}
