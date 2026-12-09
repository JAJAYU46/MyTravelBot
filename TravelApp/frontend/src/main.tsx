import { StrictMode, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { Icon } from "./icons";
import { activeJob, api, endpoint, filename } from "./model";
import type { Book, Branch, Export, Film, Job, Label, Media, Page, Pick, Project } from "./model";
import { Library } from "./library";
import { FilmEditor } from "./film";
import { BookEditor } from "./book";
import "./style.css";

const tabs: { id: Page; label: string; title: string; detail: string }[] = [
  { id: "projects", label: "Projects", title: "Your travel projects", detail: "Create a trip or pick up where you left off." },
  { id: "library", label: "Media library", title: "Import & timeline", detail: "Choose source folders, scan media, and review the chronological collection." },
  { id: "film", label: "Film editor", title: "Music & film", detail: "Trim a track, generate a cut, and refine the timeline." },
  { id: "book", label: "Photobook", title: "Photobook editor", detail: "Lay out travel memories and edit each page before export." },
  { id: "export", label: "Export", title: "Export your project", detail: "Render your film, photobook, or both from the saved edits." },
];

type Status = { source: string; output: string; library_low_quality: boolean; logo_url?: string | null; tools: Record<string, boolean> };
type Desktop = Window & { pywebview?: { api: { pick(kind: string): Promise<string | null> } } };

function App() {
  const [page, setPage] = useState<Page>("projects");
  const pending = useRef<Partial<Record<"travel" | "book", Film | Book>>>({});
  const autosave = useRef(0);
  const writes = useRef<Promise<unknown>>(Promise.resolve());
  const [projects, setProjects] = useState<Project[]>([]);
  const [project, setProject] = useState<Project | null>(null);
  const [status, setStatus] = useState<Status | null>(null);
  const [logoFailed, setLogoFailed] = useState(false);
  const preferenceWrites = useRef<Promise<unknown>>(Promise.resolve());
  const [tree, setTree] = useState<Branch | null>(null);
  const [media, setMedia] = useState<Media[]>([]);
  const [film, setFilm] = useState<Film | null>(null);
  const [book, setBook] = useState<Book | null>(null);
  const [history, setHistory] = useState<Export[]>([]);
  const [job, setJob] = useState<Job | null>(null);
  const [jobHistory, setJobHistory] = useState<Job[]>([]);
  const [missing, setMissing] = useState<string[]>([]);
  const [suggestions, setSuggestions] = useState<Record<string, Media["suggestion"]>>({});
  const [sceneLabels, setSceneLabels] = useState<Record<string, Label[]>>({});
  const [preview, setPreview] = useState<{ url: string; film: Film | null } | null>(null);
  const previewRequest = useRef<{ jobId: string; film: Film | null } | null>(null);
  const [startingFilmJob, setStartingFilmJob] = useState(false);
  const [message, setMessage] = useState<{ text: string; bad?: boolean } | null>(null);
  const [patching, setPatching] = useState(false);
  const [createName, setCreateName] = useState("");
  const [dialog, setDialog] = useState<{ prompt: string; value: string; resolve: (value: string | null) => void } | null>(null);
  const busy = activeJob(job) || startingFilmJob;
  const tab = tabs.find(tab => tab.id === page)!;

  const notify = (text: string, bad = false) => setMessage({ text, bad });
  const perform = async (operation: () => Promise<void>) => {
    try { await operation(); } catch (error) { notify((error as Error).message, true); }
  };
  const fetchProjects = () => api<Project[]>("/api/projects").then(setProjects);

  useEffect(() => {
    void perform(async () => {
      await Promise.all([api<Status>("/api/status").then(setStatus),
        api<Branch | null>("/api/tree").then(setTree), fetchProjects()]);
    });
  }, []);

  const requestPath = (prompt: string, value = "") => new Promise<string | null>(resolve => setDialog({ prompt, value, resolve }));
  const pick: Pick = async (kind, prompt) => {
    const desktop = (window as Desktop).pywebview;
    if (desktop) return desktop.api.pick(kind);
    return requestPath(prompt);
  };

  async function open(id: string, destination: Page = "library") {
    await flushEdits();
    const [selected, rows, travel, photobook, exports, jobs, unavailable] = await Promise.all([
      api<Project>(endpoint(id)), api<Media[]>(endpoint(id, "/media")),
      api<Film | null>(endpoint(id, "/edits/travel")), api<Book | null>(endpoint(id, "/edits/book")),
      api<Export[]>(endpoint(id, "/exports")), api<Job[]>(endpoint(id, "/jobs")), api<string[]>(endpoint(id, "/missing")),
    ]);
    setProject(selected); setMedia(rows); setFilm(travel); setBook(photobook);
    setHistory(exports); setJobHistory(jobs); setSuggestions(selected.settings.suggestions || {});
    setSceneLabels(selected.settings.scene_labels || {});
    setMissing(unavailable); setPreview(null); setPage(destination);
    const active = jobs.findLast(candidate => activeJob(candidate)) || null;
    previewRequest.current = active?.action === "preview" ? { jobId: active.id, film: travel } : null;
    setJob(active);
  }

  async function create() {
    const created = await api<Project>("/api/projects", "POST", { name: createName.trim() });
    setCreateName("");
    await Promise.all([open(created.id), fetchProjects()]);
  }

  async function importEdit() {
    const path = await pick("file", "Path to a .travel.json or .book.json project");
    if (!path) return;
    const imported = await api<{ project: Project; edit: Book | Film }>("/api/import", "POST", { path });
    await Promise.all([open(imported.project.id, imported.edit.kind === "travel" ? "film" : "book"), fetchProjects()]);
  }

  async function run(action: string, options: Record<string, unknown> = {}) {
    if (!project || busy) return;
    setMessage(null);
    const buildingPreview = action === "preview";
    const starting = buildingPreview || action === "change-audio";
    if (starting) setStartingFilmJob(true);
    try {
      await flushEdits();
      const started = await api<Job>(endpoint(project.id, "/jobs/" + action), "POST", options);
      if (buildingPreview) previewRequest.current = { jobId: started.id, film };
      setJob(started);
    } finally {
      if (starting) setStartingFilmJob(false);
    }
  }

  useEffect(() => {
    if (!project || !job?.id) return;
    let stopped = false;
    let timer = 0;
    const poll = async () => {
      try {
        const current = await api<Job>("/api/jobs/" + job.id);
        if (stopped) return;
        setJob(current);
        if (activeJob(current)) {
          timer = window.setTimeout(poll, 450);
          return;
        }
        const result = current.result;
        if (result?.edit?.kind === "travel") setFilm(result.edit);
        if (result?.edit?.kind === "book") setBook(result.edit);
        if (current.action === "preview" && current.status === "done" && result?.preview) {
          const built = previewRequest.current;
          setPreview({ url: result.preview, film: built?.jobId === current.id ? built.film : null });
        }
        if (result?.scene_labels) {
          setSceneLabels(result.scene_labels);
          setSuggestions(result.suggestions || {});
        }
        if (["scan", "analyze", "film", "book"].includes(current.action) && current.status === "done") {
          const rows = await api<Media[]>(endpoint(project.id, "/media"));
          if (!stopped) setMedia(rows);
        }
        const [exports, recent] = await Promise.all([api<Export[]>(endpoint(project.id, "/exports")),
          api<Job[]>(endpoint(project.id, "/jobs"))]);
        if (stopped) return;
        setHistory(exports); setJobHistory(recent);
        if (current.action === "export" && current.status === "done") {
          const updated = await api<Project>(endpoint(project.id));
          if (stopped) return;
          setProject(updated);
        }
        if (current.status === "failed") notify(current.message, true);
        else if (result?.files) notify("Exported " + result.files.map(filename).join(", "));
        else if (result?.preview_cache) {
          const stats = result.preview_cache;
          notify(stats.full_cache_hit ? "Reused the complete playback preview." :
            `Playback preview ready · ${stats.reused_shots} reused · ${stats.rendered_shots} rendered`);
        }
        else if (result?.new !== undefined) {
          const warnings = (result.errors?.length || 0) + (result.unavailable_folders?.length || 0);
          notify("Scanned " + result.new + " new, " + result.changed + " changed, and " + result.reused + " cached files." +
            (warnings ? " Review the scan details for " + warnings + " warnings." : ""));
        } else if (result?.warnings?.length) notify(result.warnings[0]);
      } catch (error) {
        if (!stopped) notify((error as Error).message, true);
      }
    };
    void poll();
    return () => { stopped = true; clearTimeout(timer); };
  }, [job?.id, project?.id]);

  async function patchProject(body: object) {
    if (!project) return;
    setPatching(true);
    try {
      const updated = await api<Project>(endpoint(project.id), "PATCH", body);
      setProject(active => active?.id === updated.id ? updated : active);
    }
    finally { setPatching(false); }
  }

  function enqueue(edit: Film | Book, destination?: string, syncSoundtrack = false) {
    const write = writes.current.catch(() => undefined).then(() =>
      api(endpoint(edit.project_id, "/edits/" + edit.kind), "PUT", { edit, destination, sync_soundtrack: syncSoundtrack || undefined }));
    writes.current = write.catch(() => undefined);
    return write;
  }

  async function flushEdits() {
    clearTimeout(autosave.current);
    const changes = Object.values(pending.current);
    pending.current = {};
    if (changes.length) await Promise.all(changes.map(edit => enqueue(edit)));
    else await writes.current;
  }

  function editChanged(edit: Film | Book, alreadySaved = false) {
    if (edit.kind === "travel") setFilm(edit); else setBook(edit);
    if (alreadySaved) return;
    pending.current[edit.kind] = edit;
    clearTimeout(autosave.current);
    autosave.current = window.setTimeout(() => void perform(flushEdits), 325);
  }

  async function save(edit: Film | Book, destination?: string, syncSoundtrack = false) {
    delete pending.current[edit.kind];
    await enqueue(edit, destination, syncSoundtrack);
  }

  async function relink() {
    if (!project) return;
    const old = await requestPath("Previous source folder", project.folders[0] || "");
    if (!old) return;
    const replacement = await pick("folder", "Replacement source folder");
    if (!replacement) return;
    const result = await api<{ relinked: number }>(endpoint(project.id, "/relink"), "POST", { old_root: old, new_root: replacement });
    await open(project.id, page);
    notify("Relinked " + result.relinked + " source files.");
  }

  function projectButton(target: Page, label: string) {
    return <button className="quiet icon-button" disabled={!project} onClick={() => setPage(target)}>{label}<Icon name="arrow" size={16}/></button>;
  }

  return <div className="workspace">
    <aside className="sidebar">
      <div className="brand">{status?.logo_url && !logoFailed
        ? <span className="brand-mark custom-logo"><img alt="" src={status.logo_url} onError={() => setLogoFailed(true)}/></span>
        : <span className="brand-mark"><Icon name="compass" size={24}/></span>}<div><strong>TravelApp</strong><small>Travel Memory Studio</small></div></div>
      <nav aria-label="Workspace">{tabs.map(item => <button key={item.id} className={page === item.id ? "nav-item active" : "nav-item"}
        aria-current={page === item.id ? "page" : undefined} disabled={item.id !== "projects" && !project}
        onClick={() => { setPage(item.id); setMessage(null); }}><Icon name={item.id}/><span>{item.label}</span></button>)}</nav>
      <div className="sidebar-bottom"><span className="status-dot"/><span>Local workspace</span></div>
    </aside>
    <main>
      <header className="topbar"><span>{project && page !== "projects" ? project.name : "Workspace"}</span><Icon name="chevron" size={13}/><strong>{tab.label}</strong>
        {project && page !== "projects" && <div className="row relink">
          <button className="quiet" disabled={busy} onClick={() => void perform(async () => {
            const name = await requestPath("Save project as", project.name + " copy");
            if (!name) return;
            await flushEdits();
            const copy = await api<Project>(endpoint(project.id, "/duplicate"), "POST", { name });
            await Promise.all([open(copy.id, page), fetchProjects()]);
          })}>Save project as</button>
          <button className="quiet" disabled={busy} onClick={() => void perform(relink)}>Relink sources</button>
        </div>}</header>
      <div className="content">
        <div className="page-heading"><h1>{tab.title}</h1><p>{tab.detail}</p></div>
        {message && <div role={message.bad ? "alert" : "status"} className={"notice " + (message.bad ? "error" : "")}>
          <span>{message.text}</span><button className="quiet small" aria-label="Dismiss message" onClick={() => setMessage(null)}><Icon name="close" size={16}/></button></div>}
        {project && page !== "projects" && missing.length > 0 && <details className="notice error">
          <summary>{missing.length} missing edit sources · Relink sources to restore media</summary>
          <ul>{missing.map(path => <li key={path}>{path}</li>)}</ul>
        </details>}
        {job && <div className="job" aria-live="polite">
          <div className="job-line"><strong>{job.message}</strong>{busy && <><progress value={job.progress} max={100}/><span>{job.progress}%</span>
            <button className="quiet" disabled={job.status === "cancelling"} onClick={() => void perform(async () => { setJob(await api<Job>("/api/jobs/" + job.id + "/cancel", "POST")); })}>Cancel</button></>}
            {!busy && <button className="quiet small" aria-label="Dismiss job" onClick={() => setJob(null)}><Icon name="close" size={16}/></button>}</div>
          {(job.logs.length > 0 || job.result?.warnings?.length || job.result?.errors?.length || job.result?.unavailable_folders?.length) ?
            <details><summary>Processing details</summary><ul>
              {[...(job.result?.warnings || []), ...(job.result?.errors || []).map(item => item.path + " · " + item.error),
                ...(job.result?.unavailable_folders || []).map(folder => "Folder unavailable · " + folder), ...job.logs.slice(-10)].map((line, index) => <li key={index}>{line}</li>)}</ul></details> : null}
        </div>}
        {page === "projects" && <><section className="project-create panel">
          <div className="section-mark"><Icon name="folder" size={25}/></div><div><h2>New project</h2><p>Keep a film and photobook for the same trip in one workspace.</p></div>
          <form onSubmit={event => { event.preventDefault(); void perform(create); }}><label className="sr-only" htmlFor="trip-name">Project name</label>
            <input id="trip-name" placeholder="Trip name" value={createName} onChange={event => setCreateName(event.target.value)} maxLength={120}/>
            <button className="primary icon-button"><Icon name="plus" size={18}/> Create project</button></form></section>
          <section className="recent"><div className="section-header"><div><h2>Recent projects</h2><p>{projects.length} {projects.length === 1 ? "project" : "projects"}</p></div>
            <button className="icon-button" onClick={() => void perform(importEdit)}><Icon name="folder" size={17}/> Open saved JSON</button></div>
            {projects.length === 0 ? <div className="empty panel"><Icon name="compass" size={31}/><h3>No projects yet</h3><p>Create a project to choose your first source folders.</p></div> :
              <div className="project-list panel">{projects.map(item => <article className="project-row" key={item.id}>
                <div className="item-icon"><Icon name="folder"/></div><div className="grow"><h3>{item.name}</h3><small>Updated {new Date(item.updated.replace(" ", "T") + "Z").toLocaleString()}</small></div>
                <button className="quiet" onClick={() => void perform(async () => {
                  const name = await requestPath("Rename project", item.name);
                  if (name?.trim()) { const updated = await api<Project>(endpoint(item.id), "PATCH", { name }); if (item.id === project?.id) setProject(updated); await fetchProjects(); }
                })}>Rename</button>
                <button className="quiet" onClick={() => void perform(async () => {
                  const duplicate = await api<Project>(endpoint(item.id, "/duplicate"), "POST", {});
                  await Promise.all([open(duplicate.id), fetchProjects()]);
                })}>Duplicate</button>
                <button className="quiet danger" onClick={() => void perform(async () => {
                  if (await requestPath("Type the project name to delete “" + item.name + "”") !== item.name) return;
                  await api(endpoint(item.id), "DELETE");
                  if (item.id === project?.id) { setProject(null); setJob(null); }
                  await fetchProjects();
                })}>Delete</button><button className="icon-button" onClick={() => void perform(() => open(item.id))}>Open <Icon name="arrow" size={17}/></button>
              </article>)}</div>}
          </section></>}
        {project && page === "library" && <Library key={project.id} project={project} tree={tree} rows={media.map(row => ({ ...row, suggestion: suggestions[row.id], scene_labels: sceneLabels[row.id] }))}
          busy={busy || patching} pick={pick} run={run} patch={patchProject} action={perform}
          lowQuality={status?.library_low_quality} onLowQuality={low => {
            setStatus(previous => previous && {...previous, library_low_quality: low});
            const write = preferenceWrites.current.then(() => api("/api/preferences/library-low-quality", "PUT", {low}));
            preferenceWrites.current = write.catch(() => {});
            void perform(async () => { await write; });
          }}
          correct={async (id, value) => { await api(endpoint(project.id, "/media/" + id), "PATCH", { value });
            setMedia(await api<Media[]>(endpoint(project.id, "/media"))); }} />}
        {project && page === "film" && <FilmEditor key={project.id} project={project} rows={media} film={film}
          patch={patchProject} patching={patching} onShotPlan={plan => patchProject({settings: {shot_plan: plan}})}
          completedGeneration={job?.action === "film" && job.status === "done" ? job.id : undefined}
          completedAudioChange={job?.action === "change-audio" && job.status === "done" ? job.id : undefined}
          onSoundtrack={track => setProject(active => active?.id === project.id ?
            {...active, settings: {...active.settings, soundtrack_draft: track}} : active)}
          change={editChanged} save={save} preview={preview?.url || ""} previewOutdated={!!preview && preview.film !== film}
          previewDuration={preview?.film?.duration_ms} busy={busy} pick={pick}
          run={run} action={perform} alert={notify}/>}
        {project && page === "book" && <BookEditor key={project.id} project={project} rows={media} book={book}
          change={editChanged} save={save} busy={busy} pick={pick} run={run} action={perform} alert={notify}/>}
        {project && page === "export" && <ExportView project={project} film={film} book={book} busy={busy}
          history={history} jobs={jobHistory} defaultPath={status?.output || ""} run={run} pick={pick}
          action={perform} navigate={projectButton} />}
      </div>
    </main>
    {dialog && <div className="modal-shade"><form className="modal panel" onSubmit={event => {
      event.preventDefault(); dialog.resolve(dialog.value.trim() || null); setDialog(null);
    }}><h2>{dialog.prompt}</h2><input autoFocus aria-label={dialog.prompt} value={dialog.value}
      onChange={event => setDialog({ ...dialog, value: event.target.value })}/><div className="row end">
      <button type="button" onClick={() => {dialog.resolve(null); setDialog(null);}}>Cancel</button><button className="primary">Continue</button>
    </div></form></div>}
  </div>;
}

function ExportView({ project, film, book, busy, history, jobs, defaultPath, run, pick, action, navigate }: {
  project: Project; film: Film | null; book: Book | null; busy: boolean; history: Export[]; jobs: Job[]; defaultPath: string;
  run: (action: string, options?: Record<string, unknown>) => Promise<void>; pick: Pick;
  action: (operation: () => Promise<void>) => Promise<void>; navigate: (page: Page, label: string) => React.ReactNode;
}) {
  const [mode, setMode] = useState(project.settings.export_settings?.mode || "combined");
  const [destination, setDestination] = useState(project.settings.export_settings?.destination || "");
  const needsFilm = mode === "combined" || mode === "video";
  const needsBook = mode !== "video";
  return <div className="split">
    <section className="panel section"><h2>New export</h2><div className="field"><label htmlFor="export-mode">Export mode</label>
      <select id="export-mode" value={mode} onChange={event => setMode(event.target.value)}>
        <option value="combined">Video + Travel Book</option><option value="video">Video only</option>
        <option value="book">Travel Book only</option><option value="pdf">PDF only</option><option value="pptx">PowerPoint only</option>
      </select></div>
      <div className="field"><label htmlFor="export-path">Destination folder</label><div className="row">
        <input id="export-path" placeholder={defaultPath} value={destination} onChange={event => setDestination(event.target.value)}/>
        <button onClick={() => void action(async () => {const folder = await pick("folder", "Export destination folder"); if (folder) setDestination(folder);})}>Browse</button>
      </div></div>
      {needsFilm && !film && navigate("film", "Generate a film")}
      {needsBook && !book && navigate("book", "Generate a photobook")}
      <button className="primary icon-button" disabled={busy || (needsFilm && !film) || (needsBook && !book)}
        onClick={() => void action(() => run("export", { mode, destination, remember: true }))}><Icon name="export"/> Start export</button>
    </section>
    <section className="panel section"><div className="section-header"><h2>Export history</h2>
      <button className="quiet icon-button" onClick={() => void action(async () => { await api(endpoint(project.id, "/exports/open"), "POST", {}); })}><Icon name="folder" size={17}/> Open output</button></div>
      {!history.length && <p>No files exported for this project yet.</p>}
      <div className="result-list">{history.map(item => <div key={item.id} className="result"><span className="file-tag">{item.kind.toUpperCase()}</span>
        <div className="grow" title={item.path}><strong>{filename(item.path)}</strong><small>{item.created} UTC</small></div>
        <button className="quiet small" aria-label={"Open folder for " + filename(item.path)}
          onClick={() => void action(async () => { await api(endpoint(project.id, "/exports/open"), "POST", { id: item.id }); })}><Icon name="folder" size={18}/></button></div>)}</div>
      {jobs.filter(entry => ["failed", "cancelled", "interrupted"].includes(entry.status)).slice(-5).reverse().map(entry =>
        <div className="result" key={entry.id}><div className="grow"><strong>{entry.action} · {entry.status}</strong><small>{entry.message}</small></div>
          <button className="quiet" disabled={busy} onClick={() => void action(() => run(entry.action, entry.options))}>Retry</button></div>)}
    </section>
  </div>;
}

createRoot(document.getElementById("root")!).render(<StrictMode><App/></StrictMode>);
