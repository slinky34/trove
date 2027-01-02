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
  sso_linked?: boolean;
  /** Signed in with a password an admin set: only changing it works. */
  must_change_password?: boolean;
}

export type MediaType = "book" | "audiobook" | "comic" | "podcast";

export interface Progress {
  status: string;
  percent: number;
  rating?: number | null;
  locator: string | null;
  page: number | null;
  audio_position_seconds: number | null;
  last_read_at: string | null;
  started_at?: string | null;
  finished_at?: string | null;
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
  published_at?: string | null;
  formats: string[];
  progress: Progress | null;
  /** Set when this card stands for a whole comic series (Browse all). */
  series_item_count?: number | null;
  /** Release date, on New chapters cards. */
  released_at?: string | null;
  publisher?: string | null;
  language?: string | null;
  year?: number | null;
}

export interface ItemDetail extends Item {
  description: string | null;
  publisher: string | null;
  published_at: string | null;
  language: string | null;
  isbn13: string | null;
  tags: string[];
  metadata_locked: boolean;
  chapters: Chapter[];
  enclosure_url: string | null;
  custom_fields?: Record<string, string>;
  /** In a library of your own. */
  mine?: boolean;
  /** The same book in another form (ebook ↔ audiobook). */
  editions?: { id: number; media_type: MediaType; title: string; formats: string[]; narrators: string[] }[];
  chapter_kind: "volume" | "chapter" | "special" | null;
  volume_number: number | null;
  files: { id: number; fmt: string; size_bytes: number; sequence: number; duration_seconds: number | null; missing: boolean; location?: string | null }[];
  /** You may delete it, with its files. */
  can_delete?: boolean;
}

export interface Chapter {
  title: string;
  start: number;
}

export interface AudioInfo {
  item_id: number;
  duration: number;
  tracks: { sequence: number; fmt: string; start: number; duration: number }[];
  chapters: Chapter[];
  remote_url: string | null;
}

export interface Stats {
  items: Partial<Record<MediaType, number>>;
  libraries: number;
  finished: number;
  in_progress: number;
  listened_seconds: number;
  requests: Record<string, number>;
}

export type RequestKind = "book" | "audiobook" | "manga";

export interface SearchHit {
  id: string;
  title: string;
  creator: string;
  year: string | null;
  cover: string | null;
  subtitle: string | null;
  payload: Record<string, unknown>;
}

export interface MediaRequest {
  id: number;
  kind: RequestKind;
  title: string;
  creator: string | null;
  cover_url: string | null;
  year: string | null;
  source: string | null;
  status: "pending" | "approved" | "processing" | "available" | "failed" | "declined" | "canceled";
  service: string | null;
  note: string | null;
  user_note: string | null;
  user_id: number;
  requested_by: string | null;
  created_at: string;
  /** For admins, on waiting requests: the library seems to have it. */
  in_library?: boolean;
}

export interface PodcastFeed {
  id: number;
  library_id: number;
  series_id: number | null;
  feed_url: string;
  title: string;
  author: string | null;
  description: string | null;
  image_url: string | null;
  auto_download: boolean;
  keep_latest: number;
  last_checked_at: string | null;
  last_error: string | null;
  episodes: number;
}

export interface PodcastPreview {
  title: string;
  author: string | null;
  description: string;
  image: string | null;
  episode_count: number;
  episodes: { title: string; published: string | null; duration: number | null; description: string }[];
}

export interface PodcastHit {
  title: string;
  author: string;
  feed_url: string;
  cover: string | null;
  genre: string | null;
  episodes: number | null;
}

export interface AdminUser {
  id: number;
  username: string;
  display_name: string | null;
  is_admin: boolean;
  is_active: boolean;
  auto_approve_requests: boolean;
  kosync_username: string | null;
  library_ids: number[] | null;
  permissions: Record<string, boolean>;
  blocked_tags: string[];
  chapter_libraries: number[] | null;
  must_change_password?: boolean;
  koreader_devices?: { name: string; plugin_version: string | null; last_seen_at: string | null }[];
}

/** What an account made with a sign-up link may see and do. */
export type InviteAccess = Partial<Pick<AdminUser, "library_ids" | "permissions" | "blocked_tags" | "chapter_libraries" | "auto_approve_requests">>;
export interface Invite {
  id: number;
  note: string | null;
  expires_at: string;
  used_by: string | null;
  used_at: string | null;
  account_exists: boolean;
}

export interface BookmarkRow {
  id: number;
  item_id: number;
  item_title?: string;
  series_index?: number | null;
  locator: string;
  title: string | null;
  note: string | null;
  percent: number | null;
  created_at: string;
}

export interface ActivityState {
  active: number;
  items: {
    kind: string;
    title: string;
    detail: string | null;
    progress: [number, number] | null;
    state: string;
    started: string | null;
    link: string | null;
    cover?: string | null;
    cancel?: string | null;
  }[];
  recent: { kind: string; title: string; detail: string | null; ok: boolean; finished: string | null }[];
}

export interface ReadingStats {
  since: string;
  days: { day: string; seconds: number }[];
  total_seconds: number;
  by_type_seconds: Record<string, number>;
  streak: { current: number; longest: number; active_days: number };
  finished_total: number;
  finished_by_type: Record<string, number>;
  finished_by_month: { month: string; count: number }[];
  /** What counts toward the goal: books, audiobooks, and comic series read to the end. */
  goal_by_month?: { month: string; count: number }[];
  in_progress: number;
  goal: { year: number; target: number; done: number };
  top_genres: { name: string; count: number }[];
  top_authors: { id: number; name: string; count: number }[];
  distinct_authors?: number;
  distinct_genres?: number;
  avg_pages?: number | null;
}

export interface DuplicateGroup {
  reason: string;
  items: {
    id: number;
    title: string;
    library_id: number;
    media_type: string;
    authors: string[];
    formats: string[];
    size: number;
    added_at: string | null;
    has_cover: boolean;
  }[];
}

export interface KoreaderInfo {
  kosync_url: string;
  opds_url: string;
  kosync_username: string | null;
  configured: boolean;
  plugin_url: string;
}

export type SourceSettings = Record<string, string | number | boolean | null>;

export interface SourceFollow {
  id: number;
  title: string;
  source: string;
  source_id: string;
  language: string;
  cover_url: string | null;
  folder: string;
  auto_update: boolean;
  downloaded: number;
  total: number;
  state: "idle" | "queued" | "downloading" | "error" | "reconcile";
  download_mode: "all" | "new" | "none";
  series_id: number | null;
  last_checked_at: string | null;
  last_error: string | null;
  library_id: number;
}

export interface ExtStatus {
  installed: boolean;
  enabled: boolean;
  running: boolean;
  starting: boolean;
  error: string | null;
  suggested_repo: string;
}

export interface Extension {
  pkgName: string;
  name: string;
  lang: string;
  versionName: string;
  isInstalled: boolean;
  hasUpdate: boolean;
  isObsolete: boolean;
  storeIndexUrl: string | null;
  contentWarning: string | null;
}

export function extIcon(pkg: string): string {
  return `/api/v1/sources/extensions/icon/${encodeURIComponent(pkg)}?access_token=${auth.access ?? ""}`;
}

