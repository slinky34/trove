// Where each file of a chosen folder goes. A folder of chapters is one series, a folder of
// tracks one audiobook, and a folder of those folders is many. The same rules are in the
// apps: FolderPlan.swift and FolderPlan.kt.
export type Holds = "book" | "comic" | "audiobook";
export type Place = { group: string; name: string };

const KNOWN: Record<Holds, string[]> = {
  comic: ["cbz", "cbr", "cb7", "zip"],
  audiobook: ["m4b", "m4a", "mp3", "flac", "ogg", "opus", "aac", "wav"],
  // Notes that come with books are often .txt, so those are only taken when picked by hand.
  book: ["epub", "kepub", "pdf", "mobi", "azw3", "azw", "fb2", "djvu"],
};

export const accepts = (name: string, type: Holds) =>
  !name.startsWith(".") && name.includes(".") && KNOWN[type].includes(name.slice(name.lastIndexOf(".") + 1).toLowerCase());

/** "CD 2" as "CD 02", so it comes before "CD 10". */
const padded = (s: string) => s.replace(/\d+/, (n) => n.padStart(2, "0"));

/** Each of `files` is the folders under the chosen one, then the file's own name. */
export function places(files: string[][], chosen: string, type: Holds, typed = ""): Place[] {
  const own = (f: string[]) => f[f.length - 1];
  if (type === "book") return files.map((f) => ({ group: "", name: own(f) }));
  const part = type === "comic" ? /^(volumes|chapters|(vol(ume)?|season|chapters?|ch|part)\W*\d.*)$/i : /^(cd|dis[ck]|part)\W*\d+$/i;
  // Which story each is in, and any "CD 1" or "Volume 2" folders passed on the way.
  const split = files.map((f) => {
    const story = [chosen, ...f.slice(0, -1)];
    const parts: string[] = [];
    while (story.length > 1 && part.test(own(story))) parts.unshift(story.pop()!);
    return { story, parts };
  });
  const stories = new Map(split.map((s) => [s.story.join("/"), s.story]));
  const many = [...stories.values()].some((s) => s.length > 1);
  const count = (keys: string[]) => keys.reduce((m, k) => m.set(k, (m.get(k) ?? 0) + 1), new Map<string, number>());
  const names = count([...stories.values()].map((s) => own(s).toLowerCase()));
  const groups = files.map((f, i) => {
    const { story } = split[i];
    if (typed) return typed;
    // An M4B is a whole book, and says which one itself.
    if (type === "audiobook" && /\.m4b$/i.test(own(f))) return "";
    if (story.length === 1) return many ? "" : chosen;
    return names.get(own(story).toLowerCase())! > 1 ? `${story[story.length - 2]} - ${own(story)}` : own(story);
  });
  const key = (i: number) => `${groups[i]}/${own(files[i]).toLowerCase()}`;
  const seen = count(files.map((_, i) => key(i)));
  return files.map((f, i) => {
    const { parts } = split[i];
    // Tracks numbered from 1 on every disc have to stay in order, and chapters apart.
    const prefix = groups[i] && parts.length > 0 && (type === "audiobook" || seen.get(key(i))! > 1);
    return { group: groups[i], name: prefix ? `${parts.map(padded).join(" ")} - ${own(f)}` : own(f) };
  });
}
