/**
 * A made-up cover for a book that has none: the title set in serif on a deep
 * colour picked from the title, so every book keeps the same colour (the
 * same look as on the Kobo).
 */
const TONES = ["#2f4858", "#5b3a5e", "#7a3b2e", "#2e5e4e", "#3b4a7a", "#6a4c2a", "#4a3b6b", "#2d5f6f", "#704264", "#3f5a2e", "#5c2f3f", "#2f3f5c"];

export function tone(text: string): string {
  let h = 0;
  for (let i = 0; i < text.length; i++) h = (h * 31 + text.charCodeAt(i)) >>> 0;
  return TONES[h % TONES.length];
}

export default function GenCover({ title, author, square = false }: { title: string; author?: string | null; square?: boolean }) {
  return (
    <div className={`cover gen-cover${square ? " square" : ""}`} style={{ background: tone(title || "?") }}>
      <span className="gen-rule" />
      <span className="gen-title">{title}</span>
      <span className="gen-rule" />
      {author && <span className="gen-author">{author}</span>}
    </div>
  );
}
