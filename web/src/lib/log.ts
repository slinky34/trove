/** The reading log: every book you read, in Trove or not, and what you made of it. */
import type { CSSProperties } from "react";

import { auth, request, type YearCard } from "./api";

export type LogFormat = "paper" | "ebook" | "audiobook";
export type LogShelf = "all" | "reading" | "next" | "want" | "finished" | "stopped";

export interface LogBook {
  /** Null for a library book nothing has been said about yet. */
  id: number | null;
  /** Null for a book Trove doesn't have. */
  item_id: number | null;
  format: LogFormat;
  title: string;
  authors: string[];
  series_name: string | null;
  series_index: number | null;
  genres: string[];
  isbn13: string | null;
  published_year: number | null;
  page_count: number | null;
  duration_seconds: number | null;
  cover: string | null;
  status: string;
  percent: number;
  page: number | null;
  rating: number | null;
  review: string | null;
  notes: string | null;
  moods: string[];
  pace: string | null;
  driven: string | null;
  traits: Record<string, string>;
  warnings: Record<string, string>;
  next: boolean;
  started_on: string | null;
  finished_on: string | null;
}

export interface LogRead { id: number; started_on: string | null; ended_on: string | null; outcome: "reading" | "finished" | "abandoned" }
export interface LogEntry { id: number; at: string; percent: number | null; page: number | null; note: string | null }
export interface LogFull extends LogBook {
  reads: LogRead[];
  journal: LogEntry[];
  in_library: { item_id: number; title: string; authors: string[]; media_type: string }[];
}

export interface LogList { total: number; counts: Record<LogShelf, number>; years: number[]; items: LogBook[] }

export interface LogOptions {
  moods: string[];
  paces: string[];
  driven: string[];
  traits: { key: string; label: string }[];
  answers: string[];
  warnings: string[];
  warning_levels: string[];
}

export interface LogMatch {
  title: string;
  authors: string[];
  isbn13?: string | null;
  page_count?: number | null;
  duration_seconds?: number | null;
  published_year?: number | null;
  series_name?: string | null;
  series_index?: number | null;
  genres?: string[];
  cover_url?: string | null;
}
export interface LogSearch {
  library: { item_id: number; title: string; authors: string[]; media_type: string; cover: string | null }[];
  matches: LogMatch[];
  problem: string | null;
}

/** What can be changed. Only what's sent changes; null takes it back. */
export type LogChange = Partial<Pick<LogBook, "status" | "rating" | "review" | "notes" | "moods" | "pace" | "driven" | "traits" | "warnings" | "next"
  | "page_count" | "page" | "percent" | "started_on" | "finished_on" | "title" | "authors" | "format" | "published_year" | "series_name" | "series_index">>;

export interface Goals {
  year: number;
  books: { target: number; done: number };
  pages: { target: number; done: number };
  hours: { target: number; done: number };
}

type Tally = { name: string; count: number }[];
export interface LogCharts {
  year: number | null;
  years: number[];
  finished: number;
  rereads: number;
  abandoned: number;
  pages: number;
  listened_hours: number;
  average_rating: number | null;
  average_pages: number | null;
  average_days: number | null;
  by_month: { month: number; books: number; pages: number }[];
  by_year: { year: number; count: number }[];
  moods: Tally;
  pace: Tally;
  driven: Tally;
  formats: Tally;
  lengths: Tally;
  ratings: { rating: number; count: number }[];
  genres: Tally;
  authors: Tally;
  goals: Goals;
}

export interface ImportReport {
  dry_run: boolean;
  books: number;
  in_library: number;
  elsewhere: number;
  already: number;
  finished: number;
  want: number;
  ratings: number;
  reviews: number;
  examples: string[];
}

const send = <T>(path: string, method: string, body?: unknown) =>
  request<T>(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });

let options: Promise<LogOptions> | null = null;

