const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const { chromium } = require(process.env.TRAVELAPP_PLAYWRIGHT || "playwright");

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.TRAVELAPP_CHROME,
    headless: true,
  });
  const page = await browser.newPage({ viewport: { width: 1370, height: 880 } });
  const issues = [];
  page.on("pageerror", error => issues.push(error.message));
  const base = process.env.TRAVELAPP_URL || "http://127.0.0.1:8765";
  const cache = path.resolve("cache", "ui-smoke");
  fs.mkdirSync(cache, { recursive: true });
  const track = path.join(cache, "soundtrack.wav");
  const sampleCount = 64000;
  const bytes = Buffer.alloc(44 + sampleCount * 2);
  bytes.write("RIFF"); bytes.writeUInt32LE(bytes.length - 8, 4); bytes.write("WAVEfmt ", 8);
  bytes.writeUInt32LE(16, 16); bytes.writeUInt16LE(1, 20); bytes.writeUInt16LE(1, 22);
  bytes.writeUInt32LE(8000, 24); bytes.writeUInt32LE(16000, 28); bytes.writeUInt16LE(2, 32);
  bytes.writeUInt16LE(16, 34); bytes.write("data", 36); bytes.writeUInt32LE(sampleCount * 2, 40);
  for (let i = 0; i < sampleCount; i++) {
    const value = Math.trunc(15000 * Math.sin(2 * Math.PI * 200 * i / 8000) * Math.exp(-(i % 4000) / 200));
    bytes.writeInt16LE(value, 44 + i * 2);
  }
  fs.writeFileSync(track, bytes);

  const name = "UI validation " + Date.now();
  try {
    await page.goto(base, { waitUntil: "networkidle" });
    await page.getByRole("heading", { name: "Your travel projects" }).waitFor();
    await page.getByLabel("Project name").fill(name);
    await page.getByRole("button", { name: "Create project" }).click();
    await page.getByRole("heading", { name: "Import & timeline" }).waitFor();
    const norway = page.locator("summary").filter({ hasText: "InNorway20251201" });
    await norway.click({ position: { x: 6, y: 7 } });
    const nested = page.getByRole("checkbox", { name: "2", exact: true });
    await nested.click();
    await page.getByRole("button", { name: "Remove 2", exact: true }).waitFor();
    await page.getByRole("button", { name: "Scan folders" }).click();
    await page.getByText(/^Scanned \d+ new, \d+ changed, and \d+ cached files/).waitFor({ timeout: 30000 });
    await page.locator(".media-card").first().waitFor();
    await page.screenshot({ path: path.join(cache, "library.png") });

    await page.getByRole("button", { name: "Film editor" }).click();
    await page.getByRole("button", { name: "Choose local music" }).click();
    await page.getByLabel("Full path to an MP3, WAV, or other local audio file").fill(track);
    await page.getByRole("button", { name: "Continue" }).click();
    await page.getByLabel("Trim start (s)").fill("0.500");
    await page.getByLabel("Trim start (s)").press("Tab");
    await page.getByLabel("Trim end (s)").fill("4.500");
    await page.getByLabel("Trim end (s)").press("Tab");
    await page.getByRole("button", { name: "Auto generate" }).click();
    await page.getByRole("heading", { name: "Timeline", exact: true }).waitFor({ timeout: 180000 });
    await page.getByText("1 shot · 0:04.000", { exact: false }).waitFor();
    const title = page.getByLabel("Title or caption");
    await title.fill("Edited in the desktop UI");
    await title.press("Tab");
    await page.getByRole("button", { name: "Undo", exact: true }).click();
    assert.notEqual(await page.getByLabel("Title or caption").inputValue(), "Edited in the desktop UI");
    await page.getByRole("button", { name: "Redo", exact: true }).click();
    assert.equal(await page.getByLabel("Title or caption").inputValue(), "Edited in the desktop UI");
    await page.getByRole("button", { name: "Build playback preview" }).click();
    await page.locator("video[src*='/api/preview/']").waitFor({ timeout: 120000 });
    await page.waitForFunction(() => document.querySelector("video")?.readyState >= 2, { timeout: 30000 });
    await page.locator("video").evaluate(async video => { video.muted = true; await video.play(); });
    await page.waitForFunction(() => document.querySelector("video")?.currentTime > 0, { timeout: 10000 });
    await page.locator("video").evaluate(video => { video.pause(); });
    await page.screenshot({ path: path.join(cache, "film.png") });
    await page.getByRole("button", { name: "Photobook", exact: true }).click();
    await page.getByRole("button", { name: "Generate photobook" }).click();
    await page.getByRole("heading", { name: "Page preview" }).waitFor({ timeout: 120000 });
    await page.getByLabel("Caption", { exact: true }).fill("A saved caption");
    await page.getByRole("button", { name: "Export PDF", exact: true }).click();
    await page.getByText(/Exported .*book.pdf/).waitFor({ timeout: 120000 });
    await page.screenshot({ path: path.join(cache, "photobook.png") });
    await page.reload();
    await page.locator(".project-row").filter({ hasText: name }).getByRole("button", { name: "Open", exact: true }).click();
    await page.getByRole("button", { name: "Photobook", exact: true }).click();
    assert.equal(await page.getByLabel("Caption", { exact: true }).inputValue(), "A saved caption");
    assert.deepEqual(issues, []);
    console.log(JSON.stringify({ name, screenshots: cache, javascriptErrors: issues }));
  } catch (error) {
    await page.screenshot({ path: path.join(cache, "failure.png"), fullPage: true });
    throw error;
  } finally {
    const projects = await (await page.request.get(base + "/api/projects")).json();
    const project = projects.find(item => item.name === name);
    if (project) await page.request.delete(base + "/api/projects/" + project.id);
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
