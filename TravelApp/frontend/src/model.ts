export type Page = "projects" | "library" | "film" | "book" | "export";
export type Label = { label: string; score: number };
export type Preferences = { pinned: string[]; excluded: string[] };
export type Project = { id: string; name: string; updated: string; folders: string[]; settings: { preferences?: Preferences; suggestions?: Record<string, Media["suggestion"]>; scene_labels?: Record<string, Label[]>; export_settings?: { mode: string; destination: string }; soundtrack_draft?: Music; shot_plan?: ShotPlan } };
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
  id: string; duration_ms: number; timeline_ms: number; source_in_ms: number; source_out_ms: number;
  fit: "fit" | "crop" | "blur"; transition: "cut" | "soft"; title: string; rotation_degrees?: 0 | 90 | 180 | 270; motion?: boolean; locked?: boolean;
};
export type Film = {
  schema_version: 1; kind: "travel"; project_id: string; folders: string[]; music: Music;
  duration_ms: number; style: Style; shot_plan?: ShotPlan; clips: Clip[]; snap: boolean; seed: number; omitted_media_ids?: string[];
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

export function adjustBoundary(film: Film, index: number, amount: number) {
  if (index < 0 || index >= film.clips.length - 1) return film;
  const clips = film.clips.map(clip => ({ ...clip }));
  const current = clips[index], next = clips[index + 1];
  const minimum = Math.ceil(1000 / film.render.fps);
  const lower = current.timeline_ms + minimum;
  const upper = next.timeline_ms + next.duration_ms - minimum;
  if (lower > upper) return film;
  let boundary = Math.max(lower, Math.min(upper, current.timeline_ms + amount));
  if (film.snap) {
    const beats = film.audio_analysis.beats.filter(beat => beat >= lower && beat <= upper && Math.abs(beat - boundary) <= 175);
    if (beats.length) boundary = beats.reduce((near, beat) => Math.abs(beat - boundary) < Math.abs(near - boundary) ? beat : near);
  }
  next.duration_ms += next.timeline_ms - boundary;
  current.duration_ms = boundary - current.timeline_ms;
  current.locked = next.locked = true;
  return { ...film, clips: place(clips) };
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
