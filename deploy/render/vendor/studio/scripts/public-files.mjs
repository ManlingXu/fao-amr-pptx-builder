import { createHash } from "node:crypto";
import { readFile,readdir } from "node:fs/promises";
import path from "node:path";
// Authoring materials stay in the full workspace and are excluded from the public demo.
const privateRootEntries = new Set([
  "server", "studio.html", "developer.js", "developer.css", "studio-config.json",
  "deck-settings.card.json", "deploy", "integrations",
]);
const mimeTypes = new Map(Object.entries({
  ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
  ".mjs": "text/javascript; charset=utf-8", ".json": "application/json; charset=utf-8",
  ".svg": "image/svg+xml; charset=utf-8", ".xml": "application/xml; charset=utf-8",
  ".txt": "text/plain; charset=utf-8", ".md": "text/plain; charset=utf-8", ".csv": "text/csv; charset=utf-8",
  ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".ico": "image/x-icon",
  ".woff": "font/woff", ".woff2": "font/woff2", ".pdf": "application/pdf", ".zip": "application/zip",
  ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
  ".potx": "application/vnd.openxmlformats-officedocument.presentationml.template",
}));

export async function publicFiles(dir, prefix = "") {
  const assets = Object.create(null);
  const entries = await readdir(dir, {withFileTypes: true});
  for (const entry of entries.sort((a, b) => a.name.localeCompare(b.name, "en"))) {
    if (entry.name.startsWith(".") || (!prefix && privateRootEntries.has(entry.name))) continue;
    const filename = path.join(dir, entry.name);
    const key = prefix + "/" + entry.name;
    if (entry.isDirectory()) Object.assign(assets, await publicFiles(filename, key));
    else if (entry.isFile()) {
      const type = mimeTypes.get(path.extname(entry.name).toLowerCase()) ||
        (/license$/i.test(entry.name) ? "text/plain; charset=utf-8" : null);
      if (!type) throw new Error("No public MIME type configured for " + key);
      const bytes = await readFile(filename);
      const binary = !type.includes("charset=utf-8");
      assets[key] = {
        type, binary, size: bytes.length, body: bytes.toString(binary ? "base64" : "utf8"),
        etag: '"' + createHash("sha256").update(bytes).digest("hex").slice(0, 24) + '"',
      };
    } else throw new Error("Unsupported entry in public files: " + key);
  }
  return assets;
}

