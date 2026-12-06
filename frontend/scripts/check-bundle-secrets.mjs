#!/usr/bin/env node
// Fails if the built browser bundle contains provider credentials, server-only
// secret names, or inference vendor SDKs (FR-115, NFR-10, M0 exit test).
//
// Usage: npm run build && npm run check:bundle [-- <dir> ...]
// Default: client chunks plus prerendered HTML/RSC payloads served to browsers.
// Any of the server secret env vars that are set in the environment (e.g. in CI
// with dummy values) are also searched for by *value*.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const roots =
  process.argv.length > 2 ? process.argv.slice(2) : [".next/static", ".next/server/app"];

const SECRET_ENV_NAMES = [
  "SESSION_SECRET",
  "OIDC_CLIENT_SECRET",
  "ASR_API_KEY",
  "CONVERSATION_API_KEY",
  "ANALYSIS_API_KEY",
  "TTS_API_KEY",
  "DATABASE_URL",
  "POSTGRES_PASSWORD",
];

const PATTERNS = [
  { name: "OpenAI-style secret key", re: /\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}/ },
  { name: "Google API key", re: /\bAIza[0-9A-Za-z_-]{35}\b/ },
  { name: "AWS access key id", re: /\b(?:AKIA|ASIA)[0-9A-Z]{16}\b/ },
  { name: "private key block", re: /-----BEGIN [A-Z ]*PRIVATE KEY-----/ },
  { name: "Postgres connection string", re: /postgres(?:ql)?(?:\+psycopg)?:\/\/[^\s"'`]+@/ },
  {
    name: "inference vendor SDK",
    re: /(?:@anthropic-ai\/sdk|openai\/(?:core|resources)|@google\/generative-ai|@google\/genai|elevenlabs|@deepgram\/sdk|microsoft-cognitiveservices-speech-sdk)/,
  },
];

for (const name of SECRET_ENV_NAMES) {
  PATTERNS.push({ name: `server secret name ${name}`, re: new RegExp(`\\b${name}\\b`) });
  const value = process.env[name];
  if (value && value.length >= 8) {
    PATTERNS.push({ name: `value of ${name}`, literal: value });
  }
}

function* walk(dir) {
  for (const entry of readdirSync(dir)) {
    const path = join(dir, entry);
    if (statSync(path).isDirectory()) yield* walk(path);
    else if (/\.(?:js|mjs|cjs|css|html|json|map|txt)$/.test(entry)) yield path;
  }
}

let files = 0;
const findings = [];
for (const root of roots) {
  try {
    statSync(root);
  } catch {
    console.error(`check-bundle-secrets: ${root} not found; run \`npm run build\` first.`);
    process.exit(2);
  }
  for (const file of walk(root)) {
    files += 1;
    const text = readFileSync(file, "utf8");
    for (const p of PATTERNS) {
      const hit = p.literal ? text.includes(p.literal) : p.re.test(text);
      if (hit) findings.push(`${relative(process.cwd(), file)}: ${p.name}`);
    }
  }
}

if (files === 0) {
  console.error(`check-bundle-secrets: no bundle files under ${roots.join(", ")}`);
  process.exit(2);
}
if (findings.length > 0) {
  console.error("check-bundle-secrets: FAILED\n" + findings.map((f) => `  - ${f}`).join("\n"));
  process.exit(1);
}
console.log(`check-bundle-secrets: OK (${files} files scanned under ${roots.join(", ")})`);
