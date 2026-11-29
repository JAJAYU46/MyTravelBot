import { useEffect, useState } from "react";
import { Icon } from "./icons";
import { emptyPreferences, SourcePreferences } from "./source-preferences";
import { MediaNavigation, MediaPreview, useMediaKeys } from "./media-preview";
import { clock, filename, scope, thumbnail, api, unrestrictedDates } from "./model";
import type { Branch, Media, Pick, Project, Run } from "./model";

type Props = {
  project: Project; tree: Branch | null; rows: Media[]; busy: boolean; pick: Pick; run: Run;
  lowQuality?: boolean; onLowQuality(low: boolean): void;
  patch(body: object): Promise<void>; correct(id: string, value: string | null): Promise<void>;
  action(operation: () => Promise<void>): Promise<void>;
};

function FolderTree({ node, selected, toggle, initial = false }: {
  node: Branch; selected: string[]; toggle(path: string): void; initial?: boolean;
}) {
  const included = selected.some(root => scope(node.path, root));
  const partial = !included && selected.some(root => scope(root, node.path));
  const inherited = included && !selected.some(root => scope(node.path, root) && scope(root, node.path));
  const checkbox = <label className="tree-item" title={node.path}>
    <input type="checkbox" checked={included} disabled={inherited} aria-checked={partial ? "mixed" : included}
      ref={element => { if (element) element.indeterminate = partial; }} onChange={() => toggle(node.path)}/>
    <Icon name="folder" size={17}/><span>{node.name}</span></label>;
  if (!node.children.length) return <div className="tree-leaf">{checkbox}</div>;
  return <details className="tree-node" open={initial || undefined}>
    <summary>{checkbox}</summary>
    <div className="tree-indent">{node.children.map(child =>
      <FolderTree key={child.path} node={child} selected={selected} toggle={toggle}/>)}</div>
  </details>;
}

function MediaCard({ row, project, active, choose }: { row: Media; project: string; active: boolean; choose(): void }) {
  const [failed, setFailed] = useState(false);
  return <button className={"media-card " + (active ? "selected" : "")} onClick={choose} title={row.path} data-media-id={row.id}>
    <div className="media-image">
      {row.kind && !row.missing && !failed ? <img alt="" loading="lazy" src={thumbnail(project, row.id)} onError={() => setFailed(true)}/> : <Icon name={row.kind === "video" ? "film" : "library"} size={25}/>}
      {row.kind === "video" && <span className="duration-badge"><Icon name="play" size={13}/>{clock(row.duration_ms || 0)}</span>}
    </div>
    <span className="media-caption"><strong>{filename(row.path)}</strong><small>{row.missing ? "Missing source" : row.error ? "Read error" :
      row.capture ? row.capture.value.split("T")[1]?.slice(0,5) || row.capture.value : "Unknown capture time"}</small></span>
  </button>;
}

