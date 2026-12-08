const assert = require("node:assert/strict");
const path = require("node:path");
const vm = require("node:vm");
const { buildSync } = require("../frontend/node_modules/esbuild");

const source = path.join(__dirname, "../frontend/src/model.ts");
const [{ text }] = buildSync({ entryPoints: [source], bundle: true, format: "cjs", write: false }).outputFiles;
const moduleScope = { exports: {} };
vm.runInNewContext(text, { module: moduleScope });
const { deleteClip, place } = moduleScope.exports;

const previous = { id: "prev", media_id: "prev", kind: "video", duration_ms: 2000,
  source_in_ms: 2000, source_out_ms: 4000, fit: "blur", transition: "soft", title: "Keep", locked: true };
const removed = { id: "removed", media_id: "removed", kind: "video", duration_ms: 2000 };
const next = { id: "next", media_id: "next", kind: "video", duration_ms: 2000,
  source_in_ms: 3000, source_out_ms: 5000, rotation_degrees: 90 };
const image = { id: "image", media_id: "image", kind: "image", duration_ms: 2000,
  source_in_ms: 0, source_out_ms: 0, motion: true };

function run(clips, at, lengths) {
  const timeline = place(clips);
  const duration_ms = clips.reduce((sum, clip) => sum + clip.duration_ms, 0);
  const film = { clips: timeline, duration_ms, music: { start_ms: 250, end_ms: duration_ms + 250 } };
  const result = deleteClip(film, at, new Map(Object.entries(lengths)));
  let cursor = 0;
  for (const clip of result.film.clips) {
    assert.equal(clip.timeline_ms, cursor);
    cursor += clip.duration_ms;
    if (clip.kind === "video" && lengths[clip.media_id]) {
      assert.ok(clip.source_in_ms >= 0 && clip.source_out_ms > clip.source_in_ms);
      assert.ok(clip.source_out_ms <= lengths[clip.media_id]);
    }
  }
  assert.equal(cursor, duration_ms);
  assert.equal(result.film.music, film.music);
  assert.equal(result.film.omitted_media_ids[0], clips[at].media_id);
  assert.equal(film.clips[at].id, clips[at].id);
  return result;
}

const windowOf = clip => [clip.source_in_ms, clip.source_out_ms, clip.duration_ms];
let result = run([previous, removed, next], 1, { prev: 8000, next: 8000 });
assert.deepEqual(windowOf(result.film.clips[1]), [1000, 5000, 4000]);
assert.equal(result.film.clips[1].rotation_degrees, 90);
assert.equal(result.holdMs, 0);
assert.equal(result.lockedNeighbors, false);
assert.equal(result.focus, next.id);
assert.deepEqual(windowOf(result.film.clips[0]), windowOf(previous));

result = run([removed, next], 0, { next: 8000 });
assert.deepEqual(windowOf(result.film.clips[0]), [1000, 5000, 4000]);
result = run([previous, removed], 1, { prev: 8000 });
assert.deepEqual(windowOf(result.film.clips[0]), [2000, 6000, 4000]);
assert.equal(result.film.clips[0].title, previous.title);
assert.equal(result.lockedNeighbors, true);

const short = { ...next, source_in_ms: 0, source_out_ms: 2000 };
result = run([previous, removed, short], 1, { prev: 8000, next: 2500 });
assert.deepEqual(windowOf(result.film.clips[1]), [0, 2500, 2500]);
assert.deepEqual(windowOf(result.film.clips[0]), [2000, 5500, 3500]);
result = run([removed, short], 0, { next: 2500 });
assert.deepEqual(windowOf(result.film.clips[0]), [0, 2500, 4000]);
assert.equal(result.holdMs, 1500);
result = run([removed, short], 0, {});
assert.equal(result.holdMs, 2000);
assert.equal(result.durationUnknown, true);
result = run([removed, image], 0, {});
assert.deepEqual(windowOf(result.film.clips[0]), [0, 0, 4000]);
assert.equal(result.film.clips[0].motion, true);
assert.equal(result.holdMs, 0);
assert.equal(deleteClip({ clips: [next] }, 0, new Map()), null);
const fast = { ...next, playback_rate: 2, source_in_ms: 3000, source_out_ms: 7000 };
result = run([removed, fast], 0, { next: 8000 });
assert.deepEqual(windowOf(result.film.clips[0]), [0, 8000, 4000]);
assert.equal(result.holdMs, 0);
result = run([removed, fast], 0, { next: 6000 });
assert.deepEqual(windowOf(result.film.clips[0]), [0, 6000, 4000]);
assert.equal(result.holdMs, 1000);
console.log("Timeline deletion passed for both directions, bounded fallback, photos, and retimed clips.");
