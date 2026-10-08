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

async function request(method, url, body) {
  const options = { method, headers: { Accept: "application/json" } };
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
    throw new ApiError(0, "Can't reach the server.");
  }
  if (response.status === 204) return null;
  const data = await response.json().catch(() => null);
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
