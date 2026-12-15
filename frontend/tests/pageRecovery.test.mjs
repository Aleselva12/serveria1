import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
import ts from "typescript";

const read = path => readFileSync(new URL(path, import.meta.url), "utf8");
const code = ts.transpileModule(read("../src/services/pageRecovery.ts"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 }
}).outputText;

test("stale imports reload once, only on the active page and with a new entry", async () => {
  let reloads = 0, timestamp, next = "old";
  const doc = src => ({ querySelector: () => ({ getAttribute: () => src }) });
  const context = {
    exports: {}, Error, AbortSignal, document: doc("old"),
    DOMParser: class { parseFromString() { return doc(next); } },
    fetch: async () => ({ ok: true, text: async () => "" }),
    sessionStorage: { getItem: () => timestamp ?? null, setItem: (_, value) => { timestamp = value; } },
    location: { reload: () => reloads++ }
  };
  vm.runInNewContext(code, context);
  const recover = context.exports.recoverPage;
  const stale = new Error("Failed to fetch dynamically imported module");
  await recover(stale, () => true);
  next = "new";
  await recover(stale, () => false);
  await recover(new Error("render failed"), () => true);
  assert.equal(reloads, 0);
  await recover(stale, () => true);
  await recover(stale, () => true);
  assert.equal(reloads, 1);
});

test("service worker ignores stale HTML returned for a script and refreshes the shell", async () => {
  const handlers = {}, writes = [];
  const cache = { match: async () => undefined, put: async key => writes.push(key) };
  vm.runInNewContext(read("../public/sw.js"), {
    URL, self: { location: { origin: "https://cora.test" }, addEventListener: (k, fn) => handlers[k] = fn },
    caches: { open: async () => cache },
    fetch: async () => new Response("<html>", { headers: { "content-type": "text/html" } })
  });
  for (const path of ["/assets/old.js", "/"]) {
    let response;
    handlers.fetch({request: new Request("https://cora.test" + path), respondWith: value => { response = value; }});
    assert.equal((await response).status, 200);
  }
  assert.deepEqual(writes, ["/"]);
});
