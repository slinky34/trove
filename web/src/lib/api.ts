/**
 * Typed API client.
 *
 * Tokens live in localStorage: Trove is same-origin in production, and a
 * cookie-based session would need CSRF handling that buys nothing here. A 401
 * triggers exactly one refresh attempt before the user is sent back to login.
 */

export interface Tokens {
  access_token: string;
  refresh_token: string;
  expires_in: number;
}

export interface User {
  id: number;
  username: string;
  display_name: string | null;
  is_admin: boolean;
}

export type MediaType = "book" | "audiobook" | "comic";

export interface Progress {
  status: string;
  percent: number;
  locator: string | null;
  page: number | null;
  audio_position_seconds: number | null;
  last_read_at: string | null;
}

export interface Item {
  id: number;
  uuid: string;
  library_id: number;
  media_type: MediaType;
  title: string;
  subtitle: string | null;
  series_id: number | null;
  series_name: string | null;
  series_index: number | null;
  authors: string[];
  narrators: string[];
  page_count: number | null;
  duration_seconds: number | null;
  has_cover: boolean;
  added_at: string;
  formats: string[];
  progress: Progress | null;
}

export interface ItemDetail extends Item {
  description: string | null;
  publisher: string | null;
  published_at: string | null;
  language: string | null;
  isbn13: string | null;
  tags: string[];
  metadata_locked: boolean;
}

export interface Library {
  id: number;
  name: string;
  path: string;
  media_type: MediaType;
  enabled: boolean;
  last_scan_at: string | null;
  item_count: number;
}

export interface Paged<T> {
  total: number;
  offset: number;
  limit: number;
  items: T[];
}

export interface ProviderField {
  name: string;
  label: string;
  secret: boolean;
  required: boolean;
  placeholder: string;
  help: string;
}

/** A metadata provider plus this instance's connection state. The UI renders
 *  whatever fields the server declares, so adding a provider needs no frontend
 *  change. */
export interface Provider {
  name: string;
  label: string;
  summary: string;
  docs_url: string;
  notes: string;
  media_types: MediaType[];
  fields: ProviderField[];
  requires_credentials: boolean;
  supports_user_accounts: boolean;
  supports_reading_sync: boolean;
  connected: boolean;
  enabled: boolean;
  account_label: string | null;
  last_verified_at: string | null;
  last_error: string | null;
  /** Credentials stored but unreadable with the configured encryption keys. */
  undecryptable: boolean;
  user_linked: boolean;
}

const ACCESS_KEY = "trove.access";
const REFRESH_KEY = "trove.refresh";

export const auth = {
  get access() {
    return localStorage.getItem(ACCESS_KEY);
  },
  get refresh() {
    return localStorage.getItem(REFRESH_KEY);
  },
  save(tokens: Tokens) {
    localStorage.setItem(ACCESS_KEY, tokens.access_token);
    localStorage.setItem(REFRESH_KEY, tokens.refresh_token);
  },
  clear() {
    localStorage.removeItem(ACCESS_KEY);
    localStorage.removeItem(REFRESH_KEY);
  },
};

/** Fired when the session is unrecoverable, so the UI can return to login. */
export const AUTH_LOST_EVENT = "trove:auth-lost";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function refreshTokens(): Promise<boolean> {
  const token = auth.refresh;
  if (!token) return false;
  const response = await fetch("/api/v1/auth/refresh", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: token }),
  });
  if (!response.ok) {
    auth.clear();
    return false;
  }
  auth.save(await response.json());
  return true;
}

