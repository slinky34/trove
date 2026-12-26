import bold from "../fonts/literata/Literata-Bold.woff2";
import boldItalic from "../fonts/literata/Literata-BoldItalic.woff2";
import italic from "../fonts/literata/Literata-Italic.woff2";
import regular from "../fonts/literata/Literata-Regular.woff2";
import type { ReaderFont } from "./api";

/** Literata, the book face Google made for Play Books, comes with Trove (SIL Open Font
 * License, in fonts/literata/OFL.txt). The website loads it as files; in the apps it's
 * packed into the reader, so it works without a connection. */
const face = (id: string, url: string, weight: number, style: "normal" | "italic") =>
  ({ id, family: "Literata", weight, style, format: "woff2", url }) as ReaderFont;

export const LITERATA: ReaderFont[] = [
  face("literata", regular, 400, "normal"), face("literata-i", italic, 400, "italic"),
  face("literata-b", bold, 700, "normal"), face("literata-bi", boldItalic, 700, "italic"),
];