export interface MetadataMatch {
  provider: string;
  provider_label: string | null;
  remote_id: string;
  title: string;
  subtitle: string | null;
  confidence: number;
  authors: string[];
  narrators: string[];
  artists: string[];
  description: string | null;
  cover_url: string | null;
  published_at: string | null;
  series_name: string | null;
  series_index: number | null;
  publisher: string | null;
  page_count: number | null;
  duration_seconds: number | null;
  isbn13: string | null;
  tags: string[];
}

export interface ItemEdit {
  chapter_kind?: "volume" | "chapter" | "special" | null;
  volume_number?: number | null;
  title?: string;
  subtitle?: string | null;
  description?: string | null;
  publisher?: string | null;
  language?: string | null;
  isbn13?: string | null;
  series_index?: number | null;
  series_name?: string | null;
  authors?: string[];
  narrators?: string[];
  tags?: string[];
  published_year?: number | null;
  metadata_locked?: boolean;
  custom_fields?: Record<string, string> | null;
}

export interface SeriesCard {
  id: number;
  library_id: number;
  name: string;
  status: string | null;
  item_count: number;
  read_count: number;
  unread_count: number;
  in_progress: boolean;
  percent: number;
  last_added: string | null;
  has_cover: boolean;
  official_url?: string | null;
  official_site?: string | null;
}

export interface SeriesEntry extends Item {
  kind: "volume" | "chapter" | "special";
  volume: number | null;
  number: number | null;
  read: boolean;
  streamed: boolean;
  /** A side story, extra or special (shown with a badge, kept in its place). */
  side?: boolean;
  /** The chapter's title on the publisher's site, when the official order is set. */
  official_title?: string | null;
}

export interface SeriesDetail extends SeriesCard {
  /** The library's type: "comic" for manga/manhwa; books and audiobooks list books, not chapters. */
  media_type?: string;
  /** The publisher page the chapter order comes from (WEBTOON, Tapas). */
  official_url?: string | null;
  /** Numbers absent between the first and last you have, as ranges. */
  missing?: { volumes: string[]; chapters: string[] };
  /** This user may upload chapters into this series. */
  can_upload?: boolean;
  /** In a library of your own. */
  mine?: boolean;
  description: string | null;
  writers: string[];
  artists: string[];
  genres: string[];
  publisher: string | null;
  year_start: number | null;
  year_end: number | null;
  language: string | null;
  continue_item_id: number | null;
  continue_label: string | null;
  follow: { id: number; download_mode: "all" | "new" | "none"; source: string; state: string; auto_update: boolean } | null;
  volumes: SeriesEntry[];
  chapters: SeriesEntry[];
  specials: SeriesEntry[];
}

export function seriesCoverUrl(id: number): string {
  return `/api/v1/series/${id}/cover?access_token=${auth.access ?? ""}${coverVersion ? `&v=${coverVersion}` : ""}`;
}

export interface ShelfRules {
  q?: string;
  media_types?: MediaType[];
  library_ids?: number[];
  statuses?: string[];
  tags?: string[];
  authors?: string[];
  formats?: string[];
  added_within_days?: number;
  min_rating?: number;
  year_from?: number;
  year_to?: number;
  sort?: "added" | "title" | "published";
  order?: "asc" | "desc";
}

export interface Shelf {
  id: number;
  name: string;
  description: string | null;
  icon: string | null;
  smart: boolean;
  rules: ShelfRules | null;
  shared: boolean;
  pinned: boolean;
  mine: boolean;
  count: number;
}

export interface ReviewInfo {
  status: string;
  rating: number | null;
  review: string | null;
  average: number | null;
  count: number;
  others: { user: string; rating: number | null; review: string | null; date: string }[];
}

export interface AuthorCard {
  id: number;
  name: string;
  count: number;
  has_image: boolean;
  image_v?: string;
}

export interface AuthorDetail {
  id: number;
  name: string;
  biography: string | null;
  has_image: boolean;
  image_v?: string;
  roles: string[];
  by_role?: Record<string, number[]>;
  items: Item[];
}

export interface Facets {
  tags: string[];
  formats: string[];
  publishers?: string[];
  languages?: string[];
  year_min: number | null;
  year_max: number | null;
}

export function authorImageUrl(id: number, v?: string): string {
  return `/api/v1/authors/${id}/image?access_token=${auth.access ?? ""}${v ? `&v=${v}` : ""}`;
}

export interface DropItem {
  key: string;
  name: string;
  library_id?: number | null;
  library_name?: string | null;
  kind: "book" | "audiobook" | "comic" | null;
  size: number;
  is_dir: boolean;
  title?: string;
  author?: string | null;
  series?: string | null;
}

export interface BackupFile {
  name: string;
  size: number;
  created: string;
}

export function backupUrl(name: string): string {
  return `/api/v1/backups/${encodeURIComponent(name)}?access_token=${auth.access ?? ""}`;
}

export interface Highlight {
  id: number;
  text: string | null;
  note: string | null;
  chapter: string | null;
  source: string;
  color?: string;
  locator?: string;
  percent?: number | null;
  created_at?: string;
}

export interface HighlightRow extends Highlight {
  item_id: number;
  book: string;
  authors: string[];
}

export interface SeriesLinkRow {
  id: number;
  relation: string;
  source: string;
  series_id: number | null;
  title: string | null;
  anilist_id: string | null;
  in_library: boolean;
}

export interface HighlightFilter { q?: string; source?: string; color?: string; item_id?: number }

function hlQuery(f: HighlightFilter): string {
  const p = new URLSearchParams();
  Object.entries(f).forEach(([k, v]) => v !== undefined && v !== "" && p.set(k, String(v)));
  return p.toString();
}

export interface Library {
  id: number;
  name: string;
  path: string;
  media_type: MediaType;
  enabled: boolean;
  fetch_metadata: boolean;
  icon?: string | null;
  bookdrop_path?: string | null;
  last_scan_at: string | null;
  item_count: number;
  scanning?: boolean;
  /** Personal libraries: whose it is, whether that's you, and whether everyone sees it. */
  owner?: string | null;
  mine?: boolean;
  shared?: boolean;
  /** Home screen: the server's setting, your own choice (null: none), and what that comes to. */
  show_on_home?: boolean;
  home_choice?: boolean | null;
  on_home?: boolean;
  /** How you last had this library's page. */
  my_view?: LibraryView | null;
}

export interface LibraryView {
  view?: "items" | "series";
  sort?: string;
  series_sort?: string;
  layout?: "grid" | "table";
}

export type OwnType = "book" | "comic" | "audiobook";

/** One of your own libraries (My libraries). */
export interface MyLibrary {
  id: number;
  name: string;
  media_type: OwnType;
  icon: string | null;
  shared: boolean;
  item_count: number;
  size_bytes: number;
  scanning: boolean;
  drive: {
    folder_id: string;
    folder_name: string;
    watch: boolean;
    last_sync_at: string | null;
    last_error: string | null;
    syncing: boolean;
  } | null;
}

export interface MyLibraries {
  allowed: boolean;
  libraries: MyLibrary[];
  used_bytes: number;
  limit_bytes: number | null;
}

export interface DriveStatus {
  /** The server has a Google client set up. */
  available: boolean;
  connected: boolean;
  account: string | null;
  error: string | null;
  check_minutes: number;
  /** Admins only: what to register with Google, and why this address wouldn't work. */
  redirect_uri?: string;
  problem?: string | null;
}