export async function request<T>(
  path: string,
  init: RequestInit = {},
  retry = true,
): Promise<T> {
  const headers = new Headers(init.headers);
  if (auth.access) headers.set("Authorization", `Bearer ${auth.access}`);
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(`/api/v1${path}`, { ...init, headers });

  if (response.status === 401 && retry && (await refreshTokens())) {
    return request<T>(path, init, false);
  }
  if (response.status === 401) {
    // Refresh already failed, so the session is genuinely gone (expired, or the
    // server's secret key changed). Announce it and let App drop back to the
    // login screen. Deliberately not a reload: any in-flight request would 401
    // again after the reload and trigger another one, looping the tab.
    auth.clear();
    window.dispatchEvent(new Event(AUTH_LOST_EVENT));
    throw new ApiError(401, "Session expired");
  }
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      detail = body.detail ?? detail;
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(response.status, detail);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export const api = {
  login: (username: string, password: string) =>
    request<Tokens>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  register: (username: string, password: string) =>
    request<Tokens>("/auth/register", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  me: () => request<User>("/auth/me"),

  libraries: () => request<Library[]>("/libraries"),
  createLibrary: (body: { name: string; path: string; media_type: MediaType }) =>
    request<Library>("/libraries", { method: "POST", body: JSON.stringify(body) }),
  scanLibrary: (id: number) => request<unknown>(`/libraries/${id}/scan`, { method: "POST" }),
  browse: (path: string) =>
    request<{ path: string; parent: string | null; entries: { name: string; path: string }[] }>(
      `/libraries/browse/paths?path=${encodeURIComponent(path)}`,
    ),

  items: (params: Record<string, string | number | undefined>) => {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
      if (value !== undefined && value !== "") query.set(key, String(value));
    }
    return request<Paged<Item>>(`/items?${query}`);
  },
  item: (id: number) => request<ItemDetail>(`/items/${id}`),
  setProgress: (id: number, body: Partial<Progress> & { source?: string; status?: string }) =>
    request<Progress>(`/progress/${id}`, { method: "PUT", body: JSON.stringify(body) }),

  koboDevices: () => request<{ id: number; name: string; last_sync_at: string | null }[]>(
    "/devices/kobo",
  ),
  createKoboDevice: (name: string) =>
    request<{ id: number; name: string; sync_url: string }>("/devices/kobo", {
      method: "POST",
      body: JSON.stringify({ name }),
    }),
  deleteKoboDevice: (id: number) =>
    request<void>(`/devices/kobo/${id}`, { method: "DELETE" }),

  providers: () => request<Provider[]>("/metadata/providers"),
  testProvider: (name: string, credentials: Record<string, string>) =>
    request<{ ok: boolean; account_label: string | null; detail: string | null }>(
      `/metadata/providers/${name}/test`,
      { method: "POST", body: JSON.stringify({ credentials, enabled: true }) },
    ),
  connectProvider: (name: string, credentials: Record<string, string>, enabled = true) =>
    request<Provider>(`/metadata/providers/${name}`, {
      method: "PUT",
      body: JSON.stringify({ credentials, enabled }),
    }),
  setProviderEnabled: (name: string, enabled: boolean) =>
    request<Provider>(`/metadata/providers/${name}`, {
      method: "PATCH",
      body: JSON.stringify({ enabled }),
    }),
  disconnectProvider: (name: string) =>
    request<void>(`/metadata/providers/${name}`, { method: "DELETE" }),
  enrichLibrary: (id: number) =>
    request<{ applied: number }>(`/metadata/libraries/${id}/enrich`, { method: "POST" }),

  integrations: () =>
    request<{ provider: string; remote_username: string | null; last_error: string | null }[]>(
      "/metadata/integrations",
    ),
  linkHardcover: (access_token: string) =>
    request<unknown>("/metadata/integrations", {
      method: "PUT",
      body: JSON.stringify({ provider: "hardcover", access_token }),
    }),
};

/** The reader and <img> tags cannot send an Authorization header, so authenticated
 *  binary endpoints take the token as a query parameter instead. */
export function coverUrl(item: { id: number; has_cover: boolean }): string | null {
  if (!item.has_cover) return null;
  return `/api/v1/items/${item.id}/cover?access_token=${auth.access ?? ""}`;
}

export function fileUrl(itemId: number, fmt?: string): string {
  const query = new URLSearchParams({ access_token: auth.access ?? "" });
  if (fmt) query.set("fmt", fmt);
  return `/api/v1/items/${itemId}/file?${query}`;
}
