/** Run against a Vite build with Playwright and a browser. The API is a local fixture. */
const assert = require("node:assert/strict");
const { chromium, devices } = require(process.env.PLAYWRIGHT_CORE || "playwright-core");
const { createServer } = require("node:http");
const { readFile } = require("node:fs/promises");
const { resolve, extname, sep } = require("node:path");
const { once } = require("node:events");
const { randomUUID } = require("node:crypto");

const root = resolve(process.argv[2] || "dist");
const commit = "a".repeat(40);
const at = "2026-11-30T12:00:00Z";
const mime = {
  ".html": "text/html", ".js": "text/javascript", ".css": "text/css",
  ".json": "application/json", ".svg": "image/svg+xml", ".woff2": "font/woff2",
};
const desktop = { viewport: { width: 1440, height: 900 } };
const mobile = devices["Pixel 7"];

function wavSample() {
  const wav = Buffer.alloc(60);
  wav.write("RIFF", 0);
  wav.writeUInt32LE(52, 4);
  wav.write("WAVEfmt ", 8);
  wav.writeUInt32LE(16, 16);
  wav.writeUInt16LE(1, 20);
  wav.writeUInt16LE(1, 22);
  wav.writeUInt32LE(8000, 24);
  wav.writeUInt32LE(16000, 28);
  wav.writeUInt16LE(2, 32);
  wav.writeUInt16LE(16, 34);
  wav.write("data", 36);
  wav.writeUInt32LE(16, 40);
  return wav;
}

async function serve(request, response) {
  const pathname = new URL(request.url, "http://127.0.0.1").pathname;
  const file = resolve(root, "." + (pathname === "/" ? "/index.html" : pathname));
  if (!file.startsWith(root + sep)) {
    response.writeHead(404).end();
    return;
  }
  try {
    const body = await readFile(file);
    response.writeHead(200, { "Content-Type": mime[extname(file)] || "application/octet-stream" });
    response.end(body);
  } catch {
    response.writeHead(404).end();
  }
}

async function mockApi(context, origin, state) {
  await context.route("**/*", async route => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin !== origin) return route.abort();
    if (!url.pathname.startsWith("/backend/")) return route.continue();
    const path = url.pathname.substring("/backend".length);
    const method = request.method();
    let data;
    if (path === "/auth/status") data = { authenticated: true, mode: "desktop" };
    else if (path === "/health") data = { status: "ok", ollama_online: false, model: "fixture", agents: [] };
    else if (path === "/capabilities") data = { components: [] };
    else if (path === "/api/v1/system/health-dashboard") {
      data = { runtimeCommit: commit, updatedAt: at, catalog: [], latest: {}, services: [], connections: [], history: [] };
    } else if (path === "/api/v1/system/update" || path === "/api/v1/system/update/server") {
      data = { platform: "server", available: true, active_commit: commit, jobs: state.jobs };
    } else if (path === "/api/v1/system/update/server/github") {
      data = { available: true, configured: true, github_commit: commit, state: "aligned" };
    } else if (path === "/memory" && method === "POST") {
      const row = { ...request.postDataJSON(), id: randomUUID(), version: 1, created_at: at, updated_at: at, metadata: {} };
      state.memories.push(row);
      data = row;
    } else if (path === "/memory") {
      const query = url.searchParams.get("query") || "";
      data = state.memories.filter(row => (row.key + row.content).includes(query));
    } else if (path === "/memory/episodes" || path === "/memory/working" || path === "/memory/library/scopes") data = [];
    else if (path === "/conversations") data = state.conversations;
    else if (path === "/conversation-projects" || path.endsWith("/messages")) data = [];
    else if (path === "/api/v1/audio/status") data = { ready: false, engineInstalled: false, localModelReady: false, diarizationReady: false };
    else if (path === "/api/v1/audio" && method === "POST") {
      const multipart = request.postDataBuffer().toString("latin1");
      state.audioRequests.push(multipart);
      const row = {
        id: randomUUID(), name: "fixture.wav", title: "Audio di collaudo", createdAt: at,
        recordedAt: "2026-11-30T12:00", speakerNames: ["Persona uno", "Persona due"], transcript: null, version: 1,
      };
      state.audio.push(row);
      data = row;
    } else if (path === "/api/v1/audio") data = { items: state.audio };
    else if (path.startsWith("/api/v1/audio/")) data = state.audio.find(row => path.endsWith(row.id));
    else if (path === "/tools/drafts" && method === "POST") {
      const draft = request.postDataJSON();
      state.automationWrites.push(draft);
      data = { ...draft, id: randomUUID(), version: 1, status: "draft", created_at: at, updated_at: at, warnings: [] };
      state.drafts.push(data);
    } else if (path === "/tools/drafts") data = state.drafts;
    else if (path.endsWith("/runs") && path.startsWith("/tools/drafts/")) data = [];
    else if (path.startsWith("/tools/drafts/")) data = state.drafts.find(row => path.endsWith(row.id));
    if (data === undefined) return route.fulfill({ status: 404, json: { detail: "Endpoint fuori dal collaudo browser" } });
    return route.fulfill({ json: data });
  });
}

