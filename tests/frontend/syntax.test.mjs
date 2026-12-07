import test from "node:test";
import assert from "node:assert/strict";
import { readdirSync } from "node:fs";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { join } from "node:path";

// Most card files import lit and never load in these tests, so check that every one at least parses.
const dir = fileURLToPath(new URL("../../custom_components/sextant/frontend/", import.meta.url));
for (const f of readdirSync(dir).filter((f) => f.endsWith(".js")))
  test(`${f} parses`, () => {
    const r = spawnSync(process.execPath, ["--check", join(dir, f)], { encoding: "utf8" });
    assert.equal(r.status, 0, r.stderr);
  });
