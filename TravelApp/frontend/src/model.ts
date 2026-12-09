export type Page = "projects" | "library" | "film" | "book" | "export";
export type Label = { label: string; score: number };
export type SamplingDateRange = { enabled: boolean; start: string; end: string };
export const unrestrictedDates: SamplingDateRange = { enabled: false, start: "", end: "" };
export const focusLabels = ["landscape", "human", "animal", "city", "architecture", "food"] as const;
export type SamplingFocus = { mode: "auto" | "custom"; labels: (typeof focusLabels)[number][]; strength: number };
export const autoFocus: SamplingFocus = { mode: "auto", labels: [], strength: 70 };
export type Preferences = { pinned: string[]; excluded: string[] };
export type Project = { id: string; name: string; updated: string; folders: string[]; settings: { sampling_focus?: SamplingFocus; sampling_date_range?: SamplingDateRange; preferences?: Preferences; suggestions?: Record<string, Media["suggestion"]>; scene_labels?: Record<string, Label[]>; export_settings?: { mode: string; destination: string }; soundtrack_draft?: Music; shot_plan?: ShotPlan } };
export type Branch = { name: string; path: string; children: Branch[] };
export type Stamp = { source: string; value: string; utc: string | null; confidence: string };
export type Media = {
  id: string; path: string; kind: "image" | "video" | null; width: number; height: number;
  duration_ms?: number; representative_ms?: number; gps?: [number, number] | null; missing: boolean; error?: string; event: string; day: string | null;
  capture: Stamp | null; timestamps: Record<string, Stamp | null>; manual?: string;
  suggestion?: { day: string; event: string; similarity: number };
  scene_labels?: Label[];
};
export type Ref = { media_id: string; path: string; kind: "image" | "video" };
export type Music = { path: string; display_name?: string; length_ms: number; start_ms: number; end_ms: number; waveform: number[] };
export type ShotPlan = { mode: "auto" | "exact" | "approximate"; target?: number };
export type Style = "Cinematic" | "Dynamic" | "Diary";
export type Clip = Ref & {
  id: string; duration_ms: number; timeline_ms: number; source_in_ms: number; source_out_ms: number; playback_rate?: number;
  fit: "fit" | "crop" | "blur"; transition: "cut" | "soft"; title: string; title_full_clip?: boolean; rotation_degrees?: 0 | 90 | 180 | 270; motion?: boolean; locked?: boolean;
};
export type OverlayBase = {
  id: string; start_ms: number; end_ms: number; layer: number; visible: boolean;
  x: number; y: number; width: number; height: number;
};
export type TextOverlay = OverlayBase & {
  type: "text"; text: string; font_family: "sans" | "serif" | "cjk"; font_size: number;
  bold: boolean; italic: boolean; align: "left" | "center" | "right";
  text_color: string; text_opacity: number; background_enabled: boolean;
  background_color: string; background_opacity: number; padding: number; radius: number;
};
export type ImageOverlay = OverlayBase & {
  type: "image"; asset: string; name: string; opacity: number; rotation: 0 | 90 | 180 | 270;
};
export type Overlay = TextOverlay | ImageOverlay;
export type Film = {
  schema_version: 1; kind: "travel"; project_id: string; folders: string[]; music: Music;
  duration_ms: number; style: Style; shot_plan?: ShotPlan; sampling_focus?: SamplingFocus; clips: Clip[]; snap: boolean; seed: number; omitted_media_ids?: string[];
  overlays?: Overlay[];
  audio_analysis: { beats: number[]; energy: number[]; tempo: number | null };
  render: { width: number; height: number; fps: number; ambient?: boolean };
};
export type Photo = Ref & { frame_ms: number; placement_id?: string; film_clip_id?: string;
  source_in_ms?: number; source_out_ms?: number; rotation_degrees?: 0 | 90 | 180 | 270; fit: "fit" | "crop"; crop_x: number; crop_y: number };
