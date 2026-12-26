import { existsSync, readdirSync, readFileSync } from "node:fs";

import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

/** The licences of everything that ends up in reader.js. */
const licences: Plugin = {
  name: "licences",
  generateBundle(_, bundle) {
    const packages = new Set<string>();
    for (const chunk of Object.values(bundle)) {
      if (chunk.type !== "chunk") continue;
      for (const id of Object.keys(chunk.modules)) {
        const at = id.lastIndexOf("node_modules/");
        if (at < 0) continue;
        const [a, b] = id.slice(at + 13).split("/");
        packages.add(id.slice(0, at + 13) + (a.startsWith("@") ? `${a}/${b}` : a));
      }
    }
    const text = [...packages].sort().filter((p) => existsSync(`${p}/package.json`)).map((p) => {
      const { name, version, license } = JSON.parse(readFileSync(`${p}/package.json`, "utf8")) as Record<string, string>;
      const file = readdirSync(p).find((f) => /^licen[sc]e/i.test(f));
      return `${name} ${version} (${license})\n\n${file ? readFileSync(`${p}/${file}`, "utf8").trim() : ""}`;
    }).join("\n\n----------------------------------------\n\n");
    const literata = `Literata (OFL-1.1)\n\n${readFileSync("src/fonts/literata/OFL.txt", "utf8").trim()}`;
    this.emitFile({ type: "asset", fileName: "reader-licences.txt", source: `${text}\n\n----------------------------------------\n\n${literata}\n` });
  },
};

/** Android's web view doesn't know about the system bars, so the app can give the safe areas itself. */
const insets: Plugin = {
  name: "insets",
  generateBundle(_, bundle) {
    for (const f of Object.values(bundle)) {
      if (f.type === "asset" && f.fileName.endsWith(".css")) f.source = String(f.source).replace(/env\(safe-area-inset-(\w+)\)/g, "var(--safe-$1, env(safe-area-inset-$1))");
    }
  },
};

/** The readers on their own, for the apps: one page, one script, one stylesheet, plain names. */
export default defineConfig({
  plugins: [react(), licences, insets],
  base: "./",
  publicDir: false,
  build: {
    outDir: "../apps/reader/www",
    emptyOutDir: true,
    sourcemap: false,
    modulePreload: false,
    // The apps serve three files and nothing else, so the fonts go inside the script.
    assetsInlineLimit: Number.MAX_SAFE_INTEGER,
    rollupOptions: {
      input: "reader.html",
      output: { inlineDynamicImports: true, entryFileNames: "reader.js", assetFileNames: "reader[extname]" },
    },
  },
});
