import { useEffect, useRef, useState } from "react";
import { Icon } from "./icons";
import { MediaNavigation, MediaPreview, useMediaKeys } from "./media-preview";
import { SourceWindow, sourceRange } from "./source-window";
import type { SourceRange } from "./source-window";
import { bookStill, clock, filename, representativeFrame, thumbnail } from "./model";
import type { Clip, Media, Photo } from "./model";

type CandidateDialog = { rows: Media[]; project: string; close(): void } & (
  {clip: Clip; placement?: never; confirm(row: Media, range?: SourceRange): void} |
  {clip?: never; placement: Photo; confirm(row: Media, time: number): void}
);

export function ReplaceMedia(props: CandidateDialog) {
  const {clip, placement, rows, project, close} = props;
  const reference = clip || placement;
  const modal = useRef<HTMLDialogElement>(null);
  const active = useRef<HTMLButtonElement>(null);
  const original = rows.find(row => row.id === reference.media_id);
  const [id, setId] = useState(original?.id || rows[0]?.id || "");
  const [query, setQuery] = useState("");
  const [type, setType] = useState("all");
  const [sort, setSort] = useState("capture");
  const [frames, setFrames] = useState<Record<string, number>>({});
  const [loadedStill, setLoadedStill] = useState("");
  const [failedStill, setFailedStill] = useState("");
  const [ranges, setRanges] = useState<Record<string, SourceRange>>({});
  const [sameDay, setSameDay] = useState(false);
  const candidates = rows.filter(row => (type === "all" || row.kind === type) &&
    filename(row.path).toLowerCase().includes(query.trim().toLowerCase()) &&
    (!sameDay || row.day === original?.day));
  if (sort === "name") candidates.sort((a, b) => filename(a.path).localeCompare(filename(b.path)));
  const index = Math.max(0, candidates.findIndex(row => row.id === id));
  const candidate = candidates[index];
  const frameFor = (row: Media) => frames[row.id] ??
    (placement?.media_id === row.id ? placement.frame_ms : representativeFrame(row));
  const time = candidate ? frameFor(candidate) : 0;
  const largeStill = placement && candidate ? bookStill(project, candidate.id, time, 0, true) : "";
  const range = clip && candidate?.kind === "video" && candidate.duration_ms ?
    ranges[candidate.id] || sourceRange(candidate.id === clip.media_id ? clip.source_in_ms : 0, candidate.duration_ms, Math.ceil(clip.duration_ms * (clip.playback_rate ?? 1))) : undefined;
  const move = (step: number) => {
    const next = candidates[index + step];
    if (next) setId(next.id);
  };
  useEffect(() => { modal.current?.showModal(); }, []);
  useEffect(() => { active.current?.scrollIntoView({block: "nearest", inline: "nearest"}); }, [candidate?.id]);
  useMediaKeys(close, move);
  const start = Math.max(0, index - 10);
  return <dialog className="panel replace-dialog" ref={modal} aria-labelledby="replace-heading" onCancel={event => {
    event.preventDefault(); close();
  }}>
    <div className="section-header"><div><h2 id="replace-heading">Replace media</h2>
      <p>{filename(reference.path)}{clip && " · Current slot " + clock(clip.duration_ms, true)}</p></div>
      <button className="quiet small" aria-label="Close replacement browser" onClick={close}><Icon name="close"/></button></div>
    <div className="row wrap filters">
      <input autoFocus aria-label="Search replacements" placeholder="Search filenames" value={query} onChange={event => setQuery(event.target.value)}/>
      <select aria-label="Replacement media type" value={type} onChange={event => setType(event.target.value)}>
        <option value="all">All media</option><option value="image">Photos</option><option value="video">Videos</option>
      </select>
      <select aria-label="Replacement order" value={sort} onChange={event => setSort(event.target.value)}>
        <option value="capture">Capture order</option><option value="name">Filename</option>
      </select>
      {original?.day && <label className="check"><input type="checkbox" checked={sameDay}
        onChange={event => setSameDay(event.target.checked)}/>Same day</label>}
    </div>
    {candidate ? <>
      {placement ? <>
        <div className="source-preview">
          <img key={largeStill} alt={filename(candidate.path)} src={largeStill}
            onLoad={() => setLoadedStill(largeStill)} onError={() => setFailedStill(largeStill)}/>
          {failedStill === largeStill && <p className="preview-state" role="alert">Unable to extract this frame. Try an earlier timestamp.</p>}
        </div>
        {candidate.kind === "video" && <label className="field compact"><span>Still frame time (s)</span>
          <input key={candidate.id + ":" + time} aria-label="Still frame time (s)" type="number" min={0} step=".001" max={Math.max(0, (candidate.duration_ms || 0) - 1) / 1000}
            defaultValue={(time / 1000).toFixed(3)} onBlur={event => {
              const value = Math.round(Number(event.currentTarget.value) * 1000);
              if (Number.isFinite(value)) {
                const next = Math.min(Math.max(0, (candidate.duration_ms || 0) - 1), Math.max(0, value));
                setFrames(old => ({...old, [candidate.id]: next}));
                event.currentTarget.value = (next / 1000).toFixed(3);
              }
            }} onKeyDown={event => {if (event.key === "Enter") event.currentTarget.blur();}}/>
          <small>Selected frame {clock(time, true)} · Source {clock(candidate.duration_ms || 0, true)}</small></label>}
      </> : range && clip ? <SourceWindow key={candidate.id} project={project} row={candidate} slot={clip.duration_ms} rate={clip.playback_rate} range={range}
        commit={value => setRanges(previous => ({...previous, [candidate.id]: value}))}/> :
        <MediaPreview key={candidate.id} project={project} row={candidate}/>}
      <MediaNavigation index={index} count={candidates.length} move={move}/>
      <div className="replacement-strip" aria-label="Nearby media">
        {candidates.slice(start, start + 21).map(row => <button key={row.id} title={filename(row.path)}
          ref={row.id === candidate.id ? active : undefined} aria-pressed={row.id === candidate.id}
          className={row.id === candidate.id ? "selected" : ""} onClick={() => setId(row.id)}>
          <img loading="lazy" src={placement ? bookStill(project, row.id, frameFor(row)) : thumbnail(project, row.id)} alt=""/>
          <span>{filename(row.path)}</span>
          {placement && <small title={row.capture?.value || "Unknown capture time"}>
            {row.kind === "video" ? "Video" : "Photo"} · {row.day || "Unknown"}</small>}
        </button>)}
      </div>
      <p><strong>{filename(candidate.path)}</strong> · {candidate.kind === "video" ? "Video" : "Photo"}
        {candidate.duration_ms ? " · " + clock(candidate.duration_ms, true) : ""}
        {" · " + (candidate.capture?.value || "Unknown capture time")}</p>

    </> : <p>No media matches these filters.</p>}
    <div className="row end"><button onClick={close}>Cancel</button>
      <button className="primary" disabled={!candidate || (!!placement && loadedStill !== largeStill)} onClick={() => {
        if (!candidate) return;
        if (props.placement) props.confirm(candidate, time);
        else props.confirm(candidate, range);
      }}>Confirm replace</button></div>
  </dialog>;
}
