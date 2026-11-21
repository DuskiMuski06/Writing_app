// JSON calls to /api. Errors carry the HTTP status and the server's detail so
// callers can tell a conflict (409) or validation error (422) from a network fault.

export class ApiError extends Error {
  constructor(status, detail) {
    // The message is something a person can read: the server's text, or the first
    // of its field errors ("A document needs a name."), before a bare status code.
    const first = detail?.errors && Object.values(detail.errors)[0];
    super(typeof detail === "string" ? detail : first || detail?.message || `Request failed (${status})`);
    this.status = status;
    this.detail = detail;
  }
}

// A read taken back (`signal` aborted) rejects with this, never with half an answer.
function cancelled() {
  const error = new ApiError(0, "Cancelled.");
  error.aborted = true;
  return error;
}

async function request(method, url, body, signal = undefined) {
  const options = { method, headers: { Accept: "application/json" }, signal };
  if (body instanceof FormData) {
    options.body = body;
  } else if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(url, options);
  } catch (error) {
    if (signal?.aborted) throw cancelled();
    throw new ApiError(0, "Can't reach the server.");
  }
  if (response.status === 204) return null;
  const data = await response.json().catch(() => null);
  if (signal?.aborted) throw cancelled();
  if (!response.ok) throw new ApiError(response.status, data?.detail ?? response.statusText);
  return data;
}

export const api = {
  get: (url) => request("GET", url),
  post: (url, body) => request("POST", url, body),
  patch: (url, body) => request("PATCH", url, body),
  put: (url, body) => request("PUT", url, body),
  delete: (url, body) => request("DELETE", url, body),
};

/**
 * `api` with its reads tied to `signal`: aborting it takes back the reads made
 * through this object only (an embedded view's own, spec 13). Writes are never
 * taken back, and nothing shared (the store, the map library) goes through it.
 */
export function readsWith(signal) {
  return { ...api, get: (url) => request("GET", url, undefined, signal) };
}

export const urls = {
  world: (w) => `/api/worlds/${encodeURIComponent(w)}`,
  documents: (w) => `/api/worlds/${encodeURIComponent(w)}/documents`,
  cards: (w) => `/api/worlds/${encodeURIComponent(w)}/cards`,
  card: (w, c) => `/api/worlds/${encodeURIComponent(w)}/cards/${encodeURIComponent(c)}`,
  languages: (w) => `/api/worlds/${encodeURIComponent(w)}/languages`,
  language: (w, l) => `/api/worlds/${encodeURIComponent(w)}/languages/${encodeURIComponent(l)}`,
  words: (w, l) => `/api/worlds/${encodeURIComponent(w)}/languages/${encodeURIComponent(l)}/words`,
  image: (w, c, i, thumb = false) =>
    `/worlds/${encodeURIComponent(w)}/cards/${encodeURIComponent(c)}/images/${encodeURIComponent(i)}${thumb ? "?thumb=1" : ""}`,
};
