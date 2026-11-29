import { useRef, useState } from "react";
import { Icon } from "./icons";
import { defaults, filename, newPhoto, templates, themes, thumbnail } from "./model";
import type { Book, BookPage, BookSettings, Media, Photo, Pick, Project, Run, Template } from "./model";

type Props = {
  project: Project; rows: Media[]; book: Book | null; change(book: Book): void; save(book: Book, target?: string): Promise<void>;
  busy: boolean; pick: Pick; run: Run; action(operation: () => Promise<void>): Promise<void>; alert(text: string, bad?: boolean): void;
};

function Paper({ page, width, height, project, family }: {
  page: BookPage; width: number; height: number; project: string; family: string;
}) {
  const margin = Math.min(width, height) * .076;
  const gap = margin * .35;
  const top = margin + (page.title ? Math.min(height * .18, 28) : 0);
  const captionHeight = page.caption ? Math.min(height * .23, 12 + page.caption.length * .035) : 0;
  const bottom = height - margin - captionHeight;
  const columns = page.template === "grid" || (page.template === "pair" && width >= height) ? 2 : 1;
  const rows = page.template === "grid" || (page.template === "pair" && width < height) ? 2 : 1;
  const cellWidth = (width - 2 * margin - (columns - 1) * gap) / columns;
  const cellHeight = (bottom - top - (rows - 1) * gap) / rows;
  const rect = (x: number, y: number, w: number, h: number) => ({
    left: x / width * 100 + "%", top: y / height * 100 + "%", width: w / width * 100 + "%", height: h / height * 100 + "%",
  });
  const titleY = page.template === "closing" ? height * .4 : margin;
  return <div className="paper" style={{aspectRatio: width + "/" + height, color: page.color, background: page.background,
    fontFamily: family === "serif" ? "Georgia, serif" : "Arial, sans-serif"}}>
    {page.title && <div className={"paper-title " + page.template} style={rect(margin, titleY, width - 2 * margin,
      page.template === "closing" ? height * .2 : top - margin)}>{page.title}</div>}
    {page.photos.map((photo, index) => <img key={index} alt={filename(photo.path)} src={thumbnail(project, photo.media_id, photo.frame_ms)}
      style={{...rect(margin + index % columns * (cellWidth + gap), top + Math.floor(index / columns) * (cellHeight + gap), cellWidth, cellHeight),
        objectFit: photo.fit === "crop" ? "cover" : "contain", objectPosition: photo.crop_x * 100 + "% " + photo.crop_y * 100 + "%"}}/>)}
    {page.caption && <div className="paper-caption" style={rect(margin, bottom + gap / 2, width - 2 * margin, height - margin - bottom)}>{page.caption}</div>}
  </div>;
}