export type Template = "cover" | "chapter" | "single" | "pair" | "grid" | "closing";
export type BookPage = { id: string; template: Template; title: string; caption: string; photos: Photo[]; background: string; color: string };
export type BookSettings = {
  title: string; pages: number; density: number; size: "A4" | "A5"; font: "sans" | "serif"; orientation: "portrait" | "landscape";
  theme: "Alpine" | "Sand" | "Midnight"; grouping: "date" | "folder" | "none"; captions: boolean; coordinates?: boolean; default_photo_fitting?: Photo["fit"]; lock_video_media?: boolean;
};
export type Book = {
  schema_version: 1; kind: "book"; project_id: string; folders: string[]; book_id: string; settings: BookSettings;
  pages: BookPage[]; size_mm: [number, number];
};
export type Job = {
  id: string; project: string; action: string; options: Record<string, unknown>; status: string; progress: number; message: string; logs: string[];
  result?: { edit?: Film | Book; warnings?: string[]; suggestions?: Record<string, Media["suggestion"]>; scene_labels?: Record<string, Label[]>; preview?: string; files?: string[];
    preview_cache?: { full_cache_hit: boolean; reused_shots: number; rendered_shots: number };
    new?: number; reused?: number; changed?: number; errors?: {path: string; error: string}[]; unavailable_folders?: string[]; analyzed?: number };
};
export type Export = { id: number; kind: string; path: string; created: string };
export type Run = (action: string, options?: Record<string, unknown>) => Promise<void>;
export type Pick = (kind: "folder" | "file" | "save" | "music", prompt: string) => Promise<string | null>;

export const activeJob = (job?: Job | null) => !!job && ["queued", "running", "cancelling"].includes(job.status);
export const filename = (path: string) => path.split(/[\\/]/).at(-1) || path;
export const scope = (path: string, root: string) => {
  const normalized = (value: string) => /^(?:[A-Za-z]:|\\\\)/.test(value) ? value.replaceAll("\\", "/").toLowerCase() : value;
  const key = normalized(path), ancestor = normalized(root).replace(/\/$/, "");
  return key === ancestor || key.startsWith(ancestor + "/");
};
export const endpoint = (id: string, path = "") => "/api/projects/" + id + path;
export const thumbnail = (id: string, media: string, at = 0) => endpoint(id, "/thumbnail/" + media + "?t=" + at);
export const bookStill = (id: string, media: string, at = 0, rotation = 0, large = false) =>
  thumbnail(id, media, at) + "&exact=true&rotation=" + rotation + "&large=" + large;
export function clock(value: number, precise = false) {
  const whole = Math.max(0, Math.floor(value / 1000));
  const base = Math.floor(whole / 60) + ":" + String(whole % 60).padStart(2, "0");
  return precise ? base + "." + String(Math.max(0, Math.round(value) % 1000)).padStart(3, "0") : base;
}

export async function api<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const response = await fetch(path, { method, headers: body === undefined ? {} : { "Content-Type": "application/json" },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }) });
  const payload = await response.json();
  if (!response.ok) throw new Error(typeof payload.detail === "string" ? payload.detail : "The request could not be completed.");
  return payload as T;
}

export function place(clips: Clip[]) {
  let cursor = 0;
  return clips.map(clip => {
    const positioned = { ...clip, timeline_ms: cursor };
    cursor += clip.duration_ms;
    return positioned;
  });
}

export function newClip(media: Media, duration: number): Clip {
  return { id: crypto.randomUUID(), media_id: media.id, path: media.path, kind: media.kind!, duration_ms: duration,
    timeline_ms: 0, source_in_ms: 0, source_out_ms: Math.min(duration, media.duration_ms || 0),
    title: "", fit: "fit", transition: "cut", locked: true };
}

export function boundaryLimits(film: Film, index: number) {
  const current = film.clips[index], next = film.clips[index + 1];
  const minimum = Math.ceil(1000 / film.render.fps);
  return { lower: current.timeline_ms + minimum, upper: next.timeline_ms + next.duration_ms - minimum };
}

export function adjustBoundary(film: Film, index: number, amount: number) {
  if (index < 0 || index >= film.clips.length - 1) return film;
  const { lower, upper } = boundaryLimits(film, index);
  const current = film.clips[index], next = film.clips[index + 1];
  if (lower > upper) return film;
  let boundary = Math.max(lower, Math.min(upper, current.timeline_ms + amount));
  if (boundary === next.timeline_ms) return film;
  if (film.snap) {
    const beats = film.audio_analysis.beats.filter(beat => beat >= lower && beat <= upper && Math.abs(beat - boundary) <= 175);
    if (beats.length) boundary = beats.reduce((near, beat) => Math.abs(beat - boundary) < Math.abs(near - boundary) ? beat : near);
  }
  if (boundary === next.timeline_ms) return film;
  const clips = [...film.clips];
  clips[index] = { ...current, duration_ms: boundary - current.timeline_ms, locked: true };
  clips[index + 1] = { ...next, duration_ms: next.duration_ms + next.timeline_ms - boundary, locked: true };
  return { ...film, clips: place(clips) };
}

