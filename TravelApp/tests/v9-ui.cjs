const assert = require("node:assert/strict");
const { chromium } = require(process.env.TRAVELAPP_PLAYWRIGHT || "playwright");
const base = process.env.TRAVELAPP_URL || "http://127.0.0.1:8780";

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.TRAVELAPP_CHROME, headless: true });
  const page = await browser.newPage();
  const errors = [];
  const started = [];
  page.on("pageerror", error => errors.push(error.message));
  page.on("request", request => {
    if (request.method() === "POST" && /\/jobs\/(film|analyze)$/.test(request.url())) started.push(request.url());
  });
  const button = name => page.getByRole("button", { name, exact: true });
  const get = async url => (await page.request.get(base + url)).json();
  const open = async () => {
    await page.goto(base);
    await button("Open").click();
    await button("Film editor").click();
    await page.getByText("Sampling Focus", {exact: true}).waitFor();
  };
  try {
    await open();
    const [project] = await get("/api/projects");
    const endpoint = "/api/projects/" + project.id;
    const current = () => get(endpoint + "/edits/travel");
    const initial = await current();
    const pressed = name => button(name).getAttribute("aria-pressed");
    assert.equal(initial.sampling_focus, undefined);
    assert.equal(await pressed("Auto"), "true");

    async function changed(change) {
      const patched = page.waitForResponse(response => response.request().method() === "PATCH" &&
        response.url().endsWith(endpoint));
      await change();
      const response = await patched;
      assert.ok(response.ok());
      return (await response.json()).settings.sampling_focus;
    }
    await changed(() => button("Landscape").click());
    await changed(() => button("Human").click());
    assert.deepEqual((await changed(() => button("Animal").click())).labels, ["landscape", "human", "animal"]);
    assert.equal(await button("Auto generate").isDisabled(), true);
    assert.equal(await button("Resample unlocked clips").isDisabled(), true);
    await page.getByText("Custom Focus requires Smart Mode.").waitFor();

    const strength = page.getByRole("slider", { name: "Focus Strength" });
    assert.equal(await strength.inputValue(), "70");
    assert.equal((await changed(() => strength.press("End"))).strength, 100);
    assert.deepEqual(await current(), initial);
    assert.deepEqual(started, []);

    await open();
    assert.equal(await pressed("Landscape"), "true");
    assert.equal(await pressed("Human"), "true");
    assert.equal(await pressed("Animal"), "true");
    assert.equal(await strength.inputValue(), "100");
    const reset = await changed(() => button("Auto").click());
    assert.deepEqual(reset, { mode: "auto", labels: [], strength: 100 });
    assert.equal(await pressed("Landscape"), "false");
    assert.equal(await button("Auto generate").isEnabled(), true);
    await changed(() => button("Food").click());
    await changed(() => button("City").click());
    await changed(() => button("Architecture").click());

    await button("Switch to Smart Mode").click();
    assert.equal(await page.getByLabel("Analysis mode").inputValue(), "smart");
    async function filmJob(label) {
      const submitted = page.waitForResponse(response => response.request().method() === "POST" &&
        response.url().endsWith(endpoint + "/jobs/film"));
      await button(label).click();
      const job = await (await submitted).json();
      const deadline = Date.now() + 120000;
      while (Date.now() < deadline) {
        const state = await get("/api/jobs/" + job.id);
        if (state.status === "done") {
          await button("Cancel").waitFor({ state: "hidden" });
          return state.result;
        }
        assert.ok(["queued", "running"].includes(state.status), state.message);
        await new Promise(resolve => setTimeout(resolve, 300));
      }
      throw new Error("Timed out waiting for " + label);
    }
    const generated = await filmJob("Auto generate");
    assert.ok(generated.focus_analysis.classified > 0);
    assert.deepEqual(generated.edit.sampling_focus.labels, ["city", "architecture", "food"]);
    assert.equal(generated.edit.duration_ms, initial.duration_ms);
    await page.locator(".shot").first().click();
    await page.getByLabel("Keep this shot when resampling", {exact: true}).check();
    const resampled = await filmJob("Resample unlocked clips");
    assert.equal(resampled.focus_analysis.classified, 0);
    assert.ok(resampled.focus_analysis.cached > 0);
    assert.deepEqual(resampled.edit.clips[0], { ...generated.edit.clips[0], locked: true });
    assert.deepEqual(resampled.edit.clips.map(clip => [clip.timeline_ms, clip.duration_ms]),
      generated.edit.clips.map(clip => [clip.timeline_ms, clip.duration_ms]));
    assert.deepEqual(errors, []);
    assert.equal(started.length, 2);
    console.log(JSON.stringify({ generated: generated.focus_analysis, resampled: resampled.focus_analysis }));
    console.log("V9 Chromium workflow passed.");
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
