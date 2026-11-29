const assert = require("node:assert/strict");
const path = require("node:path");

const { chromium } = require(process.env.TRAVELAPP_PLAYWRIGHT || "playwright");
const base = process.env.TRAVELAPP_URL || "http://127.0.0.1:8770";

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.TRAVELAPP_CHROME, headless: true });
  const page = await browser.newPage({ viewport: { width: 1400, height: 970 } });
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  const button = (name, parent = page) => parent.getByRole("button", { name, exact: true });
  const shot = page.locator(".shot").first();
  const open = async () => {
    await page.goto(base);
    await button("Open").click();
    await page.getByRole("heading", {name: "Import & timeline"}).waitFor();
  };
  const v7 = process.env.TRAVELAPP_VERIFY_V7 === "1";
  const v79 = process.env.TRAVELAPP_VERIFY_V79 === "1";
  let project;
  async function read(kind = "travel") {
    return (await page.request.get(base + "/api/projects/" + project.id + "/edits/" + kind)).json();
  }
  try {
    await open();
    [project] = await (await page.request.get(base + "/api/projects")).json();
    const initial = await read();
    assert.ok(initial.clips.every(clip => !("rotation_degrees" in clip)));
    const media = await (await page.request.get(base + "/api/projects/" + project.id + "/media")).json();
    const photo = media.find(item => item.kind === "image");
    const direct = media.find(item => item.path.endsWith(".mp4"));
    const proxied = media.find(item => item.path.endsWith(".MOV"));

    const mediaButton = item => page.locator("[data-media-id='" + item.id + "']");
    await mediaButton(photo).click();
    await page.locator(".source-preview img").waitFor();
    await page.waitForFunction(() => document.querySelector(".source-preview img")?.naturalWidth > 0);
    await page.getByLabel("Capture timestamp", {exact:true}).fill("2026-01-01T10:01:00");
    await page.getByLabel("Capture timestamp", {exact:true}).press("ArrowRight");
    assert.equal(await mediaButton(photo).evaluate(node => node.classList.contains("selected")), true);
    await button("Set timestamp").click();
    await page.getByText(/verified confidence/).waitFor();
    await button("Pin").click();
    await button("Unpin").waitFor();
    await button("Exclude").click();
    await button("Restore to sampling").waitFor();
    await button("Restore to sampling").click();
    await button("Pin").waitFor();
    await button("Next").click();
    const player = page.locator(".source-preview video");
    await player.waitFor();
    await page.waitForFunction(() => document.querySelector(".source-preview video")?.readyState >= 2);
    await player.evaluate(async video => {
      window.v6FormerVideo = video; video.muted = true; video.currentTime = 1; await video.play();
    });
    await page.waitForFunction(() => document.querySelector(".source-preview video")?.currentTime > 1);
    if (v79) {
      const globalQuality = page.getByLabel("Low Quality", {exact:true});
      const playerQuality = page.getByLabel("Low Resolution Mode", {exact:true});
      const processingJobs = [];
      page.on("request", request => {
        if (request.method() === "POST" && /\/jobs\/(scan|analyze)$/.test(request.url())) processingJobs.push(request.url());
      });
      const quality = async (low) => {
        const saved = page.waitForResponse(response => response.url().endsWith("/api/preferences/library-low-quality")
          && response.request().method() === "PUT");
        await globalQuality.setChecked(low);
        assert.deepEqual(await (await saved).json(), {low});
      };
      const width = (target, at = null) => page.waitForFunction(({target, at}) => {
        const video = document.querySelector(".source-preview video");
        return video?.videoWidth === target && (at === null || Math.abs(video.currentTime - at) < .1);
      }, {target, at});
      assert.equal(await globalQuality.isChecked(), false);
      assert.equal(await playerQuality.isChecked(), false);
      await width(320);
      await player.evaluate(video => {video.pause(); video.currentTime = 1.5;});
      await quality(true);
      await width(160, 1.5);
      await playerQuality.uncheck();
      await width(320, 1.5);
      assert.equal(await globalQuality.isChecked(), true);
      await page.getByLabel("Filter media").selectOption("video");
      await page.getByLabel("Sort media").selectOption("name");
      await button("Next").click();
      await width(160);
      assert.equal(await playerQuality.isChecked(), true);
      await quality(false);
      await width(320);
      assert.equal(await page.getByLabel("Filter media").inputValue(), "video");
      assert.equal(await page.getByLabel("Sort media").inputValue(), "name");
      assert.equal(await mediaButton(proxied).evaluate(node => node.classList.contains("selected")), true);
      await quality(true);
      await width(160);
      const warmed = await page.request.post(base + "/api/projects/" + project.id + "/source-preview/" + proxied.id + "?low=true");
      assert.equal(typeof (await warmed.json()).url, "string");
      await button("Film editor").click();
      assert.equal(await page.getByLabel("Low Quality", {exact:true}).isChecked(), true);
      await button("Media library").click();
      assert.equal(await globalQuality.isChecked(), true);
      await open();
      await globalQuality.locator("xpath=..").waitFor();
      await page.waitForFunction(() => document.querySelector(".collection input[type=checkbox]")?.checked);
      await mediaButton(direct).click();
      await width(160);
      assert.deepEqual(processingJobs, []);
      assert.deepEqual(await read(), initial);
      assert.deepEqual(errors, []);
      console.log("V7.9 library default, active switch, per-item override, cache reuse and reload passed.");
      return;
    }
    if (v7) {
      await player.evaluate(video => {video.pause(); video.currentTime = 1.5;});
      await page.getByLabel("Low Resolution Mode", {exact:true}).check();
      await page.waitForFunction(() => {
        const video = document.querySelector(".source-preview video");
        return video?.videoWidth === 160 && Math.abs(video.currentTime - 1.5) < .1;
      });
    }
    await page.keyboard.press("Escape");
    assert.equal(await page.locator(".source-preview video").count(), 0);
    assert.equal(await page.evaluate(() => window.v6FormerVideo.paused), true);
    await page.getByLabel("Filter media").selectOption("video");
    await mediaButton(direct).click();
    assert.equal(await button("Previous").isDisabled(), true);
    await button("Next").focus();
    await page.keyboard.press("ArrowRight");
    await page.waitForFunction(() => document.querySelector(".source-preview video")?.readyState >= 2, undefined, {timeout:60000});
    const correct = await page.request.post(base + "/api/projects/" + project.id + "/source-preview/" + proxied.id, {data:{}});
    assert.equal(correct.status(), 200);
    const denied = await page.request.post(base + "/api/projects/" + project.id + "/source-preview/unknown", {data:{}});
    assert.equal(denied.status(), 404);
    await page.keyboard.press("Escape");

    await button("Film editor").click();
    const track = initial.music.path;
    await page.getByLabel("Music file", {exact:true}).fill("TravelMedia/Music/missing-v6-fixture.wav");
    await button("Load music").click();
    await page.getByRole("alert").waitFor();
    await page.getByLabel("Music file", {exact:true}).fill(track);
    await button("Load music").click();
    await page.waitForFunction(() => document.querySelector(".waveform svg line") !== null);
    const chooser = page.waitForEvent("filechooser");
    await button("Browse…").click();
    const audioBytes = await (await page.request.get(base + "/api/projects/" + project.id + "/audio")).body();
    await (await chooser).setFiles({name:path.basename(track), mimeType:"audio/wav", buffer:audioBytes});
    await page.waitForFunction(name => document.querySelector('[aria-label="Music file"]')?.value === name, path.basename(track));
    const cancelledChooser = page.waitForEvent("filechooser");
    await button("Browse…").click();
    await (await cancelledChooser).setFiles([]);
    assert.equal(await page.getByLabel("Music file", {exact:true}).inputValue(), path.basename(track));
    await page.getByLabel("Trim start (s)").fill("1.000");
    await page.getByLabel("Trim start (s)").press("Tab");
    await page.getByLabel("Trim end (s)").fill("7.000");
    await page.getByLabel("Trim end (s)").press("Tab");
    if (v7) {
      await page.getByLabel("Shot count", {exact:true}).selectOption("exact");
      await page.getByLabel("Exact shots", {exact:true}).fill("3");
    }
    await button("Auto generate").click();
    await page.waitForFunction(() => document.querySelector(".job-line strong")?.textContent === "Finished", undefined, {timeout:90000});
    const generated = await read();
    assert.equal(generated.duration_ms, 6000);
    if (v7) {
      assert.deepEqual(generated.shot_plan, {mode:"exact", target:3});
      assert.equal(generated.clips.length, 3);
    }
    assert.equal(generated.music.start_ms, 1000);
    assert.equal(generated.music.display_name, path.basename(track));

    await shot.click();
    await button("Replace").click();
    let dialog = page.getByRole("dialog");
    await dialog.locator(".replacement-strip button[aria-pressed=true]").waitFor();
    assert.match(await dialog.locator(".replacement-strip button[aria-pressed=true]").getAttribute("title"),
      new RegExp(path.basename(generated.clips[0].path).split(".")[0]));
    await dialog.getByLabel("Replacement media type").selectOption("image");
    await dialog.locator(".source-preview img").waitFor();
    await button("Cancel", dialog).click();
    assert.deepEqual((await read()).clips, generated.clips);

    await button("Replace").click();
    dialog = page.getByRole("dialog");
    await dialog.getByLabel("Search replacements").fill(path.basename(proxied.path));
    await dialog.getByLabel("Source start (s)", {exact:true}).fill("2.000");
    await dialog.getByLabel("Source start (s)", {exact:true}).press("Tab");
    await dialog.locator("video").waitFor();
    await button("Play source window", dialog).click();
    await page.waitForFunction(() => {
      const video = document.querySelector("dialog video");
      return video && !video.paused && video.currentTime >= 2;
    });
    await button("Confirm replace", dialog).click();
    await button("Rotate right 90°").click();
    await button("Rotate right 90°").click();
    await button("Rotate left 90°").click();
    await button("Reset rotation").click();
    await button("Rotate right 90°").click();
    await page.getByText("Slip edit source window", {exact:true}).click();
    await page.getByRole("button", {name:"Slip 1000 milliseconds", exact:true}).click();
    await button("Undo").click();
    assert.equal(await page.getByLabel("Source start (s)", {exact:true}).inputValue(), "2.000");
    await button("Redo").click();
    assert.equal(await page.getByLabel("Source start (s)", {exact:true}).inputValue(), "3.000");
    const windowTrack = page.locator(".source-window-track");
    await windowTrack.scrollIntoViewIfNeeded();
    const bounds = await windowTrack.boundingBox();
    await page.mouse.move(bounds.x + bounds.width * .44, bounds.y + bounds.height / 2);
    await page.mouse.down();
    await page.mouse.move(bounds.x + bounds.width * .49, bounds.y + bounds.height / 2, {steps:5});
    await page.mouse.up();
    assert.ok(Number(await page.getByLabel("Source start (s)", {exact:true}).inputValue()) > 3);
    await button("Undo").click();
    assert.equal(await page.getByLabel("Source start (s)", {exact:true}).inputValue(), "3.000");
    await button("Save JSON").click();
    await page.getByText("Saved film edit.", {exact:true}).waitFor();
    const edited = await read();
    assert.equal(edited.clips[0].rotation_degrees, 90);
    assert.equal(edited.clips[0].source_in_ms, 3000);
    assert.equal(edited.clips[0].source_out_ms - edited.clips[0].source_in_ms, edited.clips[0].duration_ms);
    assert.equal(edited.duration_ms, generated.duration_ms);
    assert.deepEqual(edited.clips.slice(1), generated.clips.slice(1));
    await open();
    await button("Film editor").click();
    await page.getByText("90°", {exact:true}).waitFor();
    await button("Build playback preview").click();
    await page.locator(".video-frame video").waitFor({timeout:90000});
    await page.waitForFunction(() => document.querySelector(".video-frame video")?.readyState >= 2);
    if (v7) {
      assert.equal(await page.getByLabel("Low Quality", {exact:true}).isChecked(), true);
      await button("Build playback preview").click();
      await page.waitForFunction(() => document.querySelector(".video-frame video")?.videoWidth === 160);
      const lowUrl = await page.locator(".video-frame video").getAttribute("src");
      await page.getByLabel("Low Quality", {exact:true}).uncheck();
      await button("Build playback preview").click();
      await page.waitForFunction(() => document.querySelector(".video-frame video")?.videoWidth === 640);
      assert.notEqual(await page.locator(".video-frame video").getAttribute("src"), lowUrl);
      await button("Photobook").click();
      await page.getByLabel("Default Photo Fitting").selectOption("fit");
      await page.getByLabel("Lock Video Media").check();
      await button("Generate photobook").click();
      await button("Save JSON").waitFor({timeout:90000});
      const generatedBook = await read("book");
      assert.equal(generatedBook.settings.default_photo_fitting, "fit");
      const required = generatedBook.pages.flatMap(page => page.photos).filter(photo => photo.film_clip_id);
      assert.deepEqual(required.map(photo => photo.film_clip_id).sort(),
        edited.clips.filter(clip => clip.kind === "video").map(clip => clip.id).sort());
      assert.ok(required.every(photo => photo.source_in_ms <= photo.frame_ms && photo.frame_ms < photo.source_out_ms));
      await button("Rotate photo right 90°").click();
      await page.getByLabel("Photo framing").selectOption("crop");
      await button("Replace").click();
      let bookDialog = page.getByRole("dialog");
      await bookDialog.getByLabel("Replacement media type").selectOption("video");
      await bookDialog.locator(".source-preview img").waitFor();
      await button("Cancel", bookDialog).click();
      await button("Replace").click();
      bookDialog = page.getByRole("dialog");
      await bookDialog.getByLabel("Replacement media type").selectOption("video");
      await bookDialog.getByLabel("Still frame time (s)").fill("2.100");
      await bookDialog.getByLabel("Still frame time (s)").press("Tab");
      await button("Confirm replace", bookDialog).click();
      await button("Save JSON").click();
      await page.getByText("Saved photobook edit.", {exact:true}).waitFor();
      const finalBook = await read("book");
      const placement = finalBook.pages[0].photos[0];
      assert.equal(placement.frame_ms, 2100);
      assert.equal(placement.rotation_degrees, 90);
      assert.equal(placement.fit, "crop");
      assert.deepEqual(finalBook.pages.slice(1), generatedBook.pages.slice(1));
      await open();
      await button("Photobook").click();
      await page.getByText("90°", {exact:true}).waitFor();
      await button("Export PPTX").click();
      await page.getByText(/^Exported .*book.pptx/).waitFor({timeout:90000});
      await button("Export PDF").click();
      await page.getByText(/^Exported .*book.pdf/).waitFor({timeout:90000});
    }
    await button("Export").click();
    await page.getByLabel("Export mode").selectOption("video");
    await button("Start export").click();
    await page.getByText(/^Exported .*mp4/).waitFor({timeout:90000});

    assert.deepEqual(errors, []);
    console.log(v7 ? "V7 film and photobook workflows passed in Chromium." :
      "V6 UI passed with manual and browser soundtrack selection, candidate preview, slip, rotation, JSON reopen, and MP4 export.");
  } catch (error) {
    await page.screenshot({path: path.resolve("cache", "v6-ui-failure.png"), fullPage:true});
    throw error;
  } finally { await browser.close(); }
})().catch(error => {console.error(error); process.exitCode = 1;});