export interface PersonalLibrary {
  id: number;
  name: string;
  owner: string;
  media_type: OwnType;
  shared: boolean;
  item_count: number;
  size_bytes: number;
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
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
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
  const method = (init.method ?? "GET").toUpperCase();
  if (method === "PUT" || method === "PATCH") window.dispatchEvent(new Event(SAVED_EVENT));
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

/** Fired after any setting is changed on the server (PUT/PATCH), so pages can say "Saved". */
export const SAVED_EVENT = "trove:saved";

/** A server time in this device's own zone. With SQLite the server leaves the zone off; it's always UTC. */
export const asDate = (iso: string) => new Date(/(Z|[+-]\d\d:?\d\d)$/.test(iso) ? iso : `${iso}Z`);
export const localTime = (iso: string) => asDate(iso).toLocaleString();

/** Send one file as the request body. XHR rather than fetch, for upload progress. */
async function sendFile(path: string, file: File, name: string, headers: Record<string, string>, onProgress: (sent: number) => void) {
  // A long queue can outlive the sign-in, and XHR can't renew it by itself.
  await request("/me/permissions");
  return new Promise<{ name: string; size: number }>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `/api/v1${path}`);
    xhr.setRequestHeader("Authorization", `Bearer ${auth.access ?? ""}`);
    xhr.setRequestHeader("X-Filename", encodeURIComponent(name));
    for (const [k, v] of Object.entries(headers)) xhr.setRequestHeader(k, v);
    xhr.upload.onprogress = (e) => onProgress(e.loaded);
    xhr.onload = () => {
      let body: { detail?: string } = {};
      try {
        body = JSON.parse(xhr.responseText);
      } catch {
        /* not JSON */
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body as { name: string; size: number });
      else reject(new ApiError(xhr.status, body.detail || xhr.statusText || "Upload failed"));
    };
    xhr.onerror = () => reject(new ApiError(0, "The upload was cut off"));
    xhr.send(file);
  });
}

function qs(params: Record<string, string | number | boolean | undefined | null>): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") query.set(key, String(value));
  }
  return query.toString();
}

/** A font an admin added to the server, for the EPUB reader. */
export interface ReaderFont {
  id: string;
  family: string;
  weight: number;
  style: "normal" | "italic";
  format: string;
  url: string;
  size: number;
}

