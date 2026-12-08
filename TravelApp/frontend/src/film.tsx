import { useEffect, useRef, useState } from "react";
import { Icon } from "./icons";
import { SourcePreferences } from "./source-preferences";
import { ReplaceMedia } from "./replace-media";
import { SourceWindow } from "./source-window";
import type { SourceRange } from "./source-window";
import { adjustBoundary, api, autoFocus, clock, deleteClip, endpoint, filename, focusLabels, newClip, place, scope, thumbnail } from "./model";
import type { Clip, Film, Media, Music, Pick, Project, Run, SamplingFocus, ShotPlan, Style } from "./model";

const playbackRates = [0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4, 5, 6, 7, 8, 9, 10];

type Props = {
  project: Project; rows: Media[]; film: Film | null; change(film: Film): void; save(film: Film, target?: string): Promise<void>;
  onSoundtrack(track: Music): void;
  onShotPlan(plan: ShotPlan): Promise<void>;
  patch(body: object): Promise<void>; patching: boolean; completedGeneration?: string;
  preview: string; busy: boolean; pick: Pick; run: Run; action(operation: () => Promise<void>): Promise<void>; alert(text: string, bad?: boolean): void;
};

function Waveform({ music, playhead, seek, change, disabled }: {
  music: Music; playhead: number; seek(ms: number): void; change(start: number, end: number): void; disabled: boolean;
}) {
  const max = music.length_ms;
  const start = music.start_ms / max * 100;
  const end = music.end_ms / max * 100;
  const pointer = (event: React.PointerEvent<HTMLElement>) => {
    const bounds = event.currentTarget.getBoundingClientRect();
    return Math.round(max * Math.max(0, Math.min(1, (event.clientX - bounds.left) / bounds.width)));
  };
  return <>
    <div className="waveform" onPointerDown={event => {
      event.currentTarget.setPointerCapture(event.pointerId);
      seek(pointer(event));
    }} onPointerMove={event => { if (event.currentTarget.hasPointerCapture(event.pointerId)) seek(pointer(event)); }}>
      <div className="wave-selection" style={{left: start + "%", width: end - start + "%"}}/>
      <svg aria-hidden="true" viewBox="0 0 500 56" preserveAspectRatio="none">
        {(music.waveform || []).map((height, index, data) => <line key={index} x1={index / data.length * 500}
          x2={index / data.length * 500} y1={28 - height * 26} y2={28 + height * 26}
          stroke={index / data.length * 100 >= start && index / data.length * 100 <= end ? "#3276d8" : "#8da3c2"} strokeWidth="1.1"/>)}
      </svg>
      <span className="wave-playhead" style={{ left: Math.min(100, playhead / max * 100) + "%" }}/>
      {(["start", "end"] as const).map(handle => <button key={handle} className={"trim-handle " + handle} type="button"
        disabled={disabled} aria-label={"Drag trim " + handle} style={{ left: (handle === "start" ? start : end) + "%" }}
        onPointerDown={event => { event.stopPropagation(); event.currentTarget.setPointerCapture(event.pointerId); }}
        onPointerMove={event => {
          if (!event.currentTarget.hasPointerCapture(event.pointerId)) return;
          event.stopPropagation();
          const bounds = event.currentTarget.parentElement!.getBoundingClientRect();
          const pos = Math.max(0, Math.min(max, Math.round(max * (event.clientX - bounds.left) / bounds.width)));
          if (handle === "start") change(Math.min(pos, music.end_ms - 100), music.end_ms);
          else change(music.start_ms, Math.max(pos, music.start_ms + 100));
        }} onKeyDown={event => {
          if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
          event.preventDefault();
          const offset = event.key === "ArrowLeft" ? -10 : 10;
          if (handle === "start") change(Math.max(0, Math.min(music.end_ms - 100, music.start_ms + offset)), music.end_ms);
          else change(music.start_ms, Math.min(max, Math.max(music.start_ms + 100, music.end_ms + offset)));
        }}/>)}
    </div>
    <div className="row wrap music-times"><span>Full track <strong>{clock(max, true)}</strong></span>
      <span>Selected length / film <strong>{clock(music.end_ms - music.start_ms, true)}</strong></span></div>
  </>;
}