export function deleteClip(film: Film, index: number, durations: ReadonlyMap<string, number>) {
  if (film.clips.length < 2 || !film.clips[index]) return null;
  const clips = [...film.clips];
  const [removed] = clips.splice(index, 1);
  const primary = Math.min(index, clips.length - 1);
  let remaining = removed.duration_ms;

  // Keep the existing next-then-previous rule. Only try the other adjacent
  // shot if the primary shot cannot fill the deleted time with real media.
  for (const neighbor of new Set([primary, index - 1])) {
    const clip = clips[neighbor];
    if (!clip || !remaining) continue;
    if (clip.kind === "image") {
      clips[neighbor] = { ...clip, duration_ms: clip.duration_ms + remaining, locked: true };
      remaining = 0;
      break;
    }
    const total = durations.get(clip.media_id) || 0;
    if (total <= clip.source_in_ms) continue;
    const rate = clip.playback_rate ?? 1;
    const additional = Math.min(remaining, Math.max(0, Math.floor(total / rate) - clip.duration_ms));
    if (!additional && neighbor !== primary) continue;
    const duration = clip.duration_ms + additional;
    let start = clip.source_in_ms;
    let end = Math.min(clip.source_out_ms, total);
    const sourceLength = Math.ceil(duration * rate);
    if (neighbor === index) start = Math.max(0, start - Math.ceil(additional * rate));
    end = Math.min(total, Math.max(end, start + sourceLength));
    start = Math.max(0, Math.min(start, end - sourceLength));
    if (additional || start !== clip.source_in_ms || end !== clip.source_out_ms) {
      clips[neighbor] = { ...clip, source_in_ms: start, source_out_ms: end, duration_ms: duration, locked: true };
    }
    remaining -= additional;
  }

  if (remaining) {
    const clip = clips[primary];
    clips[primary] = { ...clip, duration_ms: clip.duration_ms + remaining, locked: true };
  }
  const recipient = clips[primary];
  const original = film.clips[primary < index ? primary : primary + 1];
  const total = durations.get(recipient.media_id);
  const holdMs = recipient !== original && recipient.kind === "video" ? Math.max(0,
    recipient.duration_ms - Math.max(0, Math.min(recipient.source_out_ms, total ?? recipient.source_out_ms) - recipient.source_in_ms) /
      (recipient.playback_rate ?? 1)) : 0;
  return {
    film: { ...film, clips: place(clips), omitted_media_ids: [...new Set([...(film.omitted_media_ids || []), removed.media_id])] },
    focus: recipient.id,
    holdMs,
    durationUnknown: remaining > 0 && total === undefined,
    lockedNeighbors: clips.some((clip, position) => {
      const before = film.clips[position < index ? position : position + 1];
      return clip !== before && before.locked;
    }),
  };
}

export const templates: Record<Template, number> = { cover: 1, chapter: 1, single: 1, pair: 2, grid: 4, closing: 0 };
export const themes = {
  Alpine: { background: "#F1F5FA", color: "#102948" },
  Sand: { background: "#FAF1E4", color: "#3B2E22" },
  Midnight: { background: "#152D46", color: "#F2F7FC" },
};
export const defaults = (title: string): BookSettings => ({
  title, pages: 8, density: 2, size: "A5", font: "sans", orientation: "landscape", theme: "Alpine",
  grouping: "date", captions: true,
});
export function representativeFrame(media: Media) {
  if (media.kind !== "video") return 0;
  const duration = media.duration_ms || 0;
  return Math.round(Math.max(0, Math.min(Math.max(0, duration - 100),
    media.representative_ms ?? duration / 2)));
}

export const newPhoto = (media: Media): Photo => ({
  media_id: media.id, path: media.path, kind: media.kind!, placement_id: crypto.randomUUID(),
  frame_ms: representativeFrame(media), fit: "crop", crop_x: .5, crop_y: .5,
});
