// Copies the browser voice-activity-detection assets (ADR 005) from node_modules into
// public/vad/, so they are served by this app instead of a CDN. Runs before dev and build.
import { copyFileSync, mkdirSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const out = join(root, "public", "vad");
const vadDir = dirname(require.resolve("@ricky0123/vad-web/package.json"));
const vadDist = join(vadDir, "dist");
// onnxruntime-web does not export package.json; resolve its wasm entry as vad-web sees it.
const ortDist = dirname(require.resolve("onnxruntime-web/wasm", { paths: [vadDir] }));

const files = [
  [vadDist, "vad.worklet.bundle.min.js"],
  [vadDist, "silero_vad_v5.onnx"],
  [ortDist, "ort-wasm-simd-threaded.wasm"],
  [ortDist, "ort-wasm-simd-threaded.mjs"],
];

mkdirSync(out, { recursive: true });
for (const [dir, name] of files) copyFileSync(join(dir, name), join(out, name));
console.log(`copy-vad-assets: ${files.length} files -> public/vad/`);