function Milliseconds({ label, value, min = 0, max, commit, disabled = false }: {
  label: string; value: number; min?: number; max?: number; commit(value: number): void; disabled?: boolean;
}) {
  return <label className="field compact"><span>{label}</span><input type="number" min={min / 1000} step="0.001"
    {...(max === undefined ? {} : { max: max / 1000 })} key={value} aria-label={label}
    disabled={disabled} defaultValue={(value / 1000).toFixed(3)} onBlur={event => {
      const converted = Math.round(Number(event.target.value) * 1000);
      if (Number.isFinite(converted) && converted >= min && (max === undefined || converted <= max)) commit(converted);
      else event.target.value = (value / 1000).toFixed(3);
    }} onKeyDown={event => { if (event.key === "Enter") event.currentTarget.blur(); }}/></label>;
}

export function FilmEditor({ project, rows, film, change, save, onSoundtrack, onShotPlan, patch, patching, completedGeneration, preview, busy, pick, run, action, alert }: Props) {
  const [music, setMusic] = useState<Music | null>(() => {
    const draft = project.settings.soundtrack_draft;
    return draft && draft.path !== film?.music.path ? draft : film?.music || draft || null;
  });
  const [musicPath, setMusicPath] = useState(music?.display_name || music?.path || "");
  const [loadingMusic, setLoadingMusic] = useState(false);
  const [audioVersion, setAudioVersion] = useState(0);
  const musicFile = useRef<HTMLInputElement>(null);
  const [plan, setPlan] = useState<ShotPlan>(film?.shot_plan || project.settings.shot_plan || {mode: "auto"});
  function updatePlan(next: ShotPlan) {
    setPlan(next);
    if (next.mode !== "auto" && (!Number.isInteger(next.target) || (next.target || 0) < 1)) return;
    if (film) change({...film, shot_plan: next});
    else void action(() => onShotPlan(next));
  }
  const [style, setStyle] = useState<Style>(film?.style || "Cinematic");
  const [mode, setMode] = useState("fast");
  const focus = project.settings.sampling_focus ?? film?.sampling_focus ?? autoFocus;
  const [strength, setStrength] = useState(focus.strength);
  useEffect(() => setStrength(focus.strength), [focus.strength]);
  const focusNeedsSmart = focus.mode === "custom" && mode !== "smart";
  const saveFocus = (next: SamplingFocus) => action(async () => {
    try { await patch({settings: {sampling_focus: next}}); }
    catch (error) { setStrength(focus.strength); throw error; }
  });
  function toggleFocus(label: SamplingFocus["labels"][number]) {
    const labels = focus.labels.includes(label) ? focus.labels.filter(item => item !== label) : [...focus.labels, label];
    void saveFocus({mode: labels.length ? "custom" : "auto", labels, strength});
  }
  function commitStrength(value: number) {
    if (value !== focus.strength && !patching) void saveFocus({...focus, strength: value});
  }
  const [ambient, setAmbient] = useState(film?.render.ambient || false);
  const [audioPosition, setAudioPosition] = useState(0);
  const [lowQuality, setLowQuality] = useState(true);
  const [playhead, setPlayhead] = useState(0);
  const [focused, setFocused] = useState("");
  const [source, setSource] = useState("");
  const [replaceOpen, setReplaceOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [slipOpen, setSlipOpen] = useState(false);
  const [undo, setUndo] = useState<Film[]>([]);
  const [redo, setRedo] = useState<Film[]>([]);
  useEffect(() => {
    if (!completedGeneration) return;
    setPlayhead(0);
    setFocused("");
    setUndo([]);
    setRedo([]);
  }, [completedGeneration]);
  const audio = useRef<HTMLAudioElement>(null);
  const video = useRef<HTMLVideoElement>(null);
  const dragged = useRef("");
  const lockedUI = busy || deleting;
  const activeFilm = useRef(film);
  useEffect(() => {
    activeFilm.current = film;
    return () => { activeFilm.current = null; };
  }, [film]);
  const musicGuide = film?.music;
  useEffect(() => {
    if (musicGuide && musicGuide.path === music?.path) {
      setMusic(musicGuide);
      setMusicPath(musicGuide.display_name || musicGuide.path);
    }
  }, [musicGuide]);
  const index = film?.clips.findIndex(clip => clip.id === focused) ?? -1;
  const currentIndex = index >= 0 ? index : 0;
  const current = film?.clips[currentIndex];
  const display = film?.clips.findLast(clip => clip.timeline_ms <= playhead) || current;
  const library = rows.filter(row => row.kind && !row.missing && !row.error &&
    project.folders.some(root => scope(row.path, root)));
  const picked = library.find(row => row.id === source);
  const currentSource = library.find(row => row.id === current?.media_id);

  function edit(next: Film) {
    if (!film || next === film) return;
    setUndo(stack => [...stack.slice(-39), film]);
    setRedo([]);
    change(next);
  }

  function changeClip(patch: Partial<Clip>) {
    if (!film || !current) return;
    edit({ ...film, clips: film.clips.map(clip => clip.id === current.id ? { ...clip, ...patch, locked: true } : clip) });
  }

  function changeSpeed(playback_rate: number) {
    if (!current || current.kind !== "video" || playback_rate === (current.playback_rate ?? 1)) return;
    const availableEnd = currentSource?.duration_ms ?? current.source_out_ms;
    const desiredEnd = current.source_in_ms + Math.ceil(current.duration_ms * playback_rate);
    const source_out_ms = Math.min(availableEnd, desiredEnd);
    changeClip({playback_rate, source_out_ms: source_out_ms > current.source_in_ms ? source_out_ms : current.source_out_ms});
  }

  function swap(from: string, to: string) {
    if (!film || from === to) return;
    const clips = [...film.clips];
    const old = clips.findIndex(clip => clip.id === from);
    const destination = clips.findIndex(clip => clip.id === to);
    if (old < 0 || destination < 0) return;
    const [clip] = clips.splice(old, 1);
    clips.splice(destination, 0, { ...clip, locked: true });
    edit({ ...film, clips: place(clips.map(item => ({ ...item, locked: true }))) });
    setFocused(from);
  }

  function replace(candidate: Media, insert = false, range?: SourceRange) {
    if (!film || !current) return;
    const clips = [...film.clips];
    const minimum = Math.ceil(1000 / film.render.fps);
    if (insert && current.duration_ms < minimum * 2) { alert("Select a longer clip to split and insert the new shot.", true); return; }
    const duration = insert ? Math.floor(current.duration_ms / 2) : current.duration_ms;
    const generated = newClip(candidate, duration);
    const incoming = insert ? generated : {...current, media_id: generated.media_id, path: generated.path,
      kind: generated.kind, source_in_ms: generated.source_in_ms, source_out_ms: generated.source_out_ms,
      playback_rate: generated.kind === "video" ? current.playback_rate : undefined,
      ...range, locked: true};
    if (insert) clips.splice(currentIndex, 1, { ...current, duration_ms: current.duration_ms - duration, locked: true }, incoming);
    else clips[currentIndex] = incoming;
    edit({ ...film, clips: place(clips), omitted_media_ids: insert ? film.omitted_media_ids :
      [...new Set([...(film.omitted_media_ids || []), current.media_id])] });
    setFocused(incoming.id);
    setReplaceOpen(false);
  }

  async function remove() {
    if (!film || deleting || film.clips.length < 2) return;
    setDeleting(true);
    const durations = new Map<string, number>();
    try {
      const neighbors = [film.clips[currentIndex + 1], film.clips[currentIndex - 1]];
      const mainNeighbor = neighbors[0] ?? neighbors[1];
      const videos = new Set(mainNeighbor?.kind === "video"
        ? neighbors.filter(clip => clip?.kind === "video").map(clip => clip.media_id) : []);
      await Promise.allSettled([...videos].map(async media => {
        const { duration_ms } = await api<{ duration_ms: number }>(endpoint(project.id, "/source-duration/" + media));
        if (duration_ms > 0) durations.set(media, duration_ms);
      }));
      if (activeFilm.current !== film) return;
      const result = deleteClip(film, currentIndex, durations);
      if (!result) return;
      edit(result.film);
      setFocused(result.focus);
      const notices = [];
      if (result.durationUnknown) notices.push("Source duration could not be verified. The existing source window was kept.");
      if (result.holdMs) notices.push(`The extended clip has a ${clock(Math.round(result.holdMs), true)} final-frame hold.`);
      if (result.lockedNeighbors) notices.push("Deletion adjusted an adjacent shot marked Keep this shot when resampling.");
      if (notices.length) alert(notices.join(" "));
    } finally { setDeleting(false); }
  }

  function seek(ms: number) {
    setPlayhead(ms);
    if (video.current) video.current.currentTime = ms / 1000;
  }

  async function loadMusic(selection: string | File) {
    setLoadingMusic(true);
    try {
      let track: Music;
      if (typeof selection === "string") {
        track = await api<Music>(endpoint(project.id, "/music"), "POST", {path: selection.trim()});
      } else {
        const response = await fetch(endpoint(project.id, "/music/import?name=" + encodeURIComponent(selection.name)),
          {method: "POST", headers: {"Content-Type": "application/octet-stream"}, body: selection});
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.detail || "Could not import the soundtrack.");
        track = payload;
      }
      setMusic(track); onSoundtrack(track); setMusicPath(track.display_name || track.path); setAudioPosition(0);
      setAudioVersion(version => version + 1);
    } finally { setLoadingMusic(false); }
  }

  async function browseMusic() {
    if ("pywebview" in window) {
      const path = await pick("music", "Choose a local soundtrack");
      if (path) await loadMusic(path);
    } else musicFile.current?.click();
  }

  function draftTrim(start_ms: number, end_ms: number) {
    if (music) setMusic({ ...music, start_ms, end_ms });
  }

  async function generate(resample: boolean) {
    if (!music || focusNeedsSmart || patching) return;
    await run("film", { music, style, mode, resample, shot_plan: plan, ambient: style === "Diary" && ambient });
  }

  return <div className="editor-stack">
    <div className="split film-main">
      <section className="panel section music-panel"><div className="section-header"><h2>Soundtrack</h2><Icon name="note"/></div>
        <label className="field"><span>Music file</span><input aria-label="Music file" value={musicPath}
          onChange={event => setMusicPath(event.target.value)} onKeyDown={event => {
            if (event.key === "Enter" && musicPath.trim() && !busy && !loadingMusic && musicPath !== music?.display_name) {
              void action(() => loadMusic(musicPath));
            }
          }}/></label>
        <div className="row wrap">
          <button disabled={busy || loadingMusic || !musicPath.trim() || musicPath === music?.display_name} onClick={() => void action(() => loadMusic(musicPath))}>Load music</button>
          <button className="icon-button" disabled={busy || loadingMusic} onClick={() => void action(browseMusic)}><Icon name="folder" size={17}/>Browse…</button>
          <small>{loadingMusic ? "Loading waveform…" : "MP3 / WAV / M4A / FLAC"}</small>
        </div>
        <input ref={musicFile} hidden type="file" accept=".mp3,.wav,.m4a,.flac,.aac,.ogg,.opus" onChange={event => {
          const file = event.target.files?.[0]; event.target.value = "";
          if (file) void action(() => loadMusic(file));
        }}/>
        {music ? <>
          <audio ref={audio} controls preload="metadata" src={endpoint(project.id, "/audio?v=" + audioVersion)}
            onTimeUpdate={() => setAudioPosition(Math.round((audio.current?.currentTime || 0) * 1000))}/>
          <Waveform music={music} playhead={audioPosition} seek={ms => { if (audio.current) audio.current.currentTime = ms / 1000; setAudioPosition(ms); }}
            change={draftTrim} disabled={busy}/>
          <div className="row wrap"><Milliseconds label="Trim start (s)" value={music.start_ms} max={music.end_ms - 100}
            commit={start => draftTrim(start, music.end_ms)} disabled={busy}/><Milliseconds label="Trim end (s)" value={music.end_ms}
            min={music.start_ms + 100} max={music.length_ms} commit={end => draftTrim(music.start_ms, end)} disabled={busy}/>
            <button onClick={() => {if (audio.current) {audio.current.currentTime = music.start_ms / 1000; void audio.current.play().catch(() => alert("Music playback is unavailable.", true));}}}>Play from trim start</button></div>
          </> : <p>Load a track to view its waveform and select the film duration.</p>}
        <div className="row wrap">
          <label className="field compact"><span>Editing style</span><select value={style} onChange={event => setStyle(event.target.value as Style)}>
            <option>Cinematic</option><option>Dynamic</option><option>Diary</option></select></label>
          <label className="field compact"><span>Analysis mode</span><select value={mode} onChange={event => setMode(event.target.value)}>
            <option value="fast">Fast Mode</option><option value="smart">Smart Mode</option></select></label>
          {style === "Diary" && <label className="check"><input type="checkbox" checked={ambient} onChange={event => setAmbient(event.target.checked)}/> Mix ambient sound</label>}
        </div>
        <div className="row wrap">
          <label className="field compact"><span>Shot count</span><select aria-label="Shot count" value={plan.mode} onChange={event => {
            const mode = event.target.value as ShotPlan["mode"];
            updatePlan(mode === "auto" ? {mode} : {mode, target: mode === "exact" ? 65 : 20});
          }}><option value="auto">Auto</option><option value="exact">Exact shot count</option><option value="approximate">Approximate shot count</option></select></label>
          {plan.mode === "exact" && <label className="field compact"><span>Exact shots</span><input aria-label="Exact shots" type="number" min={1} step={1}
            value={plan.target || ""} onChange={event => updatePlan({mode: "exact", target: +event.target.value})}/></label>}
          {plan.mode === "approximate" && <label className="field compact"><span>Target shots</span><select aria-label="Target shots" value={plan.target}
            onChange={event => updatePlan({mode: "approximate", target: +event.target.value})}>
            {[20, 50, 100, 150, 200].map(count => <option key={count} value={count}>Around {count}</option>)}</select></label>}
          {music && !!plan.target && <small>{((music.end_ms - music.start_ms) / plan.target / 1000).toFixed(2)} seconds per shot on average
            {(music.end_ms - music.start_ms) / plan.target < 750 ? " · Very fast pacing" : ""}</small>}
        </div>
        <fieldset className="focus-settings" disabled={lockedUI || patching}>
          <legend>Sampling Focus</legend>
          <div className="row wrap">
            <button type="button" aria-pressed={focus.mode === "auto"}
              onClick={() => void saveFocus({mode: "auto", labels: [], strength})}>Auto</button>
            {focusLabels.map(label => <button type="button" key={label} aria-pressed={focus.labels.includes(label)}
              onClick={() => toggleFocus(label)}>{label[0].toUpperCase() + label.slice(1)}</button>)}
          </div>
          {focus.mode === "custom" && <label className="field compact focus-strength">
            <span>Focus Strength · {strength}%</span><input type="range" aria-label="Focus Strength" min={0} max={100}
              value={strength} onChange={event => setStrength(+event.target.value)}
              onPointerUp={event => commitStrength(+event.currentTarget.value)}
              onBlur={event => commitStrength(+event.currentTarget.value)}
              onKeyUp={event => commitStrength(+event.currentTarget.value)}/>
            <small>Subject preference in sampling</small>
          </label>}
          {focusNeedsSmart && <div className="row wrap"><small>Custom Focus requires Smart Mode.</small>
            <button type="button" onClick={() => setMode("smart")}>Switch to Smart Mode</button></div>}
        </fieldset>
        <div className="row wrap"><button className="primary" disabled={lockedUI || loadingMusic || patching || focusNeedsSmart || !music || !library.length}
          onClick={() => void action(() => generate(false))}>Auto generate</button>
          <button disabled={lockedUI || loadingMusic || patching || focusNeedsSmart || !film || !music || !library.length} onClick={() => void action(() => generate(true))}>Resample unlocked clips</button></div>
      </section>
      <section className="panel section viewer"><div className="section-header"><h2>Film preview</h2>
        <div className="row wrap"><label className="check"><input type="checkbox" checked={lowQuality}
          onChange={event => setLowQuality(event.target.checked)}/>Low Quality</label>
          <button disabled={lockedUI || !film} onClick={() => void action(async () => {
            if (film) {await save(film); await run("preview", {low_quality: lowQuality});}
          })}>Build playback preview</button></div></div>
        <div className="video-frame">
          {preview ? <video ref={video} controls src={preview} onTimeUpdate={() => setPlayhead(Math.round((video.current?.currentTime || 0) * 1000))}/> :
            display ? <><img alt={filename(display.path)} src={thumbnail(project.id, display.media_id, display.source_in_ms)}
              className={(display.rotation_degrees || 0) % 180 ? "quarter-turn" : ""}
              style={{objectFit: display.fit === "crop" ? "cover" : "contain",
                transform: "translate(-50%, -50%) rotate(" + (display.rotation_degrees || 0) + "deg)"}}/>{display.title && <span className="preview-caption">{display.title}</span>}</> :
              <Icon name="film" size={36}/>}
        </div>
        {film && <div className="row"><input aria-label="Timeline playhead" type="range" max={film.duration_ms} value={Math.min(playhead, film.duration_ms)} onChange={event => seek(+event.target.value)}/>
          <small className="timecode">{clock(playhead, true)} / {clock(film.duration_ms, true)}</small></div>}
      </section>
    </div>
    {film && <section className="panel section timeline-editor"><div className="section-header"><div><h2>Timeline</h2>
      <p>{film.clips.length} {film.clips.length === 1 ? "shot" : "shots"} · {clock(film.duration_ms, true)} · {film.audio_analysis.tempo ? film.audio_analysis.tempo + " BPM" : "Tempo unavailable"}</p></div>
      <div className="row wrap"><button disabled={lockedUI || !undo.length} onClick={() => { const previous = undo.at(-1)!; setUndo(undo.slice(0, -1)); setRedo([...redo, film]); change(previous); }}>Undo</button>
        <button disabled={lockedUI || !redo.length} onClick={() => { const next = redo.at(-1)!; setRedo(redo.slice(0, -1)); setUndo([...undo, film]); change(next); }}>Redo</button>
        <button disabled={lockedUI} onClick={() => void action(async () => {await save(film); alert("Saved film edit.");})}>Save JSON</button>
        <button disabled={lockedUI} onClick={() => void action(async () => {
          const target = await pick("save", "New file path ending in .travel.json"); if (target) {await save(film, target); alert("Saved film JSON.");}
        })}>Save as</button></div>
    </div><fieldset disabled={lockedUI}>
      <div className="tracks">
        <div className="track-label">Music</div><div className="music-track" onClick={event => {
          const bounds = event.currentTarget.getBoundingClientRect(); seek(Math.round((event.clientX - bounds.left) / bounds.width * film.duration_ms));
        }}>
          <svg aria-hidden="true" viewBox="0 0 500 30" preserveAspectRatio="none">{film.audio_analysis.energy.map((value, position, energy) =>
            <line key={position} x1={position / energy.length * 500} x2={position / energy.length * 500} y1={15 - Math.min(14, value * 32)}
              y2={15 + Math.min(14, value * 32)} stroke="#8ab7ef"/>)}</svg>
          {film.audio_analysis.beats.map(beat => <span className="beat" title={clock(beat, true)} key={beat} style={{left: beat / film.duration_ms * 100 + "%"}}/>)}
          <span className="wave-playhead" style={{left: Math.min(100, playhead / film.duration_ms * 100) + "%"}}/>
        </div>
        <div className="track-label">Visual</div><div className="shot-track">{film.clips.map(clip =>
          <button key={clip.id} className={"shot " + (clip.id === current?.id ? "selected" : "")}
            draggable={!busy} onDragStart={event => {dragged.current = clip.id; event.dataTransfer.setData("text/plain", clip.id);}}
            onDragOver={event => event.preventDefault()} onDrop={event => {event.preventDefault(); swap(dragged.current, clip.id);}}
            style={{flexGrow: clip.duration_ms}} title={filename(clip.path)} onClick={() => {setFocused(clip.id); seek(clip.timeline_ms);}}>
            <img alt="" loading="lazy" src={thumbnail(project.id, clip.media_id, clip.source_in_ms)}
              style={{transform: "rotate(" + (clip.rotation_degrees || 0) + "deg)"}}/><span>{clock(clip.duration_ms, true)}</span>
          </button>)}</div>
        <div className="track-label">Titles</div><div className="title-track">{film.clips.map(clip => <span key={clip.id} title={clip.title}
          style={{flexGrow: clip.duration_ms}}>{clip.title}</span>)}</div>
      </div>
      {current && <div className="clip-editor">
        <div className="section-header"><div><h3>{filename(current.path)}</h3><small>{clock(current.timeline_ms, true)} · {current.kind}</small></div>
          <div className="row wrap"><button disabled={currentIndex === 0} onClick={() => swap(current.id, film.clips[currentIndex - 1].id)}>Move left</button>
            <button disabled={currentIndex === film.clips.length - 1} onClick={() => swap(current.id, film.clips[currentIndex + 1].id)}>Move right</button>
            <button className="danger" disabled={film.clips.length === 1} onClick={() => void action(remove)}>Delete clip</button></div></div>
        <div className="row wrap" aria-label="Source sampling preferences">
          <SourcePreferences project={project} media={current.media_id} patch={patch} action={action} disabled={patching}/>
        </div>
        <div className="row wrap"><select aria-label="Clip source" value={source} onChange={event => setSource(event.target.value)}>
          <option value="">Choose source media</option>{library.map(row => <option key={row.id} value={row.id}>{filename(row.path)} · {row.event}</option>)}</select>
          <button disabled={!library.length} onClick={() => setReplaceOpen(true)}>Replace</button>
          <button disabled={!picked} onClick={() => {if (picked) replace(picked, true);}}>Insert after</button></div>
        <div className="row wrap clip-fields">
          <Milliseconds label="Clip duration (s)" value={current.duration_ms} min={Math.ceil(1000 / film.render.fps)}
            disabled={film.clips.length === 1} commit={value => currentIndex < film.clips.length - 1 ? edit(adjustBoundary(film, currentIndex, value)) :
              edit(adjustBoundary(film, currentIndex - 1, film.clips[currentIndex - 1].duration_ms + current.duration_ms - value))}/>
          {current.kind === "video" && <><Milliseconds label="Source in (s)" value={current.source_in_ms} max={current.source_out_ms - 1}
            commit={source_in_ms => changeClip({ source_in_ms })}/><Milliseconds label="Source out (s)" value={current.source_out_ms}
            min={current.source_in_ms + 1} max={library.find(row => row.id === current.media_id)?.duration_ms}
            commit={source_out_ms => changeClip({ source_out_ms })}/>
            <label className="field compact"><span>Playback speed</span>
              <select value={current.playback_rate ?? 1} onChange={event => changeSpeed(+event.target.value)}>
                {current.playback_rate !== undefined && !playbackRates.includes(current.playback_rate) &&
                  <option value={current.playback_rate}>{current.playback_rate}×</option>}
                {playbackRates.map(rate => <option key={rate} value={rate}>{rate}×</option>)}
              </select>
            </label></>}
          <label className="field compact"><span>Framing</span><select value={current.fit} onChange={event => changeClip({ fit: event.target.value as Clip["fit"] })}>
            <option value="fit">Fit</option><option value="crop">Crop</option><option value="blur">Blurred background</option></select></label>
          <label className="field compact"><span>Transition</span><select value={current.transition} onChange={event => changeClip({ transition: event.target.value as Clip["transition"] })}>
            <option value="cut">Cut</option><option value="soft">Soft fade</option></select></label>
          <label className="field compact"><span>Frame rate</span><select value={film.render.fps} onChange={event => {
            const fps = +event.target.value;
            if (film.clips.some(clip => clip.duration_ms < Math.ceil(1000 / fps))) {alert("A clip is too short for that frame rate.", true); return;}
            edit({ ...film, render: { ...film.render, fps } });
          }}>{[24, 25, 30, 50, 60].map(rate => <option key={rate}>{rate}</option>)}</select></label></div>
        {current.kind === "video" && !!currentSource?.duration_ms && <details className="source-window-editor"
          open={slipOpen} onToggle={event => setSlipOpen(event.currentTarget.open)}>
          <summary>Slip edit source window</summary>
          {slipOpen && <SourceWindow key={current.id + ":" + current.media_id} project={project.id} row={currentSource}
            slot={current.duration_ms} rate={current.playback_rate} range={current} commit={changeClip}/>}
        </details>}
        <div className="row wrap" aria-label="Clip rotation">
          <button onClick={() => changeClip({rotation_degrees: (((current.rotation_degrees || 0) + 270) % 360) as Clip["rotation_degrees"]})}>Rotate left 90°</button>
          <button onClick={() => changeClip({rotation_degrees: (((current.rotation_degrees || 0) + 90) % 360) as Clip["rotation_degrees"]})}>Rotate right 90°</button>
          <button disabled={!current.rotation_degrees} onClick={() => changeClip({rotation_degrees: 0})}>Reset rotation</button>
          <small>{current.rotation_degrees || 0}°</small>
        </div>
        <label className="field"><span>Title or caption</span><input key={current.id + current.title} defaultValue={current.title} maxLength={160}
          onBlur={event => {if (event.target.value !== current.title) changeClip({title: event.target.value});}} onKeyDown={event => {if (event.key === "Enter") event.currentTarget.blur();}}/></label>
        <div className="row wrap"><label className="check"><input type="checkbox" checked={film.snap}
          onChange={event => edit({...film, snap: event.target.checked})}/> Snap boundaries to nearby beats</label>
          <label className="check"><input type="checkbox" checked={!!current.locked}
            onChange={event => edit({...film, clips: film.clips.map(clip => clip.id === current.id ? {...clip, locked: event.target.checked} : clip)})}/> Keep this shot when resampling</label></div>
        <small>Boundary changes share time with the neighboring shot to keep the music length fixed.</small>
      </div>}
    </fieldset></section>}
    {replaceOpen && current && <ReplaceMedia key={current.id} clip={current} rows={library} project={project.id}
      close={() => setReplaceOpen(false)} confirm={(candidate, range) => replace(candidate, false, range)}/>}
  </div>;
}
