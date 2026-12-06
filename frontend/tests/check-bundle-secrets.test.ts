import { spawnSync } from "node:child_process";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const script = join(__dirname, "..", "scripts", "check-bundle-secrets.mjs");

function scan(content: string, env: Record<string, string> = {}) {
  const dir = mkdtempSync(join(tmpdir(), "bundle-"));
  writeFileSync(join(dir, "chunk.js"), content);
  return spawnSync(process.execPath, [script, dir], {
    encoding: "utf8",
    env: { NODE_ENV: "test", PATH: process.env.PATH ?? "", ...env },
  });
}

describe("check-bundle-secrets", () => {
  it("passes a clean bundle", () => {
    expect(scan("console.log('hello');").status).toBe(0);
  });

  it.each([
    ["a secret-looking key", "const k='sk-proj-abcdefghijklmnopqrstuvwxyz012345'"],
    ["a server secret name", "process.env.ANALYSIS_API_KEY"],
    ["a vendor SDK", "import x from '@anthropic-ai/sdk'"],
    ["a DB URL", "'postgresql+psycopg://u:p@db/x'"],
  ])("fails on %s", (_label, content) => {
    const r = scan(content);
    expect(r.status).toBe(1);
    expect(r.stderr).toContain("FAILED");
  });

  it("fails when the value of a configured secret leaks", () => {
    const r = scan("const v='dummy-ci-tts-key-123';", { TTS_API_KEY: "dummy-ci-tts-key-123" });
    expect(r.status).toBe(1);
    expect(r.stderr).toContain("value of TTS_API_KEY");
  });
});
