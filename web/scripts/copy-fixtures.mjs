import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const webRoot = path.resolve(__dirname, "..");
const sourcePath = path.resolve(webRoot, "..", "fixtures", "events.jsonl");
const destDir = path.join(webRoot, "public");
const destPath = path.join(destDir, "events.jsonl");

fs.mkdirSync(destDir, { recursive: true });

if (fs.existsSync(sourcePath)) {
  fs.copyFileSync(sourcePath, destPath);
  console.log(`[copy-fixtures] Copied ${sourcePath} -> ${destPath}`);
} else if (fs.existsSync(destPath)) {
  console.log(`[copy-fixtures] Source not found, keeping existing ${destPath}`);
} else {
  console.warn(`[copy-fixtures] Warning: neither ${sourcePath} nor ${destPath} found`);
}
