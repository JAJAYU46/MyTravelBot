const assert = require("node:assert/strict");
const { chromium } = require(process.env.TRAVELAPP_PLAYWRIGHT || "playwright");
const base = process.env.TRAVELAPP_URL || "http://127.0.0.1:8774";

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.TRAVELAPP_CHROME, headless: true });
  const page = await browser.newPage({ viewport: { width: 1400, height: 970 } });
  const errors = [];
  const rescans = [];
  page.on("pageerror", error => errors.push(error.message));
  page.on("request", request => {
    if (request.method() === "POST" && /\/jobs\/(scan|analyze)$/.test(request.url())) rescans.push(request.url());
  });
  const button = name => page.getByRole("button", { name, exact: true });
  const field = name => page.getByLabel(name, { exact: true });
  const open = async () => {
    await page.goto(base);
    await button("Open").click();
    await page.getByRole("heading", { name: "Import & timeline" }).waitFor();
  };
  const get = async url => (await page.request.get(base + url)).json();

  try {
    await open();
    const [project] = await get("/api/projects");
    const endpoint = "/api/projects/" + project.id;
    const read = (kind = "travel") => get(endpoint + "/edits/" + kind);
    const media = await get(endpoint + "/media");
    const former = await read();
    assert.equal(former.sampling_date_range, undefined);
    const logo = page.locator(".brand-mark img");
    if ((await get("/api/status")).logo_url) {
      await page.waitForFunction(() => document.querySelector(".brand-mark img")?.naturalWidth > 0);
      assert.equal(await logo.evaluate(node => getComputedStyle(node).objectFit), "contain");
      assert.equal(await logo.evaluate(node => node.parentElement.getBoundingClientRect().width), 39);
    } else {
      await page.locator(".brand-mark svg").waitFor();
    }

    const day = "2026-01-01";
    const from = field("From"), to = field("To");
    await field("Use Date Range for Sampling").check();
    await from.fill("2026-01-02");
    await to.fill(day);
    assert.equal(await button("Apply").isDisabled(), true);
    await from.fill(day);
    await button("Apply").click();
    await page.getByText(/Sampling 2026-01-01 through 2026-01-01/).waitFor();
    assert.equal(await page.locator(".media-card").count(), media.length);
    assert.deepEqual(await read(), former);
    const range = { enabled: true, start: day, end: day };
    assert.deepEqual((await get(endpoint)).settings.sampling_date_range, range);

    const startJob = async (action, start) => {
      const pending = page.waitForResponse(response => response.request().method() === "POST" &&
        new URL(response.url()).pathname === endpoint + "/jobs/" + action);
      await start();
      const job = await (await pending).json();
      assert.ok(job.id, JSON.stringify(job));
      const timeout = Date.now() + 120000;
      while (Date.now() < timeout) {
        const state = await get("/api/jobs/" + job.id);
        if (state.status === "done") {
          await button("Cancel").waitFor({ state: "hidden" });
          return state.result;
        }
        assert.ok(["queued", "running"].includes(state.status), state.message);
        await new Promise(resolve => setTimeout(resolve, 250));
      }
      throw new Error("Timed out waiting for " + action);
    };
    await button("Film editor").click();
    const generated = await startJob("film", () => button("Auto generate").click());
    assert.ok(generated.edit.clips.length);
    assert.ok(generated.edit.clips.every(clip => media.find(row => row.id === clip.media_id).day === day));

    // Set up a known middle cut while retaining the generated soundtrack and a zoomed photo.
    const indexed = media.filter(row => row.day === day);
    const [firstVideo, secondVideo] = indexed.filter(row => row.kind === "video");
    const photo = indexed.find(row => row.kind === "image");
    const copy = (row, id, duration_ms, timeline_ms, source_in_ms = 0, source_out_ms = 0) =>
      ({ id, media_id: row.id, path: row.path, kind: row.kind, duration_ms, timeline_ms,
        source_in_ms, source_out_ms, fit: "fit", transition: "cut", title: "", motion: row.kind === "image" });
    const prepared = { ...generated.edit, render: { width: 640, height: 360, fps: 24 }, clips: [
      copy(photo, "photo", 1500, 0), copy(firstVideo, "middle", 1500, 1500, 2000, 3500),
      copy(secondVideo, "neighbor", 1500, 3000, 3000, 4500),
      copy(secondVideo, "same-source", 1500, 4500, 5000, 6500),
    ] };
    assert.ok((await page.request.put(base + endpoint + "/edits/travel", { data: { edit: prepared } })).ok());
    await open();
    assert.equal(await field("Use Date Range for Sampling").isChecked(), true);
    assert.equal(await from.inputValue(), day);
    await button("Film editor").click();
    const shots = page.locator(".shot");
    await shots.nth(2).click();
    await button("Pin").click();
    await button("Unpin").waitFor();
    await shots.nth(3).click();
    await button("Unpin").waitFor();
    assert.equal(await field("Source in (s)").inputValue(), "5.000");
    assert.equal(await field("Keep this shot when resampling").isChecked(), false);
    const preferences = page.locator(".clip-editor [aria-label='Source sampling preferences']");
    await page.route("**" + endpoint, route => route.request().method() === "PATCH"
      ? route.fulfill({ status: 400, json: { detail: "Preference could not be saved." } }) : route.continue());
    await preferences.getByRole("button", { name: "Exclude", exact: true }).click();
    await page.getByRole("alert").filter({ hasText: "Preference could not be saved." }).waitFor();
    await button("Unpin").waitFor();
    await page.unroute("**" + endpoint);

    await shots.nth(1).click();
    await button("Exclude").click();
    await button("Restore to sampling").waitFor();
    assert.deepEqual((await read()).clips, prepared.clips);
    await button("Media library").click();
    const selectMedia = row => page.locator("[data-media-id='" + row.id + "']").click();
    await selectMedia(secondVideo);
    await button("Unpin").waitFor();
    await selectMedia(firstVideo);
    await button("Restore to sampling").waitFor();
    await button("Film editor").click();

    const normal = async () => {
      await field("Low Quality").uncheck();
      return startJob("preview", () => button("Build playback preview").click());
    };
    await normal();
    await shots.nth(1).click();
    await button("Delete clip").click();
    await shots.nth(3).waitFor({ state: "detached" });
    assert.equal(await field("Source in (s)").inputValue(), "1.500");
    assert.equal(await field("Source out (s)").inputValue(), "4.500");
    const save = async () => {
      const saved = page.waitForResponse(response => response.request().method() === "PUT" &&
        response.url().endsWith(endpoint + "/edits/travel"));
      await button("Save JSON").click();
      assert.ok((await saved).ok());
      return read();
    };
    const deleted = await save();
    assert.equal(deleted.clips[1].duration_ms, 3000);
    assert.equal(deleted.duration_ms, 6000);
    assert.deepEqual(deleted.clips[2], prepared.clips[3]);
    await button("Undo").click();
    assert.deepEqual((await save()).clips, prepared.clips);
    await button("Redo").click();
    assert.deepEqual((await save()).clips, deleted.clips);

    const rendered = await normal();
    assert.equal(rendered.preview_cache.reused_shots, 2);
    assert.equal(rendered.preview_cache.rendered_shots, 1);
    const dimensions = (width, seconds) => page.waitForFunction(({width, seconds}) => {
      const video = document.querySelector(".video-frame video");
      return video?.videoWidth === width && Math.abs(video.duration - seconds) < .05;
    }, { width, seconds });
    await dimensions(640, 6);
    await field("Low Quality").check();
    await startJob("preview", () => button("Build playback preview").click());
    await dimensions(160, 6);

    await page.getByText("Slip edit source window", { exact: true }).click();
    await page.locator(".source-window video").waitFor();
    await page.waitForFunction(() => {
      const video = document.querySelector(".source-window video");
      return video?.readyState >= 2 && Math.abs(video.currentTime - 1.5) < .05;
    });
    await open();
    await button("Film editor").click();
    await shots.nth(1).click();
    assert.equal(await field("Source in (s)").inputValue(), "1.500");

    await button("Media library").click();
    await selectMedia(secondVideo);
    await field("Capture timestamp").fill("2026-01-03T15:30:00+08:00");
    await button("Set timestamp").click();
    await page.getByText(/verified confidence/).waitFor();
    await button("Photobook").click();
    await field("Lock Video Media").check();
    const book = await startJob("book", () => button("Generate photobook").click());
    const placements = book.edit.pages.flatMap(page => page.photos);
    assert.ok(placements.some(photo => !photo.film_clip_id && photo.media_id === indexed.find(row => row.kind === "image").id));
    assert.deepEqual(new Set(placements.filter(photo => photo.film_clip_id).map(photo => photo.film_clip_id)),
      new Set(["neighbor", "same-source"]));
    assert.ok(book.warnings.some(warning => warning.includes("Kept 2 mandatory")));

    await button("Export").click();
    const exported = await startJob("export", () => button("Start export").click());
    for (const extension of [".mp4", ".pptx", ".pdf"]) {
      assert.ok(exported.files.some(file => file.endsWith(extension)));
    }
    assert.deepEqual(rescans, []);
    assert.ok((await get(endpoint + "/exports")).some(record => record.kind === "pdf"));
    assert.deepEqual(errors, []);
    console.log(JSON.stringify({ exported: exported.files, project: project.id, photos: placements.length }));
    console.log("V8 Chromium workflow passed.");
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