async function run(browser, origin, ids, profile, name, exercise) {
  const context = await browser.newContext({ ...(profile === "mobile" ? mobile : desktop), serviceWorkers: "block" });
  try {
    const state = {
      memories: [], audio: [], audioRequests: [], drafts: [], automationWrites: [], jobs: [],
      conversations: ["Alfa di collaudo", "Beta di collaudo"].map((title, index) => ({
        id: randomUUID(), title, created_at: at, updated_at: `2026-11-30T12:0${index}:00Z`, archived: false,
      })),
    };
    await mockApi(context, origin, state);
    const page = await context.newPage();
    page.setDefaultTimeout(6500);
    await exercise(page, state);
    console.log(JSON.stringify({ ids, profile, name, at: new Date().toISOString(), status: "pass" }));
  } catch (error) {
    console.error(JSON.stringify({ ids, profile, name, at: new Date().toISOString(), status: "fail", detail: error.message }));
    process.exitCode = 1;
  } finally {
    await context.close();
  }
}

async function main() {
  const server = createServer((request, response) => void serve(request, response));
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  let browser;
  try {
    browser = await chromium.launch({ args: ["--no-sandbox"] });
    const origin = "http://127.0.0.1:" + server.address().port;
    for (const profile of ["desktop", "mobile"]) {
      await run(browser, origin, ["T12", "D5", "D5.p3", "D5.p3.m2"], profile, "Home, Atlante ed export", async page => {
        await page.goto(origin + "/#home");
        await page.locator('a[href="#homepage-schema-albero"]').first().click();
        await page.getByRole("heading", { name: "Roadmap." }).waitFor();
        await page.getByRole("textbox", { name: "Cerca stella, pianeta, problema o obiettivo" }).fill("CodeAtlas");
        await page.getByRole("button", { name: "Elenco", exact: true }).click();
        await page.locator(".rm2-list").getByRole("button", { name: /CodeAtlas/ }).click();
        await page.getByRole("tab", { name: "Storia" }).click();
        await page.getByText("Test di sviluppo CodeAtlas").waitFor();
        await page.getByText("RISCONTRI DI COLLAUDO", { exact: false }).waitFor();
        const download = page.waitForEvent("download");
        await page.getByRole("button", { name: "Esporta JSON" }).click();
        const exported = JSON.parse(await readFile(await (await download).path(), "utf8"));
        assert.equal(exported.view.counts.stars, 1);
        assert.ok(exported.view.nodeIds.includes("D5"));
        assert.ok(exported.verification.developmentEvidence.D5.at);
        assert.ok(exported.acceptancePlan.cases.some(item => item.nodes.includes("D5")));
        assert.ok(exported.acceptanceEvidence.reports.some(item => item.nodes.includes("D5")));
      });

      await run(browser, origin, ["T12.p2.m2"], profile, "Inserimento e rilettura Memoria", async (page, state) => {
        await page.goto(origin + "/#memory-management");
        await page.getByRole("heading", { name: "Nucleo della memoria" }).waitFor();
        await page.getByRole("button", { name: "Apri gli archivi" }).click();
        await page.getByRole("heading", { name: "Gestione Memoria" }).waitFor();
        await page.getByPlaceholder("Chiave / titolo breve").fill("Memoria Atlante");
        await page.getByPlaceholder("Aggiungi manualmente una memoria importante…").fill("Contenuto di prova");
        await page.getByRole("button", { name: "Aggiungi memoria", exact: true }).click();
        await page.getByText("Contenuto di prova", { exact: true }).waitFor();
        await page.reload();
        await page.getByText("Contenuto di prova", { exact: true }).waitFor();
        assert.equal(state.memories.length, 1);
      });

      await run(browser, origin, ["C3.p1.m1", "C3.p1.m2"], profile, "Caricamento audio con metadati", async (page, state) => {
        await page.goto(origin + "/#audio");
        await page.getByText("Carica una registrazione", { exact: true }).click();
        await page.getByLabel("Titolo (facoltativo)").fill("Audio di collaudo");
        await page.getByLabel("Data della conversazione (facoltativa)").fill("2026-11-30T12:00");
        await page.getByLabel("Interlocutore 1 (facoltativo)").fill("Persona uno");
        await page.getByLabel("Interlocutore 2 (facoltativo)").fill("Persona due");
        await page.locator('input[type="file"]').setInputFiles({ name: "fixture.wav", mimeType: "audio/wav", buffer: wavSample() });
        await page.getByText(/Interlocutori: Persona uno, Persona due/).waitFor();
        assert.equal(state.audioRequests.length, 1);
        for (const value of ["fixture.wav", "2026-11-30T12:00", "Persona uno", "Persona due"]) assert.ok(state.audioRequests[0].includes(value));
      });
    }

    await run(browser, origin, ["T13.p1.m1"], "desktop", "Salvataggio e riapertura di una bozza inattiva", async (page, state) => {
      await page.goto(origin + "/#automations");
      await page.getByRole("heading", { name: "Automazioni." }).waitFor();
      const title = page.getByRole("textbox", { name: "Nome del flusso" });
      await title.fill("Flusso Atlante di collaudo");
      await page.getByRole("button", { name: "Salva", exact: true }).click();
      await page.getByText("Salvato · versione 1").waitFor();
      await page.reload();
      await page.locator(".auto-flow-item").getByText("Flusso Atlante di collaudo").click();
      await page.getByText("Flusso «Flusso Atlante di collaudo» aperto").waitFor();
      assert.equal(await title.inputValue(), "Flusso Atlante di collaudo");
      assert.equal(await page.getByRole("switch", { name: "Pianificazione" }).getAttribute("aria-checked"), "false");
      assert.equal(state.automationWrites.length, 1);
    });

    await run(browser, origin, ["T12.p3.m2"], "desktop", "Avanzamento aggiornamento dopo il ricaricamento", async (page, state) => {
      state.jobs = [{ id: "prepare-fixture", kind: "prepare", status: "running", phase: "testing", commit }];
      await page.goto(origin + "/#system/aggiornamenti");
      await page.getByRole("heading", { name: "Aggiornamenti Cora", exact: true }).waitFor();
      const current = page.locator('.update-track [aria-current="step"]');
      await current.getByText("Collaudi", { exact: true }).waitFor();
      state.jobs = [{ id: "apply-fixture", kind: "apply", status: "running", phase: "migration_trial", commit }];
      await page.reload();
      await current.getByText("Prova migrazioni", { exact: true }).waitFor();
    });

    await run(browser, origin, ["A2.p2.m1"], "desktop", "Ricerca di una chat per titolo", async page => {
      await page.goto(origin + "/#chat");
      await page.getByText("Alfa di collaudo", { exact: true }).waitFor();
      await page.getByPlaceholder("Cerca chat").fill("BETA");
      await page.getByText("Beta di collaudo", { exact: true }).waitFor();
      assert.equal(await page.getByText("Alfa di collaudo", { exact: true }).count(), 0);
    });
  } finally {
    if (browser) await browser.close();
    server.close();
  }
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