export function BookEditor({ project, rows, book, change, save, busy, pick, run, action, alert }: Props) {
  const [settings, setSettings] = useState<BookSettings>(() => book?.settings || defaults(project.name));
  const [mode, setMode] = useState("fast");
  const [focused, setFocused] = useState("");
  const [source, setSource] = useState("");
  const [slot, setSlot] = useState(0);
  const dragged = useRef("");
  const library = rows.filter(row => row.kind && !row.missing && !row.error);
  const pendingPhoto = library.find(row => row.id === source);
  const focusIndex = book ? Math.max(0, book.pages.findIndex(page => page.id === focused)) : -1;
  const page = book?.pages[focusIndex];
  const photo = page?.photos[slot];

  function settingsField<K extends keyof BookSettings>(key: K, value: BookSettings[K]) {
    const next = { ...settings, [key]: value };
    setSettings(next);
    if (book && (key === "size" || key === "orientation" || key === "font" || key === "title")) {
      const short = next.size === "A4" ? 210 : 148;
      const long = next.size === "A4" ? 297 : 210;
      change({ ...book, settings: { ...book.settings, [key]: value },
        size_mm: next.orientation === "portrait" ? [short, long] : [long, short] });
    }
  }

  function update(changes: Partial<BookPage>) {
    if (!book || !page) return;
    change({ ...book, pages: book.pages.map(item => item.id === page.id ? { ...item, ...changes } : item) });
  }

  function updatePhoto(fields: Partial<Photo>) {
    if (!page || !photo) return;
    update({ photos: page.photos.map((item, index) => index === slot ? { ...item, ...fields } : item) });
  }

  function move(from: string, to: string) {
    if (!book || from === to) return;
    const pages = [...book.pages];
    const original = pages.findIndex(item => item.id === from);
    const next = pages.findIndex(item => item.id === to);
    if (original < 0 || next < 0) return;
    pages.splice(next, 0, pages.splice(original, 1)[0]);
    change({ ...book, pages }); setFocused(from); setSlot(0);
  }

  function addPage() {
    if (!book) return;
    const next: BookPage = { id: crypto.randomUUID(), template: "single", title: "", caption: "", photos: [], ...themes[settings.theme] };
    const pages = [...book.pages];
    pages.splice(focusIndex + 1, 0, next);
    change({ ...book, pages }); setFocused(next.id); setSlot(0);
  }

  function placePhoto(append = false) {
    if (!page || !pendingPhoto) return;
    const photos = [...page.photos];
    if (append && photos.length < templates[page.template]) {
      photos.push(newPhoto(pendingPhoto)); setSlot(photos.length - 1);
    } else if (!append && photos[slot]) photos[slot] = newPhoto(pendingPhoto);
    else return;
    update({ photos });
  }

  return <div className="editor-stack">
    <section className="panel section"><div className="section-header"><div><h2>Book settings</h2>
      <p>Adjust the page format or generate a new layout from the media library.</p></div>
      <button className="primary icon-button" disabled={busy || !library.length || !settings.title.trim()} onClick={() => void action(async () => {
        if (book && !window.confirm("Replace the current layout with a newly generated photobook?")) return;
        await run("book", { settings, mode });
        setFocused(""); setSlot(0);
      })}><Icon name="book" size={17}/>{book ? "Regenerate layout" : "Generate photobook"}</button></div>
      <fieldset disabled={busy} className="row wrap book-settings">
        <label className="field grow"><span>Book title</span><input value={settings.title} onChange={event => settingsField("title", event.target.value)}/></label>
        <label className="field compact"><span>Size</span><select value={settings.size} onChange={event => settingsField("size", event.target.value as BookSettings["size"])}>
          <option>A5</option><option>A4</option></select></label>
        <label className="field compact"><span>Orientation</span><select value={settings.orientation} onChange={event => settingsField("orientation", event.target.value as BookSettings["orientation"])}>
          <option value="landscape">Landscape</option><option value="portrait">Portrait</option></select></label>
        <label className="field compact"><span>Typography</span><select value={settings.font} onChange={event => settingsField("font", event.target.value as BookSettings["font"])}>
          <option value="sans">Sans serif</option><option value="serif">Serif</option></select></label>
        <label className="field compact"><span>Theme</span><select value={settings.theme} onChange={event => settingsField("theme", event.target.value as BookSettings["theme"])}>
          {Object.keys(themes).map(theme => <option key={theme}>{theme}</option>)}</select></label>
        <label className="field compact"><span>Pages near</span><input type="number" min={3} max={60} value={settings.pages}
          onChange={event => settingsField("pages", Math.max(3, Math.min(60, +event.target.value)))}/></label>
        <label className="field compact"><span>Photo density</span><select value={settings.density} onChange={event => settingsField("density", +event.target.value)}>
          {[1, 2, 3, 4].map(value => <option key={value} value={value}>{value} per page</option>)}</select></label>
        <label className="field compact"><span>Chapter grouping</span><select value={settings.grouping} onChange={event => settingsField("grouping", event.target.value as BookSettings["grouping"])}>
          <option value="date">Dates</option><option value="folder">Source folders</option><option value="none">No grouping</option></select></label>
        <label className="field compact"><span>Analysis mode</span><select value={mode} onChange={event => setMode(event.target.value)}>
          <option value="fast">Fast Mode</option><option value="smart">Smart Mode</option></select></label>
        <label className="check"><input type="checkbox" checked={settings.captions} onChange={event => settingsField("captions", event.target.checked)}/> Date or folder labels</label>
        <label className="check"><input type="checkbox" checked={!!settings.coordinates} onChange={event => settingsField("coordinates", event.target.checked)}/> GPS captions where available</label>
      </fieldset>
    </section>
    {!book ? <div className="panel empty"><Icon name="book" size={35}/><h3>No pages yet</h3><p>Scan source folders, then generate the photobook.</p></div> :
      <div className="book-workspace"><aside className="panel section book-pages">
        <div className="section-header"><h2>Pages <small>{book.pages.length}</small></h2><button className="quiet small" aria-label="Add page" disabled={busy} onClick={addPage}>
          <Icon name="plus"/></button></div>
        <div className="page-thumbnails">{book.pages.map((item, index) => <button key={item.id} className={"page-thumb " + (item.id === page?.id ? "selected" : "")}
          draggable={!busy} onDragStart={event => {dragged.current = item.id; event.dataTransfer.setData("text/plain", item.id);}}
          onDragOver={event => event.preventDefault()} onDrop={event => {event.preventDefault(); move(dragged.current, item.id);}}
          onClick={() => {setFocused(item.id); setSlot(0);}}>
          <Paper page={item} width={book.size_mm[0]} height={book.size_mm[1]} project={project.id} family={settings.font}/>
          <small>{index + 1}. {item.title || item.template}</small></button>)}</div>
      </aside><section className="panel section book-preview"><div className="section-header"><h2>Page preview</h2><small>{book.size_mm.join(" × ")} mm</small></div>
        {page && <div className="paper-stage"><Paper page={page} width={book.size_mm[0]} height={book.size_mm[1]} project={project.id} family={settings.font}/></div>}
        <div className="row wrap book-actions">
          <button disabled={busy} onClick={() => void action(async () => {await save(book); alert("Saved photobook edit.");})}>Save JSON</button>
          <button disabled={busy} onClick={() => void action(async () => {const target = await pick("save", "New file path ending in .book.json");
            if (target) {await save(book, target); alert("Saved photobook JSON.");}})}>Save as</button>
          <button disabled={busy} onClick={() => void action(async () => {await save(book); await run("export", { mode: "pptx" });})}>Export PPTX</button>
          <button disabled={busy} onClick={() => void action(async () => {await save(book); await run("export", { mode: "pdf" });})}>Export PDF</button>
        </div>
      </section>{page && <aside className="panel section book-controls"><h2>Edit page {focusIndex + 1}</h2><fieldset disabled={busy}>
        <label className="field"><span>Template</span><select value={page.template} onChange={event => {
          const template = event.target.value as Template;
          if (page.photos.length > templates[template] && !window.confirm("Remove photos that do not fit the new template?")) return;
          update({ template, photos: page.photos.slice(0, templates[template]) }); setSlot(0);
        }}>{Object.keys(templates).map(template => <option key={template}>{template}</option>)}</select></label>
        <label className="field"><span>Page title</span><input value={page.title} maxLength={180} onChange={event => update({title: event.target.value})}/></label>
        <label className="field"><span>Caption</span><textarea aria-label="Caption" value={page.caption} maxLength={500} rows={3} onChange={event => update({caption: event.target.value})}/></label>
        <div className="row wrap color-pickers"><label>Background <input aria-label="Page background" type="color" value={page.background}
          onChange={event => update({background: event.target.value})}/></label><label>Text <input aria-label="Text color" type="color" value={page.color}
          onChange={event => update({color: event.target.value})}/></label></div>
        {templates[page.template] > 0 && <><label className="field"><span>Photo from library</span>
          <select value={source} onChange={event => setSource(event.target.value)}><option value="">Choose source</option>
            {library.map(row => <option key={row.id} value={row.id}>{filename(row.path)}</option>)}</select></label>
          {page.photos.length > 0 && <label className="field"><span>Photo to edit</span><select value={slot} onChange={event => setSlot(+event.target.value)}>
            {page.photos.map((item, index) => <option key={index} value={index}>{index + 1}. {filename(item.path)}</option>)}</select></label>}
          <div className="row wrap"><button disabled={!pendingPhoto || !photo} onClick={() => placePhoto()}>Replace</button>
            <button disabled={!pendingPhoto || page.photos.length >= templates[page.template]} onClick={() => placePhoto(true)}>Add photo</button>
            {photo && <button className="quiet" onClick={() => {update({ photos: page.photos.filter((_, index) => index !== slot) }); setSlot(0);}}>Remove</button>}</div>
          {photo && <><label className="field"><span>Photo framing</span><select value={photo.fit} onChange={event => updatePhoto({fit: event.target.value as Photo["fit"]})}>
            <option value="crop">Fill frame</option><option value="fit">Fit photo</option></select></label>
            {photo.fit === "crop" && <div className="crop-sliders"><label>Horizontal crop <input type="range" min={0} max={1} step={.02} value={photo.crop_x}
              onChange={event => updatePhoto({crop_x: +event.target.value})}/></label>
              <label>Vertical crop <input type="range" min={0} max={1} step={.02} value={photo.crop_y}
                onChange={event => updatePhoto({crop_y: +event.target.value})}/></label></div>}</>}</>}
        <div className="row wrap page-order"><button disabled={focusIndex === 0} onClick={() => move(page.id, book.pages[focusIndex - 1].id)}>Move up</button>
          <button disabled={focusIndex >= book.pages.length - 1} onClick={() => move(page.id, book.pages[focusIndex + 1].id)}>Move down</button>
          <button className="danger quiet" disabled={book.pages.length < 2} onClick={() => {
            change({ ...book, pages: book.pages.filter(item => item.id !== page.id) }); setSlot(0);
          }}>Delete page</button></div>
      </fieldset></aside>}</div>}
  </div>;
}