export const logApi = {
  options: () => (options ??= request<LogOptions>("/log/options").catch((e) => { options = null; throw e; })),
  list: (p: { shelf: LogShelf; q?: string; year?: number; sort?: string; offset?: number; limit?: number }) => {
    const query = new URLSearchParams();
    for (const [k, v] of Object.entries(p)) if (v !== undefined && v !== "") query.set(k, String(v));
    return request<LogList>(`/log?${query}`);
  },
  search: (q: string, audiobook: boolean) => request<LogSearch>(`/log/search?${new URLSearchParams({ q, audiobook: String(audiobook) })}`),
  add: (body: LogMatch & { item_id?: number; format?: LogFormat; status?: string } | { item_id: number; status?: string }) =>
    send<LogFull>("/log", "POST", body),
  book: (id: number) => request<LogFull>(`/log/${id}`),
  ofItem: (itemId: number) => request<LogFull>(`/items/${itemId}/log`),
  change: (id: number, body: LogChange) => send<LogFull>(`/log/${id}`, "PATCH", body),
  changeItem: (itemId: number, body: LogChange) => send<LogFull>(`/items/${itemId}/log`, "PATCH", body),
  remove: (id: number) => request<void>(`/log/${id}`, { method: "DELETE" }),
  link: (id: number, item_id: number) => send<LogFull>(`/log/${id}/link`, "POST", { item_id }),
  order: (ids: number[]) => send<{ ordered: number }>("/log/next", "PUT", { ids }),
  addRead: (id: number, body: { started_on: string | null; ended_on: string | null; outcome?: string }) => send<LogFull>(`/log/${id}/reads`, "POST", body),
  changeRead: (id: number, read: number, body: Partial<Omit<LogRead, "id">>) => send<LogFull>(`/log/${id}/reads/${read}`, "PATCH", body),
  removeRead: (id: number, read: number) => send<LogFull>(`/log/${id}/reads/${read}`, "DELETE"),
  write: (id: number, body: { note?: string; page?: number; percent?: number }) => send<LogFull>(`/log/${id}/journal`, "POST", body),
  rewrite: (id: number, entry: number, body: { note: string | null }) => send<LogFull>(`/log/${id}/journal/${entry}`, "PATCH", body),
  tearOut: (id: number, entry: number) => send<LogFull>(`/log/${id}/journal/${entry}`, "DELETE"),
  charts: (year?: number) => request<LogCharts>(`/log/stats${year ? `?year=${year}` : ""}`),
  goals: (body: { books?: number; pages?: number; hours?: number }) => send<Goals>("/log/goals", "PATCH", body),
  bringIn: (file: File, dryRun: boolean) =>
    request<ImportReport>(`/log/import?dry_run=${dryRun}`, { method: "POST", body: file, headers: { "Content-Type": "text/csv" } }),
};

/** An address for a cover the log gives (`/items/3/cover` or `/log/7/cover`). */
export const logCover = (cover: string | null, width = 400) =>
  cover && `/api/v1${cover}?w=${width}&access_token=${auth.access ?? ""}`;

/** The page of a book: the library's own, or the log's for one Trove doesn't have. */
export const logPage = (b: { id: number | null; item_id: number | null }) => (b.item_id ? `/item/${b.item_id}` : `/my-books/${b.id}`);
export const cardPage = (c: YearCard) => (c.id ? `/item/${c.id}` : `/my-books/${c.log_id}`);

/** "2026-05-04" as people write it. */
export const showDay = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString(undefined, { dateStyle: "medium" });
export const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
/** Today where you are, as a date input wants it. */
export const today = () => {
  const d = new Date();
  return new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 10);
};

export async function saveExport(): Promise<void> {
  // request() reads JSON, so this asks for the file itself; the small request first renews a token that ran out.
  await logApi.list({ shelf: "all", limit: 1 });
  const r = await fetch("/api/v1/log/export.csv", { headers: { Authorization: `Bearer ${auth.access}` } });
  if (!r.ok) throw new Error("Couldn't make the file");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(await r.blob());
  a.download = `trove-reading-log-${today()}.csv`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10_000);
}

/** What each mood looks like. The apps use the same ones. */
export const MOODS: Record<string, { face: string; tint: string }> = {
  adventurous: { face: "🧭", tint: "#f59e0b" },
  challenging: { face: "🧗", tint: "#f97316" },
  dark: { face: "🕯️", tint: "#6366f1" },
  emotional: { face: "💗", tint: "#ec4899" },
  funny: { face: "😄", tint: "#eab308" },
  hopeful: { face: "🌱", tint: "#22c55e" },
  informative: { face: "💡", tint: "#0ea5e9" },
  inspiring: { face: "✨", tint: "#a855f7" },
  lighthearted: { face: "🎈", tint: "#fb7185" },
  mysterious: { face: "🔍", tint: "#8b5cf6" },
  reflective: { face: "🌊", tint: "#06b6d4" },
  relaxing: { face: "🍃", tint: "#14b8a6" },
  sad: { face: "🌧️", tint: "#3b82f6" },
  tense: { face: "⚡", tint: "#ef4444" },
};
export const moodTint = (name: string): CSSProperties => ({ "--tint": MOODS[name]?.tint ?? "var(--accent)" }) as CSSProperties;