export function Library({ project, tree, rows, busy, pick, run, patch, correct, action, lowQuality, onLowQuality }: Props) {
  const [external, setExternal] = useState<Branch[]>([]);
  const [filter, setFilter] = useState("all");
  const [groupBy, setGroupBy] = useState("date");
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState("fast");
  const [focused, setFocused] = useState<string | null>(null);
  const [qualityOverride, setQualityOverride] = useState<{media: string; low: boolean} | null>(null);
  const [expanded, setExpanded] = useState(true);
  const [sort, setSort] = useState("capture");
  const [time, setTime] = useState("");
  const [limit, setLimit] = useState(36);
  const selected = project.folders;
  const savedRange = project.settings.sampling_date_range ?? unrestrictedDates;
  const [range, setRange] = useState(savedRange);
  useEffect(() => setRange(savedRange), [savedRange.enabled, savedRange.start, savedRange.end]);
  const invalidRange = (range.enabled && (!range.start || !range.end)) ||
    (!!range.start && !!range.end && range.start > range.end);
  const rangeChanged = range.enabled !== savedRange.enabled || range.start !== savedRange.start || range.end !== savedRange.end;
  const applyRange = (value: typeof range) => action(async () => {
    await patch({ settings: { sampling_date_range: value } });
    setRange(value);
  });
  useEffect(() => {
    let live = true;
    const externalRoots = selected.filter(root => !tree || !scope(root, tree.path));
    void Promise.all(externalRoots.map(path => api<Branch | null>("/api/tree?path=" + encodeURIComponent(path)).catch(() => null)))
      .then(branches => {
        if (live) setExternal(old => [...old, ...branches.filter((branch): branch is Branch =>
          !!branch && !old.some(existing => existing.path === branch.path))]);
      });
    return () => { live = false; };
  }, [selected, tree]);
  const preferences = project.settings.preferences ?? emptyPreferences;


  function toggle(path: string) {
    const exists = selected.some(root => scope(root, path) && scope(path, root));
    void action(() => patch({ folders: exists ? selected.filter(root => !(scope(root, path) && scope(path, root))) :
      [...selected.filter(root => !scope(root, path)), path] }));
  }

  async function add() {
    const path = await pick("folder", "Full path to a local source folder");
    if (!path) return;
    const branch = await api<Branch | null>("/api/tree?path=" + encodeURIComponent(path));
    if (!branch) throw new Error("Select an existing folder outside the app’s generated files.");
    setExternal(old => old.some(root => root.path === branch.path) ? old : [...old, branch]);
    if (!selected.some(root => scope(branch.path, root))) await patch({ folders: [...selected, branch.path] });
  }

  const filtered = rows.filter(row => selected.some(root => scope(row.path, root)) &&
    (!query || filename(row.path).toLowerCase().includes(query.toLowerCase())) &&
    (filter === "all" || (filter === "unknown" ? !row.capture : filter === "pinned" ? preferences.pinned.includes(row.id) :
      filter === "excluded" ? preferences.excluded.includes(row.id) : row.kind === filter)));
  if (sort === "name") filtered.sort((a, b) => filename(a.path).localeCompare(filename(b.path)));
  const groups = new Map<string, Media[]>();
  for (const row of filtered.slice(0, limit)) {
    const group = groupBy === "location" ? (row.gps ? row.gps.map(coordinate => coordinate.toFixed(2)).join(", ") : "Unknown location") :
      groupBy === "folder" ? row.event : groupBy === "hour" ?
      (row.capture ? row.capture.value.slice(0, 13).replace("T", " · ") + ":00" : "Unknown capture time") :
      row.day || "Unknown capture time";
    groups.set(group, [...(groups.get(group) || []), row]);
  }

  const visible = [...groups.values()].flat();
  const position = visible.findIndex(row => row.id === focused);
  const focus = visible[position];
  useEffect(() => { if (focused && position < 0) setFocused(null); }, [focused, position]);
  const choose = (row: Media, scroll = false) => {
    setFocused(row.id);
    if (row.id !== focused) setQualityOverride(null);
    setTime(row.manual || row.capture?.value || ""); setExpanded(true);
    if (scroll) requestAnimationFrame(() => document.querySelector(
      '[data-media-id="' + CSS.escape(row.id) + '"]')?.scrollIntoView({ block: "nearest" }));
  };
  const move = (step: number) => { if (visible[position + step]) choose(visible[position + step], true); };
  useMediaKeys(focus ? () => setFocused(null) : null, move);

  return <div className="library-layout">
    <aside className="panel section source-panel"><div className="section-header"><h2>Source folders</h2><Icon name="folder"/></div>
      <fieldset disabled={busy}>
        {tree && <FolderTree node={tree} selected={selected} toggle={toggle} initial/>}
        {external.map(node => <FolderTree key={node.path} node={node} selected={selected} toggle={toggle}/>)}
        <button className="quiet icon-button" onClick={() => void action(add)}><Icon name="plus" size={17}/> Add local folder</button>
        <div className="source-scope"><h3>Selected scope</h3>
          {selected.length === 0 && <p>Select at least one folder.</p>}
          {selected.map(path => <div key={path} className="scope-item" title={path}><span>{filename(path)}</span>
            <button className="quiet small" aria-label={"Remove " + filename(path)} onClick={() => toggle(path)}><Icon name="close" size={14}/></button></div>)}
        </div>
        <button className="primary wide icon-button" disabled={!selected.length} onClick={() => void action(() => run("scan"))}>
          <Icon name="library" size={17}/> Scan folders</button>
        <div className="field"><label htmlFor="analysis-mode">Analysis mode</label><select id="analysis-mode" value={mode} onChange={e => setMode(e.target.value)}>
          <option value="fast">Fast Mode</option><option value="smart">Smart Mode · local ONNX</option></select></div>
        <div className="row wrap"><button disabled={!rows.length} onClick={() => void action(() => run("analyze", { mode }))}>Analyze media</button>
          <button className="quiet" disabled={!rows.length} onClick={() => void action(() => run("analyze", { mode, force: true }))}>Reanalyze</button></div>
      </fieldset>
    </aside>
    <div className="library-main">
      <section className="panel section collection">
        <div className="section-header"><div><h2>Travel timeline</h2><p>{rows.length} indexed · {rows.filter(row => !row.capture).length} unknown capture times</p></div></div>
        <div className="row wrap filters"><input aria-label="Search files" placeholder="Search files" value={query}
          onChange={event => {setQuery(event.target.value); setLimit(36);}}/>
          <select aria-label="Filter media" value={filter} onChange={event => {setFilter(event.target.value); setLimit(36);}}>
            <option value="all">All media</option><option value="image">Photos</option><option value="video">Videos</option>
            <option value="unknown">Unknown capture time</option><option value="pinned">Pinned</option><option value="excluded">Excluded</option></select>
          <select aria-label="Sort media" value={sort} onChange={event => setSort(event.target.value)}>
            <option value="capture">Capture order</option><option value="name">Filename</option></select>
          <select aria-label="Group media" value={groupBy} onChange={event => setGroupBy(event.target.value)}>
            <option value="date">By date</option><option value="hour">By hour</option><option value="folder">By event folder</option>
            <option value="location">By GPS area</option></select>
        </div>
        <label className="check"><input type="checkbox" checked={lowQuality ?? false} disabled={lowQuality === undefined}
          onChange={event => {
            setQualityOverride(null);
            onLowQuality(event.target.checked);
          }}/>Low Quality</label>
        <form className="sampling-range" onSubmit={event => {
          event.preventDefault();
          if (rangeChanged && !invalidRange) void applyRange(range);
        }}>
          <fieldset disabled={busy}>
            <label className="check"><input type="checkbox" checked={range.enabled}
              onChange={event => setRange({ ...range, enabled: event.target.checked })}/>Use Date Range for Sampling</label>
            <div className="row wrap">
              <label>From <input type="date" value={range.start} max={range.end || undefined}
                onChange={event => setRange({ ...range, start: event.target.value })}/></label>
              <label>To <input type="date" value={range.end} min={range.start || undefined}
                onChange={event => setRange({ ...range, end: event.target.value })}/></label>
              <button disabled={!rangeChanged || invalidRange} type="submit">Apply</button>
              <button className="quiet" type="button" disabled={!savedRange.enabled && !range.enabled && !range.start && !range.end}
                onClick={() => void applyRange(unrestrictedDates)}>Clear Date Range</button>
            </div>
            {invalidRange && <small className="error-text">Enter both dates with From on or before To.</small>}
            <p>{savedRange.enabled
              ? `Sampling ${savedRange.start} through ${savedRange.end}. ${rows.filter(row => row.kind && !row.missing && !row.day).length} sources with unknown capture dates are skipped.`
              : "Sampling uses all capture dates."} The gallery still shows media from all dates.</p>
          </fieldset>
        </form>
        {focus && <div className="selection-editor">
          <div className="section-header"><div className="grow"><h3>{filename(focus.path)}</h3><small>
            {focus.capture ? focus.capture.confidence + " confidence · " + focus.capture.source.replaceAll("_", " ") : "Unknown capture time"}
            {focus.width && focus.height ? " · " + focus.width + " × " + focus.height : ""}
          </small></div><button className="quiet small" aria-label="Close media details" onClick={() => setFocused(null)}><Icon name="close" size={16}/></button></div>
          {focus.error && <p className="error-text">{focus.error}</p>}
          {!!focus.scene_labels?.length && <p>Model labels {focus.scene_labels.map(label =>
            label.label + " " + Math.round(label.score * 100) + "%").join(" · ")}</p>}
          {focus.suggestion && !focus.capture && <p>Suggested event {focus.suggestion.event} · {focus.suggestion.day} · {Math.round(focus.suggestion.similarity * 100)}% similarity</p>}
          <div className="row wrap"><input aria-label="Capture timestamp" placeholder="2026-02-05T12:30:00+01:00" value={time} onChange={event => setTime(event.target.value)}/>
            <button disabled={!time.trim()} onClick={() => void action(() => correct(focus.id, time.trim()))}>Set timestamp</button>
            {focus.manual && <button className="quiet" onClick={() => void action(async () => { await correct(focus.id, null); setTime(""); })}>Restore timestamp</button>}
            <SourcePreferences project={project} media={focus.id} patch={patch} action={action} disabled={busy}/></div>
          {Object.values(focus.timestamps).some(Boolean) && <details><summary>Available timestamps</summary><dl>{Object.entries(focus.timestamps)
            .filter((entry): entry is [string, NonNullable<Media["capture"]>] => !!entry[1]).map(([key, stamp]) =>
              <div key={key}><dt>{key.replaceAll("_", " ")}</dt><dd>{stamp.value}</dd></div>)}</dl></details>}
          <details className="media-preview-details" open={expanded} onToggle={event => setExpanded(event.currentTarget.open)}>
            <summary>Media Preview</summary>
            {expanded && (focus.kind !== "video" || lowQuality !== undefined) &&
              <MediaPreview key={focus.id} project={project.id} row={focus}
                lowQuality={qualityOverride?.media === focus.id ? qualityOverride.low : lowQuality}
                onLowQuality={low => setQualityOverride({media: focus.id, low})}/>}

          </details>
          <MediaNavigation index={position} count={visible.length} move={move}/>
        </div>}
        {!groups.size && <div className="empty"><Icon name="library" size={30}/><h3>{rows.length ? "No matching files" : "No media indexed"}</h3>
          <p>{rows.length ? "Change the search or filter to see other files." : "Select folders and scan to build your timeline."}</p></div>}
        {[...groups].map(([label, items]) => <div className="date-group" key={label}><h3>{label}<small>{items.length}</small></h3>
          <div className="media-grid">{items.map(row => <MediaCard key={row.id + row.missing} row={row} project={project.id}
            active={focus?.id === row.id} choose={() => choose(row)}/>)}</div></div>)}
        {filtered.length > limit && <button onClick={() => setLimit(limit + 36)}>Show more ({filtered.length - limit} remaining)</button>}
      </section>
    </div>
  </div>;
}
