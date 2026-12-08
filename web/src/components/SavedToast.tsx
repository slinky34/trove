/** A short "Saved" note at the bottom of the page whenever a setting changes on the server. */
import { Check } from "lucide-react";
import { useEffect, useState } from "react";

import { SAVED_EVENT } from "../lib/api";

export default function SavedToast() {
  const [shown, setShown] = useState(0);
  useEffect(() => {
    const on = () => setShown((n) => n + 1);
    window.addEventListener(SAVED_EVENT, on);
    return () => window.removeEventListener(SAVED_EVENT, on);
  }, []);
  useEffect(() => {
    if (!shown) return;
    const t = setTimeout(() => setShown(0), 2200);
    return () => clearTimeout(t);
  }, [shown]);
  if (!shown) return null;
  return (
    <div className="saved-toast" role="status">
      <Check size={16} /> Saved
    </div>
  );
}