/** @font-face rules for the server's reader fonts. */
export function fontFaceCss(fonts: ReaderFont[], origin = ""): string {
  return fonts.map((f) =>
    `@font-face{font-family:${JSON.stringify(f.family)};src:url(${JSON.stringify(f.url.startsWith("/") ? origin + f.url : f.url)}) format(${JSON.stringify(f.format)});` +
    `font-weight:${f.weight};font-style:${f.style};font-display:swap}`).join("\n");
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
  updateLibrary: (id: number, body: { name?: string; enabled?: boolean; fetch_metadata?: boolean; show_on_home?: boolean; icon?: string | null; bookdrop_path?: string }) =>
    request<Library>(`/libraries/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteLibrary: (id: number) => request<void>(`/libraries/${id}`, { method: "DELETE" }),
  scanLibrary: (id: number) => request<unknown>(`/libraries/${id}/scan`, { method: "POST" }),
  browse: (path: string) =>
    request<{
      path: string;
      parent: string | null;
      entries: { name: string; path: string; media_file_count: number }[];
    }>(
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
  // -- media ---------------------------------------------------------------
  pageCount: (id: number) => request<{ count: number }>(`/items/${id}/pages`),
  audio: (id: number) => request<AudioInfo>(`/items/${id}/audio`),
  highlights: (id: number) => request<Highlight[]>(`/items/${id}/highlights`),
  continueItems: (params: { media_type?: MediaType; library_id?: number; limit?: number; everywhere?: boolean }) =>
    request<Item[]>(`/dashboard/continue?${qs(params)}`),
  newChapters: (params: { library_id?: number; days?: number; limit?: number }) =>
    request<Item[]>(`/dashboard/new-chapters?${qs(params)}`),
  stats: () => request<Stats>("/dashboard/stats"),

  // -- me ------------------------------------------------------------------
  preferences: () => request<Record<string, unknown>>("/me/preferences"),
  savePreferences: (body: Record<string, unknown>) =>
    request<Record<string, unknown>>("/me/preferences", { method: "PUT", body: JSON.stringify(body) }),
  keepLibraryView: (id: number, view: LibraryView) =>
    request<LibraryView>(`/me/library-views/${id}`, { method: "PATCH", body: JSON.stringify(view) }),
  /** Which libraries your own home screen shows; null goes back to the server's setting. */
  chooseHomeLibraries: (libraries: Record<number, boolean | null>) =>
    request<unknown>("/me/home-libraries", { method: "PATCH", body: JSON.stringify({ libraries }) }),
  koreader: () => request<KoreaderInfo>("/me/koreader"),
  setKoreader: (username: string, password: string) =>
    request<KoreaderInfo>("/me/koreader", { method: "PUT", body: JSON.stringify({ username, password }) }),
  clearKoreader: () => request<void>("/me/koreader", { method: "DELETE" }),
  changePassword: (current_password: string | undefined, new_password: string) =>
    request<Tokens>("/me/password", {
      method: "PUT",
      body: JSON.stringify({ current_password, new_password }),
    }),

  // -- users (admin) -------------------------------------------------------
  users: () => request<AdminUser[]>("/users"),
  createUser: (body: { username: string; password: string; is_admin?: boolean; auto_approve_requests?: boolean; library_ids?: number[] | null; permissions?: Record<string, boolean> }) =>
    request<AdminUser>("/users", { method: "POST", body: JSON.stringify(body) }),
  updateUser: (id: number, body: Partial<AdminUser> & { password?: string }) =>
    request<AdminUser>(`/users/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteUser: (id: number) => request<void>(`/users/${id}`, { method: "DELETE" }),

  invites: () => request<Invite[]>("/invites"),
  createInvite: (body: { note: string | null; expires_in_hours: number; access: InviteAccess }) =>
    request<Invite & { url: string }>("/invites", { method: "POST", body: JSON.stringify(body) }),
  deleteInvite: (id: number) => request<void>(`/invites/${id}`, { method: "DELETE" }),
  checkInvite: (token: string) => request<Invite>("/auth/invite/check", { method: "POST", body: JSON.stringify({ token }) }),
  acceptInvite: (token: string, username: string, password: string) =>
    request<Tokens>("/auth/invite/accept", { method: "POST", body: JSON.stringify({ token, username, password }) }),

  // -- podcasts ------------------------------------------------------------
  podcastSearch: (q: string) => request<PodcastHit[]>(`/podcasts/search?q=${encodeURIComponent(q)}`),
  podcastFeeds: () => request<PodcastFeed[]>("/podcasts/feeds"),
  podcastPreview: (feed_url: string) =>
    request<PodcastPreview>(`/podcasts/preview?feed_url=${encodeURIComponent(feed_url)}`),
  quickSetupInfo: () =>
    request<{ root: string; root_exists: boolean; writable: boolean; folders: { folder: string; name: string; media_type: MediaType; exists: boolean }[] }>(
      "/libraries/quick-setup",
    ),
  quickSetup: (folders?: string[]) =>
    request<{ created: string[]; existing: string[]; problems: string[] }>("/libraries/quick-setup", {
      method: "POST",
      body: JSON.stringify(folders ? { folders } : {}),
    }),
  subscribe: (body: {
    library_id?: number;
    feed_url: string;
    auto_download?: boolean;
    download?: "none" | "latest" | "all";
    download_count?: number;
  }) =>
    request<PodcastFeed>("/podcasts/feeds", { method: "POST", body: JSON.stringify(body) }),
  updateFeed: (id: number, body: { auto_download?: boolean; keep_latest?: number }) =>
    request<PodcastFeed>(`/podcasts/feeds/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  unsubscribe: (id: number) => request<void>(`/podcasts/feeds/${id}`, { method: "DELETE" }),
  refreshFeed: (id: number) =>
    request<PodcastFeed & { added: number }>(`/podcasts/feeds/${id}/refresh`, { method: "POST" }),
  downloadEpisode: (id: number) =>
    request<unknown>(`/podcasts/episodes/${id}/download`, { method: "POST" }),

  // -- requests ------------------------------------------------------------
  requestCapabilities: () =>
    request<Record<RequestKind, { search: string | null; fulfil: boolean; services?: string[] }>>(
      "/requests/capabilities",
    ),
  requestSearch: (kind: RequestKind, q: string) =>
    request<{ source: string; results: SearchHit[]; errors?: string[] }>(
      `/requests/search?${qs({ kind, q })}`,
    ),
  requests: (params: { status?: string; kind?: string; mine?: boolean } = {}) =>
    request<MediaRequest[]>(`/requests?${qs(params)}`),
  createRequest: (body: {
    kind: RequestKind;
    title: string;
    creator?: string | null;
    cover_url?: string | null;
    year?: string | null;
    source?: string | null;
    payload?: Record<string, unknown>;
    user_note?: string;
  }) => request<MediaRequest>("/requests", { method: "POST", body: JSON.stringify(body) }),
  approveRequest: (id: number) => request<MediaRequest>(`/requests/${id}/approve`, { method: "POST" }),
  declineRequest: (id: number, note?: string) =>
    request<MediaRequest>(`/requests/${id}/decline`, { method: "POST", body: JSON.stringify({ note }) }),
  setRequestStatus: (id: number, status: string) =>
    request<MediaRequest>(`/requests/${id}/status`, { method: "POST", body: JSON.stringify({ status }) }),
  cancelRequest: (id: number) => request<MediaRequest>(`/requests/${id}/cancel`, { method: "POST" }),
  deleteRequest: (id: number) => request<void>(`/requests/${id}`, { method: "DELETE" }),

  // -- built-in sources ----------------------------------------------------
  sourceSettings: () => request<SourceSettings>("/sources/settings"),
  setDownloadFolder: (key: string, path: string, makeLibrary: boolean | null) =>
    request<{ library_id: number | null; name: string; path: string; created: boolean; ask: boolean; settings: SourceSettings | null }>("/sources/download-folder", {
      method: "POST",
      body: JSON.stringify({ key, path, make_library: makeLibrary }),
    }),
  saveSourceSettings: (body: SourceSettings) =>
    request<SourceSettings>("/sources/settings", { method: "PUT", body: JSON.stringify(body) }),
  testSource: (name: string) =>
    request<{ ok: boolean; detail: string }>(`/sources/test/${name}`, { method: "POST" }),
  follows: () => request<SourceFollow[]>("/sources/follows"),
  follow: (manga_id: string) =>
    request<SourceFollow>("/sources/follows", { method: "POST", body: JSON.stringify({ manga_id }) }),
  updateFollow: (id: number, body: { auto_update?: boolean; download_mode?: "all" | "new" | "none" }) =>
    request<SourceFollow>(`/sources/follows/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  checkFollow: (id: number) => request<SourceFollow>(`/sources/follows/${id}/check`, { method: "POST" }),
  unfollow: (id: number) => request<void>(`/sources/follows/${id}`, { method: "DELETE" }),

  // -- series (Kavita-style) ---------------------------------------------------
  seriesList: (params: { library_id?: number; q?: string; sort?: string; read?: string; genre?: string; status?: string; home?: boolean; limit?: number; offset?: number }) =>
    request<Paged<SeriesCard>>(`/series?${qs(params)}`),
  seriesGenres: (library_id?: number) => request<string[]>(`/series/genres?${qs({ library_id })}`),
  seriesDetail: (id: number) => request<SeriesDetail>(`/series/${id}`),
  markSeriesRead: (id: number, read: boolean, item_ids?: number[]) =>
    request<{ updated: number }>(`/series/${id}/read`, { method: "POST", body: JSON.stringify({ read, item_ids }) }),
  updateSeries: (id: number, body: { name?: string; description?: string | null; status?: string | null }) =>
    request<SeriesDetail>(`/series/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  setSeriesCover: (id: number, url: string) =>
    request<{ ok: boolean }>(`/series/${id}/cover`, { method: "POST", body: JSON.stringify({ url }) }),
  uploadSeriesCover: (id: number, file: File) =>
    request<{ ok: boolean }>(`/series/${id}/cover`, {
      method: "POST",
      body: file,
      headers: { "Content-Type": file.type || "application/octet-stream" },
    }),
  seriesMatches: (id: number, q?: string) =>
    request<{ matches: MetadataMatch[]; errors: string[] }>(`/series/${id}/matches?${qs({ q, with_errors: true })}`),
  seriesApply: (id: number, provider: string, remote_id: string) =>
    request<SeriesDetail>(`/series/${id}/apply`, { method: "POST", body: JSON.stringify({ provider, remote_id }) }),
  editChapters: (
    id: number,
    edits: { id: number; title?: string; kind?: "volume" | "chapter" | "special"; volume: number | null; number: number | null }[],
  ) => request<SeriesDetail>(`/series/${id}/chapters`, { method: "PUT", body: JSON.stringify(edits) }),
  removeOnline: (id: number, body: { item_ids?: number[]; stop_following?: boolean }) =>
    request<{ removed: number; left: number; series_deleted: boolean }>(`/series/${id}/remove-online`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  downloadChapters: (id: number, item_ids?: number[]) =>
    request<{ queued: number }>(`/series/${id}/download`, { method: "POST", body: JSON.stringify({ item_ids }) }),

  // -- shelves, status, ratings ---------------------------------------------
  shelves: () => request<Shelf[]>("/shelves"),
  createShelf: (body: { name: string; description?: string | null; icon?: string | null; rules?: ShelfRules | null; shared?: boolean; pinned?: boolean }) =>
    request<Shelf>("/shelves", { method: "POST", body: JSON.stringify(body) }),
  updateShelf: (id: number, body: { name: string; description?: string | null; icon?: string | null; rules?: ShelfRules | null; shared?: boolean; pinned?: boolean }) =>
    request<Shelf>(`/shelves/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteShelf: (id: number) => request<void>(`/shelves/${id}`, { method: "DELETE" }),
  shelfItems: (id: number, offset = 0, limit = 60, home = false) =>
    request<Paged<Item> & { shelf: Shelf }>(`/shelves/${id}/items?offset=${offset}&limit=${limit}${home ? "&home=true" : ""}`),
  addToShelf: (id: number, item_ids: number[]) =>
    request<{ added: number }>(`/shelves/${id}/items`, { method: "POST", body: JSON.stringify({ item_ids }) }),
  removeFromShelf: (id: number, item_ids: number[]) =>
    request<{ removed: number }>(`/shelves/${id}/items`, { method: "DELETE", body: JSON.stringify({ item_ids }) }),
  itemShelves: (id: number) => request<number[]>(`/items/${id}/shelves`),
  setStatus: (item_ids: number[], body: { status?: string; rating?: number; review?: string; clear_rating?: boolean }) =>
    request<{ updated: number }>("/items/status", { method: "POST", body: JSON.stringify({ item_ids, ...body }) }),
  review: (id: number) => request<ReviewInfo>(`/items/${id}/review`),
  wantToRead: (home = false) => request<Item[]>(`/want-to-read${home ? "?home=true" : ""}`),
  /** Queue books for the Kobo: the plugin downloads them at its next sync. */
  sendToKobo: (item_ids: number[]) =>
    request<{ added: number; item_ids: number[] }>("/koreader/queue", { method: "POST", body: JSON.stringify({ item_ids }) }),
  facets: (library_id?: number) => request<Facets>(`/facets?${qs({ library_id })}`),
  authors: (params: { q?: string; role?: string; limit?: number; offset?: number } = {}) =>
    request<{ total: number; items: AuthorCard[] }>(`/authors?${qs(params)}`),
  author: (id: number) => request<AuthorDetail>(`/authors/${id}`),
  updateAuthor: (id: number, body: { name?: string; biography?: string | null }) =>
    request<AuthorDetail>(`/authors/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  lookupAuthors: (body: { author_ids?: number[]; missing?: boolean }) =>
    request<{ queued: number }>("/authors/lookup", { method: "POST", body: JSON.stringify(body) }),
  fetchAuthor: (id: number) => request<AuthorDetail>(`/authors/${id}/fetch`, { method: "POST" }),

  // -- bookdrop, send, backups ---------------------------------------------
  bookdrop: () => request<{ path: string; exists: boolean; items: DropItem[]; folders: { library_id: number; name: string; media_type: string; path: string }[] }>("/bookdrop"),
  importBookdrop: (names?: string[], overrides?: Record<string, { title?: string; author?: string }>) =>
    request<{ results: { file: string; error?: string }[] }>("/bookdrop/import", {
      method: "POST",
      body: JSON.stringify({ names, overrides }),
    }),
  deleteBookdrop: (key: string) => request<void>(`/bookdrop/${key.split("/").map(encodeURIComponent).join("/")}`, { method: "DELETE" }),
  myLibraries: () => request<MyLibraries>("/my/libraries"),
  createMyLibrary: (body: { name: string; media_type: OwnType; shared: boolean }) =>
    request<MyLibrary>("/my/libraries", { method: "POST", body: JSON.stringify(body) }),
  updateMyLibrary: (id: number, body: { name?: string; icon?: string | null; shared?: boolean }) =>
    request<MyLibrary>(`/my/libraries/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteMyLibrary: (id: number) => request<void>(`/my/libraries/${id}`, { method: "DELETE" }),
  uploadToMyLibrary: (id: number, file: File, name: string, group: string, onProgress: (sent: number) => void) =>
    sendFile(`/my/libraries/${id}/upload`, file, name, group ? { "X-Group": encodeURIComponent(group) } : {}, onProgress),
  deleteItem: (id: number) => request<void>(`/items/${id}`, { method: "DELETE" }),
  deleteMyItem: (id: number) => request<void>(`/my/items/${id}`, { method: "DELETE" }),
  deleteMySeries: (id: number) => request<void>(`/my/series/${id}`, { method: "DELETE" }),
  drive: () => request<DriveStatus>("/drive"),
  driveConnect: () => request<{ url: string }>("/drive/connect", { method: "POST", body: "{}" }),
  driveDisconnect: () => request<void>("/drive", { method: "DELETE" }),
  driveFolders: (parent: string) => request<{ id: string; name: string }[]>(`/drive/folders?${qs({ parent })}`),
  setDriveFolder: (id: number, folder_id: string) =>
    request<MyLibrary>(`/my/libraries/${id}/drive`, { method: "PUT", body: JSON.stringify({ folder_id }) }),
  watchDriveFolder: (id: number, watch: boolean) =>
    request<MyLibrary>(`/my/libraries/${id}/drive`, { method: "PATCH", body: JSON.stringify({ watch }) }),
  syncDriveFolder: (id: number) => request<{ syncing: boolean }>(`/my/libraries/${id}/drive/sync`, { method: "POST" }),
  removeDriveFolder: (id: number) => request<void>(`/my/libraries/${id}/drive`, { method: "DELETE" }),
  personalLibraries: () => request<PersonalLibrary[]>("/personal-libraries"),
  deletePersonalLibrary: (id: number) => request<void>(`/personal-libraries/${id}`, { method: "DELETE" }),
  uploadToBookdrop: (file: File, onProgress?: (sent: number) => void, libraryId?: number | null) =>
    new Promise<{ name: string; size: number; queued: boolean }>((resolve, reject) => {
      // XHR rather than fetch: upload progress events.
      const xhr = new XMLHttpRequest();
      xhr.open("POST", "/api/v1/bookdrop/upload");
      xhr.setRequestHeader("Authorization", `Bearer ${auth.access ?? ""}`);
      xhr.setRequestHeader("X-Filename", encodeURIComponent(file.name));
      if (libraryId) xhr.setRequestHeader("X-Library", String(libraryId));
      xhr.upload.onprogress = (e) => onProgress?.(e.loaded);
      xhr.onload = () => {
        let body: { detail?: string } = {};
        try {
          body = JSON.parse(xhr.responseText);
        } catch {
          /* not JSON */
        }
        if (xhr.status >= 200 && xhr.status < 300) resolve(body as { name: string; size: number; queued: boolean });
        else reject(new ApiError(xhr.status, body.detail ?? xhr.statusText));
      };
      xhr.onerror = () => reject(new ApiError(0, "Upload failed"));
      xhr.send(file);
    }),
  uploadChapters: (
    seriesId: number,
    files: File[],
    opts: { mode: "chapters" | "images"; chapter?: string; title?: string },
    onProgress?: (sent: number, total: number) => void,
  ) =>
    new Promise<{ saved: string[]; folder: string }>((resolve, reject) => {
      const form = new FormData();
      files.forEach((f) => form.append("files", f, f.name));
      form.append("mode", opts.mode);
      if (opts.chapter) form.append("chapter", opts.chapter);
      if (opts.title) form.append("title", opts.title);
      const xhr = new XMLHttpRequest();
      xhr.open("POST", `/api/v1/series/${seriesId}/upload`);
      xhr.setRequestHeader("Authorization", `Bearer ${auth.access ?? ""}`);
      xhr.upload.onprogress = (e) => onProgress?.(e.loaded, e.total);
      xhr.onload = () => {
        let body: { detail?: string } = {};
        try {
          body = JSON.parse(xhr.responseText);
        } catch {
          /* not JSON */
        }
        if (xhr.status >= 200 && xhr.status < 300) resolve(body as { saved: string[]; folder: string });
        else reject(new ApiError(xhr.status, body.detail ?? xhr.statusText));
      };
      xhr.onerror = () => reject(new ApiError(0, "Upload failed"));
      xhr.send(form);
    }),
  importOpml: (file: File) =>
    request<{ queued: number }>("/podcasts/opml", { method: "POST", body: file, headers: { "Content-Type": "text/xml" } }),
  fonts: () => request<ReaderFont[]>("/fonts"),
  addFonts: (files: File[], family?: string) => {
    const form = new FormData();
    files.forEach((f) => form.append("files", f, f.name));
    if (family) form.append("family", family);
    return request<ReaderFont[]>("/fonts", { method: "POST", body: form });
  },
  editFont: (id: string, body: { family?: string; weight?: number; style?: "normal" | "italic" }) =>
    request<ReaderFont>(`/fonts/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteFont: (id: string) => request<void>(`/fonts/${id}`, { method: "DELETE" }),
  opmlUrl: () => `/api/v1/podcasts/opml?access_token=${auth.access ?? ""}`,
  ssoConfig: () => request<{ enabled: boolean; name: string; only: boolean }>("/auth/oidc/config"),
  ssoLink: () => request<{ url: string }>("/auth/oidc/link", { method: "POST" }),
  ssoUnlink: () => request<void>("/auth/oidc/link", { method: "DELETE" }),
  ssoSettings: () => request<SsoSettings>("/auth/oidc/settings"),
  saveSsoSettings: (body: Record<string, unknown>) =>
    request<SsoSettings>("/auth/oidc/settings", { method: "PUT", body: JSON.stringify(body) }),
  ssoTest: (issuer: string) =>
    request<{ ok: boolean; detail: string }>("/auth/oidc/test", { method: "POST", body: JSON.stringify({ issuer }) }),
  bookmarks: (itemId: number) => request<BookmarkRow[]>(`/items/${itemId}/bookmarks`),
  seriesBookmarks: (seriesId: number) => request<BookmarkRow[]>(`/series/${seriesId}/bookmarks`),
  addBookmark: (itemId: number, body: { locator: string; title?: string; note?: string; percent?: number }) =>
    request<BookmarkRow>(`/items/${itemId}/bookmarks`, { method: "POST", body: JSON.stringify(body) }),
  editBookmark: (id: number, body: { title?: string; note?: string }) =>
    request<BookmarkRow>(`/bookmarks/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteBookmark: (id: number) => request<void>(`/bookmarks/${id}`, { method: "DELETE" }),
  history: (limit = 60) =>
    request<{ day: string; seconds: number; item_id: number; title: string; media_type: string; series_id: number | null; percent: number | null }[]>(
      `/stats/history?limit=${limit}`,
    ),
  seriesZipUrl: (id: number) => `/api/v1/series/${id}/zip?access_token=${auth.access ?? ""}`,
  allHighlights: (f: HighlightFilter = {}) => request<HighlightRow[]>(`/highlights?${hlQuery(f)}`),
  homeHighlights: () => request<HighlightRow[]>("/highlights?home=true"),
  highlightsExportUrl: (format: "markdown" | "csv" | "json", f: HighlightFilter = {}) =>
    `/api/v1/highlights/export?format=${format}&${hlQuery(f)}&access_token=${auth.access ?? ""}`,
  addHighlight: (itemId: number, body: { locator: string; text: string; note?: string | null; chapter?: string | null; color?: string; percent?: number }) =>
    request<Highlight>(`/items/${itemId}/highlights`, { method: "POST", body: JSON.stringify(body) }),
  editHighlight: (id: number, body: { note?: string | null; color?: string }) =>
    request<unknown>(`/bookmarks/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  sendToReadwise: () => request<{ sent: number }>("/highlights/readwise", { method: "POST" }),
  importCbl: (file: File) =>
    request<{ shelf_id: number; name: string; total: number; matched: number; missing: { series: string; number: string; year: string | null }[] }>(
      "/shelves/import-cbl", { method: "POST", body: file, headers: { "Content-Type": "application/xml" } }),
  setOfficialOrder: (id: number, url: string) =>
    request<{ site: string; official: number; matched: number; side_stories: number; unmatched: string[]; partial_of?: number | null }>(
      `/series/${id}/official-order`, { method: "POST", body: JSON.stringify({ url }) }),
  clearOfficialOrder: (id: number) => request<void>(`/series/${id}/official-order`, { method: "DELETE" }),
  mergeSeries: (id: number, other_id: number) =>
    request<{ moved: number; replaced_online: number }>(`/series/${id}/merge`, { method: "POST", body: JSON.stringify({ other_id }) }),
  seriesLinks: (id: number) => request<SeriesLinkRow[]>(`/series/${id}/links`),
  addSeriesLink: (id: number, target_id: number, relation: string) =>
    request<{ id: number }>(`/series/${id}/links`, { method: "POST", body: JSON.stringify({ target_id, relation }) }),
  deleteSeriesLink: (id: number, linkId: number) => request<void>(`/series/${id}/links/${linkId}`, { method: "DELETE" }),
  lookupSeriesLinks: (id: number) => request<{ found: number }>(`/series/${id}/links/lookup`, { method: "POST" }),
  yearInReview: (year: number) => request<YearReview>(`/stats/year/${year}`),
  reorderShelf: (id: number, item_ids: number[]) =>
    request<{ ordered: number }>(`/shelves/${id}/order`, { method: "PUT", body: JSON.stringify({ item_ids }) }),
  notificationsTest: () => request<{ ok: boolean; detail: string }>("/notifications/test", { method: "POST" }),
  libraryHealth: () =>
    request<{
      missing_files: { path: string; item_id: number; title: string }[];
      no_cover: { item_id: number; title: string }[];
      no_metadata: { item_id: number; title: string }[];
      empty_series: { series_id: number; name: string }[];
      stuck_requests: { id: number; title: string; since: string | null }[];
      series_gaps?: { series_id: number; name: string; volumes: string[]; chapters: string[] }[];
    }>("/library-health"),
  cleanLibrary: (body: { missing_files?: boolean; empty_series?: boolean }) =>
    request<{ missing_files: number; empty_series: number }>("/library-health/clean", { method: "POST", body: JSON.stringify(body) }),
  anilist: () =>
    request<{ connected: boolean; username?: string; last_sync_at?: string | null; last_error?: string | null }>("/me/anilist"),
  setAnilist: (token: string) =>
    request<{ connected: boolean; username?: string }>("/me/anilist", { method: "PUT", body: JSON.stringify({ token }) }),
  deleteAnilist: () => request<void>("/me/anilist", { method: "DELETE" }),
  feedLink: (itemId: number) => request<{ url: string }>(`/items/${itemId}/feed-link`),
  resetFeeds: () => request<{ reset: boolean }>("/me/feeds/reset", { method: "POST" }),
  activity: () => request<ActivityState>("/activity"),
  convertOptions: (id: number) =>
    request<{ targets: string[]; capabilities: Record<string, boolean> }>(`/items/${id}/convert`),
  convertItem: (id: number, to: string) =>
    request<{ started: boolean }>(`/items/${id}/convert`, { method: "POST", body: JSON.stringify({ to }) }),
  about: () =>
    request<{
      version: string;
      changelog: string;
      repo: string;
      latest: { version: string; url: string | null; published_at: string | null; newer: boolean } | null;
    }>("/about"),
  cancelScan: (libraryId: number) => request<{ cancelling: boolean }>(`/libraries/${libraryId}/scan/cancel`, { method: "POST" }),
  koreaderOverview: () => request<KoreaderOverview>("/koreader/overview"),
  editKoreaderDevice: (id: number, body: { name?: string; retired?: boolean }) =>
    request<{ ok: boolean }>(`/koreader/devices/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  saveKoreaderSettings: (body: Partial<KoreaderPrefs>) =>
    request<KoreaderPrefs>("/koreader/settings", { method: "PUT", body: JSON.stringify(body) }),
  refreshMetadata: (item_ids: number[]) =>
    request<{ queued: number }>("/metadata/items/refresh-metadata", { method: "POST", body: JSON.stringify({ item_ids }) }),
  cancelActivity: (path: string) => request<{ cancelling?: boolean; status?: string; note?: string | null }>(path, { method: "POST" }),
  findMissingCovers: () => request<{ started: boolean }>("/library-health/covers", { method: "POST" }),
  readingStats: (days = 365) => request<ReadingStats>(`/stats?days=${days}`),
  duplicates: () => request<DuplicateGroup[]>("/duplicates"),
  mergeDuplicates: (keep: number, remove: number[]) =>
    request<{ kept: number; files_moved: number }>("/duplicates/merge", { method: "POST", body: JSON.stringify({ keep, remove }) }),
  koreaderDevicePlugin: async (name: string) => {
    const r = await fetch("/api/v1/koreader/plugin/device", {
      method: "POST",
      headers: { Authorization: `Bearer ${auth.access ?? ""}`, "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    if (!r.ok) {
      let detail = r.statusText;
      try {
        detail = (await r.json()).detail ?? detail;
      } catch {
        /* not JSON */
      }
      throw new ApiError(r.status, detail);
    }
    return r.blob();
  },
  apiKeys: () => request<ApiKeyRow[]>("/me/api-keys"),
  createApiKey: (name: string, expires_days?: number, scope: { read_only?: boolean; library_ids?: number[] | null } = {}) =>
    request<ApiKeyRow & { key: string }>("/me/api-keys", { method: "POST", body: JSON.stringify({ name, expires_days, ...scope }) }),
  revokeApiKey: (id: number) => request<void>(`/me/api-keys/${id}`, { method: "DELETE" }),
  myPermissions: () => request<{ permissions: Record<string, boolean>; library_ids: number[] | null }>("/me/permissions"),
  sendItem: (id: number, email?: string) =>
    request<{ sent_to: string; format: string }>(`/items/${id}/send`, { method: "POST", body: JSON.stringify({ email }) }),
  emailTest: () => request<{ ok: boolean; detail: string }>("/email/test", { method: "POST" }),
  backups: () => request<BackupFile[]>("/backups"),
  createBackup: () => request<{ name: string; size: number }>("/backups", { method: "POST" }),
  deleteBackup: (name: string) => request<void>(`/backups/${encodeURIComponent(name)}`, { method: "DELETE" }),

  // -- metadata -------------------------------------------------------------
  itemMatches: (id: number, params: { q?: string; author?: string; provider?: string; providers?: string; isbn?: string } = {}) =>
    request<{ matches: MetadataMatch[]; errors: string[]; sources?: { name: string; label: string; count: number; searched: boolean }[] }>(
      `/metadata/items/${id}/matches?${qs({ ...params, with_errors: true })}`),
  applyMatch: (id: number, provider: string, remote_id: string, mode: "replace" | "fill" = "replace") =>
    request<MetadataMatch>(`/metadata/items/${id}/apply`, {
      method: "POST",
      body: JSON.stringify({ provider, remote_id, mode }),
    }),
  autofill: (id: number, params: { q?: string; author?: string; providers?: string } = {}) =>
    request<{ filled_from: string[] }>(`/metadata/items/${id}/autofill?${qs(params)}`, { method: "POST" }),
  refreshItem: (id: number) => request<MetadataMatch>(`/metadata/items/${id}/refresh`, { method: "POST" }),
  updateItem: (id: number, body: ItemEdit) =>
    request<ItemDetail>(`/items/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  setCoverUrl: (id: number, url: string) =>
    request<{ ok: boolean }>(`/items/${id}/cover`, { method: "POST", body: JSON.stringify({ url }) }),
  uploadCover: (id: number, file: File) =>
    request<{ ok: boolean }>(`/items/${id}/cover`, {
      method: "POST",
      body: file,
      headers: { "Content-Type": file.type || "application/octet-stream" },
    }),
  refreshLibraryMetadata: (id: number, onlyMissing = false) =>
    request<{ queued: boolean }>(`/metadata/libraries/${id}/refresh?only_missing=${onlyMissing}`, {
      method: "POST",
    }),

  // -- manga extensions -----------------------------------------------------
  extStatus: () => request<ExtStatus>("/sources/extensions/status"),
  extEnable: (enabled: boolean) =>
    request<{ enabled: boolean; running: boolean }>("/sources/extensions/enable", {
      method: "POST",
      body: JSON.stringify({ enabled }),
    }),
  extRepos: () => request<{ name: string; indexUrl: string }[]>("/sources/extensions/repos"),
  extAddRepo: (url: string) =>
    request<{ name: string; indexUrl: string }>("/sources/extensions/repos", {
      method: "POST",
      body: JSON.stringify({ url }),
    }),
  extRemoveRepo: (url: string) =>
    request<void>(`/sources/extensions/repos?url=${encodeURIComponent(url)}`, { method: "DELETE" }),
  extensions: (refresh = false) => request<Extension[]>(`/sources/extensions${refresh ? "?refresh=true" : ""}`),
  extChange: (pkg: string, action: "install" | "update" | "uninstall") =>
    request<Extension>(`/sources/extensions/${encodeURIComponent(pkg)}/${action}`, { method: "POST" }),


  lookupChapters: (id: number, asin?: string) =>
    request<{ chapters: Chapter[]; runtime: number; accurate: boolean; asin: string; duration: number | null; mismatch: boolean }>(
      `/items/${id}/chapters/lookup?${qs({ asin })}`),
  saveChapters: (id: number, chapters: Chapter[]) =>
    request<{ chapters: Chapter[] }>(`/items/${id}/chapters`, { method: "PUT", body: JSON.stringify(chapters) }),
  writeAudioTags: (id: number) => request<{ written: number }>(`/items/${id}/write-tags`, { method: "POST" }),
  mergeAudiobook: (id: number) => request<{ queued: boolean }>(`/items/${id}/merge`, { method: "POST" }),
  sessions: (itemId?: number) =>
    request<{ id: number; item_id: number; title: string; media_type: string; device: string | null; started_at: string;
      ended_at: string; seconds: number; start_position: number | null; end_position: number | null }[]>(
      `/progress/sessions/recent?${qs({ item_id: itemId, limit: 50 })}`),
  importFrom: (source: string, fields: Record<string, string>, dry_run: boolean, user_id?: number) =>
    request<{
      matched: number; books_seen: number; progress: number; finished: number; bookmarks: number;
      shelves: number; ratings: number; unmatched: string[]; unmatched_count: number; dry_run: boolean;
    }>(`/tools/import/${source}`, { method: "POST", body: JSON.stringify({ fields, dry_run, user_id }) }),
  metadataSources: (libraryId: number) =>
    request<{
      custom: boolean;
      fill_gaps: boolean;
      default: string[];
      sources: { name: string; label: string; summary: string; used: boolean; available: boolean }[];
    }>(`/libraries/${libraryId}/metadata-sources`),
  saveMetadataSources: (libraryId: number, order: string[] | null, fill_gaps: boolean) =>
    request<unknown>(`/libraries/${libraryId}/metadata-sources`, { method: "PUT", body: JSON.stringify({ order, fill_gaps }) }),
  trackers: () => request<Tracker[]>("/tracking"),
  connectTracker: (provider: string, fields: Record<string, string>) =>
    request<Tracker>(`/tracking/${provider}`, { method: "PUT", body: JSON.stringify({ fields }) }),
  updateTracker: (provider: string, body: { sync?: boolean; library_ids?: number[] | null }) =>
    request<Tracker>(`/tracking/${provider}`, { method: "PATCH", body: JSON.stringify(body) }),
  disconnectTracker: (provider: string) => request<void>(`/tracking/${provider}`, { method: "DELETE" }),
  syncTrackerNow: (provider: string) =>
    request<{ checked: number; sent: number; skipped: number; failed: number }>(`/tracking/${provider}/sync`, { method: "POST" }),
  itemTracking: (id: number) => request<{ excluded: boolean; by_series: boolean }>(`/items/${id}/tracking`),
  setItemTracking: (id: number, excluded: boolean) =>
    request<{ excluded: boolean }>(`/items/${id}/tracking`, { method: "PUT", body: JSON.stringify({ excluded }) }),
  seriesTracking: (id: number) => request<{ excluded: boolean }>(`/series/${id}/tracking`),
  setSeriesTracking: (id: number, excluded: boolean) =>
    request<{ excluded: boolean }>(`/series/${id}/tracking`, { method: "PUT", body: JSON.stringify({ excluded }) }),
};

/** The reader and <img> tags cannot send an Authorization header, so authenticated
 *  binary endpoints take the token as a query parameter instead. */
/** Bumped after a cover change so browsers drop the cached image. */
let coverVersion = Number(sessionStorage.getItem("trove.coverv") || 0);
export function bustCovers() {
  coverVersion += 1;
  sessionStorage.setItem("trove.coverv", String(coverVersion));
}

export function coverUrl(item: { id: number; has_cover: boolean }): string | null {
  if (!item.has_cover) return null;
  return `/api/v1/items/${item.id}/cover?access_token=${auth.access ?? ""}${coverVersion ? `&v=${coverVersion}` : ""}`;
}

export function fileUrl(itemId: number, fmt?: string): string {
  const query = new URLSearchParams({ access_token: auth.access ?? "" });
  if (fmt) query.set("fmt", fmt);
  return `/api/v1/items/${itemId}/file?${query}`;
}

export function pageUrl(itemId: number, index: number): string {
  return `/api/v1/items/${itemId}/pages/${index}?access_token=${auth.access ?? ""}`;
}

/** Covers served by Trove itself need the token; external ones pass through. */
export function hitCover(url: string | null): string | null {
  if (!url) return null;
  if (url.startsWith("/api/v1/")) return `${url}${url.includes("?") ? "&" : "?"}access_token=${auth.access ?? ""}`;
  // MangaDex's image host refuses browser hotlinks; Trove proxies its covers.
  if (url.startsWith("https://uploads.mangadex.org/")) {
    return `/api/v1/sources/cover?url=${encodeURIComponent(url)}&access_token=${auth.access ?? ""}`;
  }
  return url;
}

/** Author names as people want to see them: each once, without credits like
 *  "Vitruvian Sound NYC - producer" that audiobook tags mix in. */
export function cleanAuthors(authors: string[]): string[] {
  const seen = new Set<string>();
  const names: string[] = [];
  for (const raw of authors) {
    if (/\s[-–]\s*(producer|publisher|editor|translator|narrator)\b|\((producer|publisher|narrator)\)/i.test(raw)) continue;
    const name = raw.replace(/\s*[-–(].*$/, "").trim();
    if (name && !seen.has(name.toLowerCase())) { seen.add(name.toLowerCase()); names.push(name); }
  }
  return names;
}

/** At most two names, then "+N". */
export function byline(authors: string[]): string {
  const names = cleanAuthors(authors);
  return names.length > 2 ? `${names.slice(0, 2).join(", ")} +${names.length - 2}` : names.join(", ");
}

export function formatDuration(seconds: number | null | undefined): string {
  if (!seconds || seconds < 0) return "0:00";
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = Math.floor(seconds % 60);
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}` : `${m}:${String(s).padStart(2, "0")}`;
}

export interface ApiKeyRow {
  read_only?: boolean;
  library_ids?: number[] | null;
  id: number;
  name: string;
  prefix: string;
  created_at: string;
  last_used_at: string | null;
  expires_at: string | null;
}

export interface Tracker {
  provider: string;
  label: string;
  note: string;
  experimental: boolean;
  media: string[];
  fields: string[];
  connected: boolean;
  username: string | null;
  sync: boolean;
  library_ids: number[] | null;
  last_sync_at: string | null;
  last_error: string | null;
}

/** `id` is the library's; null for a book that's only in the reading log, which has `log_id`. */
export interface YearCard { id: number | null; log_id?: number; cover?: string | null; title: string; media_type: MediaType; authors: string[]; has_cover: boolean }
export interface YearReview {
  year: number;
  seconds: number;
  active_days: number;
  books_finished: number;
  audiobooks_finished: number;
  comics_finished: number;
  pages_read: number;
  seconds_listened: number;
  goal: { target: number; done: number };
  busiest_month: number | null;
  by_month_seconds: number[];
  by_weekday_seconds: number[];
  top_authors: { name: string; count: number }[];
  top_series: { name: string; count: number }[];
  first: YearCard | null;
  last: YearCard | null;
  longest: (YearCard & { pages: number }) | null;
  top_rated: YearCard[];
  finished: YearCard[];
  achievements: { id: string; title: string; how: string; earned: boolean }[];
}

export interface KoreaderPrefs { hide_audiobooks: boolean; folder: "flat" | "author" | "series"; file: "title" | "index_title" | "author_title"; library_folders: Record<string, string> }
export interface KoreaderOverview {
  username: string;
  login_set: boolean;
  last_sync: number | null;
  synced_books: number;
  matched_books: number;
  unmatched_books: number;
  highlights: number;
  reading_events: number;
  latest_plugin: string;
  settings: KoreaderPrefs;
  devices: { id: number; name: string; model: string | null; plugin_version: string | null; up_to_date: boolean;
    last_seen_at: string | null; last_book: string | null; retired: boolean; synced_books: number }[];
}

export interface SsoSettings {
  enabled: boolean;
  values: {
    oidc_provider: string; oidc_issuer: string; oidc_client_id: string; oidc_client_secret: boolean;
    oidc_name: string; oidc_scopes: string; oidc_auto_register: boolean; oidc_admin_group: string; oidc_only: boolean;
    auth_proxy_header: string; auth_proxy_trusted: string; auth_proxy_name_header: string;
    auth_proxy_groups_header: string; auth_proxy_admin_group: string; auth_proxy_auto_register: boolean;
  };
  source: Record<string, "saved" | "env" | "default">;
  redirect_uri: string;
  external_url: string;
  external_url_is_default: boolean;
}
