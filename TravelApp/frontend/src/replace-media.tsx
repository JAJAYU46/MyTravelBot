import { useEffect, useRef, useState } from "react";
import { Icon } from "./icons";
import { MediaNavigation, MediaPreview, useMediaKeys } from "./media-preview";
import { SourceWindow, sourceRange } from "./source-window";
import type { SourceRange } from "./source-window";
import { clock, filename, thumbnail } from "./model";
import type { Clip, Media } from "./model";

export function ReplaceMedia({ clip, rows, project, close, confirm }: {
  clip: Clip; rows: Media[]; project: string; close(): void; confirm(row: Media, range?: SourceRange): void;
}) {
  const modal = useRef<HTMLDialogElement>(null);
  const active = useRef<HTMLButtonElement>(null);
  const original = rows.find(row => row.id === clip.media_id);
  const [id, setId] = useState(original?.id || rows[0]?.id || "");
  const [query, setQuery] = useState("");
  const [type, setType] = useState("all");
  const [sort, setSort] = useState("capture");
  const [ranges, setRanges] = useState<Record<string, SourceRange>>({});
  const [sameDay, setSameDay] = useState(false);
  const candidates = rows.filter(row => (type === "all" || row.kind === type) &&
    filename(row.path).toLowerCase().includes(query.trim().toLowerCase()) &&
    (!sameDay || row.day === original?.day));
  if (sort === "name") candidates.sort((a, b) => filename(a.path).localeCompare(filename(b.path)));
  const index = Math.max(0, candidates.findIndex(row => row.id === id));
  const candidate = candidates[index];
  const range = candidate?.kind === "video" && candidate.duration_ms ?
    ranges[candidate.id] || sourceRange(candidate.id === clip.media_id ? clip.source_in_ms : 0, candidate.duration_ms, clip.duration_ms) : undefined;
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
      <p>{filename(clip.path)} · Current slot {clock(clip.duration_ms, true)}</p></div>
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
      {range ? <SourceWindow key={candidate.id} project={project} row={candidate} slot={clip.duration_ms} range={range}
        commit={value => setRanges(previous => ({...previous, [candidate.id]: value}))}/> :
        <MediaPreview key={candidate.id} project={project} row={candidate}/>}
      <MediaNavigation index={index} count={candidates.length} move={move}/>
      <div className="replacement-strip" aria-label="Nearby media">
        {candidates.slice(start, start + 21).map(row => <button key={row.id} title={filename(row.path)}
          ref={row.id === candidate.id ? active : undefined} aria-pressed={row.id === candidate.id}
          className={row.id === candidate.id ? "selected" : ""} onClick={() => setId(row.id)}>
          <img loading="lazy" src={thumbnail(project, row.id)} alt=""/>
          <span>{filename(row.path)}</span>
        </button>)}
      </div>
      <p><strong>{filename(candidate.path)}</strong> · {candidate.kind === "video" ? "Video" : "Photo"}
        {candidate.duration_ms ? " · " + clock(candidate.duration_ms, true) : ""}
        {" · " + (candidate.capture?.value || "Unknown capture time")}</p>

    </> : <p>No media matches these filters.</p>}
    <div className="row end"><button onClick={close}>Cancel</button>
      <button className="primary" disabled={!candidate} onClick={() => {if (candidate) confirm(candidate, range);}}>Confirm replace</button></div>
  </dialog>;
}
