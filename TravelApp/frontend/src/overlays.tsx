import { useEffect, useId, useRef, useState } from "react";
import type { ReactNode } from "react";
import { api, clock, endpoint } from "./model";
import type { Film, ImageOverlay, Overlay, OverlayBase, TextOverlay } from "./model";

const limit = 64;
const beatTolerance = 175;
const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value));
const percent = (value: number) => value * 100 + "%";
const nameOf = (item: Overlay) => item.type === "text" ? item.text.trim().split("\n")[0] || "Text" : item.name || "Image";

function overlaps(items: Overlay[], item: Pick<Overlay, "layer" | "start_ms" | "end_ms"> & {id?: string}) {
  return items.some(other => other.id !== item.id && other.layer === item.layer &&
    other.start_ms < item.end_ms && other.end_ms > item.start_ms);
}

function ordered(items: Overlay[]) {
  return [...items].sort((a, b) => a.layer - b.layer);
}

export function timedOverlay(film: Film, item: Overlay, mode: "move" | "start" | "end", delta: number) {
  const minimum = Math.min(film.duration_ms, Math.ceil(1000 / film.render.fps));
  function edge(target: number, low: number, high: number) {
    const bounded = clamp(target, low, high);
    if (!film.snap || !delta) return bounded;
    const nearest = film.audio_analysis.beats.reduce<number | null>((closest, beat) =>
      beat >= low && beat <= high && Math.abs(beat - bounded) <= beatTolerance &&
      (closest === null || Math.abs(beat - bounded) < Math.abs(closest - bounded)) ? beat : closest, null);
    return nearest ?? bounded;
  }
  if (mode === "start" && item.end_ms >= minimum)
    return {...item, start_ms: edge(item.start_ms + delta, 0, item.end_ms - minimum)};
  if (mode === "end" && item.start_ms + minimum <= film.duration_ms)
    return {...item, end_ms: edge(item.end_ms + delta, item.start_ms + minimum, film.duration_ms)};
  if (mode !== "move") return item;
  const length = item.end_ms - item.start_ms;
  const start_ms = edge(item.start_ms + delta, 0, film.duration_ms - length);
  return {...item, start_ms, end_ms: start_ms + length};
}

export function useOverlayEditor(film: Film | null, project: string, playhead: number, save: (film: Film) => void,
                                 action: (operation: () => Promise<void>) => Promise<void>, alert: (message: string) => void) {
  const [selected, select] = useState("");
  const [draft, setDraft] = useState<{film: Film; item: Overlay} | null>(null);
  const [clipboard, copy] = useState<Overlay | null>(null);
  const [emptyTracks, setEmptyTracks] = useState<number[]>([]);
  const [addLayer, setAddLayer] = useState<number | null>(null);
  const [uploading, setUploading] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const replacing = useRef("");
  const activeFilm = useRef(film);
  activeFilm.current = film;
  const items = film?.overlays ?? [];
  const active = items.find(item => item.id === selected);
  const draftItem = draft?.film === film ? draft.item : null;
  function blocked(item: Overlay) {
    const original = items.find(other => other.id === item.id);
    return !!original && (item.layer !== original.layer || item.start_ms !== original.start_ms ||
      item.end_ms !== original.end_ms) && overlaps(items, item);
  }
  const shown = draftItem && !blocked(draftItem)
    ? items.map(item => item.id === draftItem.id ? draftItem : item) : items;
  const layers = [...new Set([...emptyTracks, ...items.map(item => item.layer)])].sort((a, b) => a - b);

  function keepTrack(layer: number) {
    setEmptyTracks(previous => previous.includes(layer) ? previous : [...previous, layer]);
  }

  function addTrack() {
    const layer = Array.from({length: limit}, (_, index) => index).find(index => !layers.includes(index));
    if (layer === undefined) return;
    keepTrack(layer);
    setAddLayer(layer);
  }

  function write(next: Overlay[]) {
    if (film) save({...film, overlays: next});
  }
  function commit(item: Overlay) {
    const original = items.find(value => value.id === item.id);
    if (!original) return false;
    if (blocked(item)) {
      alert("This overlay overlaps another segment on the same track.");
      return false;
    }
    if (item.layer !== original.layer) keepTrack(original.layer);
    if (Object.keys(item).some(key => original[key as keyof Overlay] !== item[key as keyof Overlay]))
      write(items.map(value => value.id === item.id ? item : value));
    return true;
  }

  function add(template: Partial<OverlayBase> & ({type: "text"} | Pick<ImageOverlay, "type" | "asset" | "name">) | Overlay,
               target = film, at = playhead, requestedLayer = addLayer) {
    const items = target?.overlays ?? [];
    if (!target || items.length >= limit) return;
    const length = "end_ms" in template && template.end_ms !== undefined && template.start_ms !== undefined
      ? Math.min(target.duration_ms, template.end_ms - template.start_ms) : Math.min(3000, target.duration_ms);
    const minimum = Math.min(target.duration_ms, Math.ceil(1000 / target.render.fps));
    const start = clamp(at, 0, target.duration_ms - minimum);
    const end = Math.min(target.duration_ms, start + Math.max(minimum, length));
    const layer = requestedLayer ?? Array.from({length: limit}, (_, index) => index)
      .find(index => !overlaps(items, {layer: index, start_ms: start, end_ms: end}));
    if (layer === undefined) return;
    const nextStart = items.reduce((next, item) => item.layer === layer && item.start_ms > start
      ? Math.min(next, item.start_ms) : next, end);
    if (nextStart - start < minimum || overlaps(items, {layer, start_ms: start, end_ms: nextStart})) {
      alert("Choose a free time on this overlay track.");
      return;
    }
    const base = {x: .18, y: .14, width: .6, height: .26, visible: true, ...template,
      id: crypto.randomUUID(), layer, start_ms: start, end_ms: nextStart};
    const next: Overlay = template.type === "text"
      ? {text: "Text", font_family: "sans", font_size: 70, bold: false, italic: false,
        align: "center", text_color: "#ffffff", text_opacity: 1, background_enabled: true,
        background_color: "#14283c", background_opacity: .75, padding: 16, radius: 12, ...base, type: "text"}
      : {opacity: 1, rotation: 0, ...base, type: "image", name: template.name, asset: template.asset};
    save({...target, overlays: [...items, next]});
    select(next.id);
  }

  function upload(target = "") {
    replacing.current = target;
    file.current?.click();
  }
  function imagePicked(image?: File) {
    if (!image || !film) return;
    const target = replacing.current;
    setUploading(true);
    void action(async () => {
      try {
        const response = await fetch(endpoint(project, "/overlay-assets"), { method: "POST", body: image });
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.detail || "Could not import the overlay image.");
        const latest = activeFilm.current;
        if (!latest || latest.project_id !== film.project_id) return;
        if (target) {
          const layers = latest.overlays ?? [];
          save({...latest, overlays: layers.map(item => item.id === target && item.type === "image"
            ? {...item, asset: payload.asset, name: image.name} : item)});
        } else add({type: "image", asset: payload.asset, name: image.name}, latest);
      } finally { setUploading(false); }
    });
  }

  function reorder(direction: "front" | "back" | "forward" | "backward") {
    if (!active) return;
    const from = layers.indexOf(active.layer);
    const to = direction === "front" ? layers.length - 1 : direction === "back" ? 0 :
      clamp(from + (direction === "forward" ? 1 : -1), 0, layers.length - 1);
    if (from === to) {
      const siblings = items.filter(item => item.layer === active.layer);
      const index = siblings.indexOf(active);
      const target = direction === "front" ? siblings.length - 1 : direction === "back" ? 0 :
        clamp(index + (direction === "forward" ? 1 : -1), 0, siblings.length - 1);
      if (index !== target) {
        siblings.splice(index, 1);
        siblings.splice(target, 0, active);
        let position = 0;
        write(items.map(item => item.layer === active.layer ? siblings[position++] : item));
      }
      return;
    }
    const order = [...layers];
    const [layer] = order.splice(from, 1);
    order.splice(to, 0, layer);
    write(items.map(item => ({...item, layer: layers[order.indexOf(item.layer)]})));
  }

  return { items, shown, active, select, commit, add, upload, uploading, file, imagePicked, layers, reorder,
    draftItem, blocked, addTrack, addLayer, setAddLayer, canAddTrack: layers.length < limit,
    duplicate: () => { if (active) add(active, film, active.start_ms, null); },
    copy: () => { if (active) copy(active); }, paste: () => { if (clipboard) add(clipboard); }, canPaste: !!clipboard,
    remove: () => { if (active) keepTrack(active.layer); write(items.filter(item => item.id !== selected)); select(""); },
    draft: (value: Overlay | null) => setDraft(value && film ? {film, item: value} : null) };
}
type Editor = ReturnType<typeof useOverlayEditor>;

type Gesture = {item: Overlay; film: Film; pointer: number; x: number; y: number; width: number; height: number;
  mode: "move" | "start" | "end" | "resize"};

function gestureHandlers(film: Film, item: Overlay, editor: Editor, state: React.RefObject<Gesture | null>,
                         mode: Gesture["mode"], disabled: boolean, spatial = false) {
  function at(event: React.PointerEvent<HTMLElement>) {
    const drag = state.current;
    if (!drag || drag.pointer !== event.pointerId || drag.film !== film || disabled) return null;
    const x = event.clientX - drag.x, y = event.clientY - drag.y;
    if (Math.hypot(x, y) < 2) return null;
    if (!spatial && drag.mode !== "resize") {
      let base = drag.item;
      if (drag.mode === "move") {
        const lanes = event.currentTarget.closest(".tracks")?.querySelectorAll<HTMLElement>("[data-overlay-layer]");
        const lane = Array.from(lanes ?? []).find(row => {
          const bounds = row.getBoundingClientRect();
          return event.clientY >= bounds.top && event.clientY < bounds.bottom;
        });
        if (!lane) return null;
        base = {...base, layer: Number(lane.dataset.overlayLayer)};
      }
      const delta = Math.round(x / drag.width * film.duration_ms);
      return timedOverlay(film, base, drag.mode, delta);
    }
    const base = drag.item;
    return drag.mode === "resize" ? {...base, width: clamp(base.width + x / drag.width, .01, 1 - base.x),
      height: clamp(base.height + y / drag.height, .01, 1 - base.y)} :
      {...base, x: clamp(base.x + x / drag.width, 0, 1 - base.width), y: clamp(base.y + y / drag.height, 0, 1 - base.height)};
  }
  function cancel(event: React.PointerEvent<HTMLElement>) {
    if (state.current?.pointer === event.pointerId) {
      state.current = null;
      editor.draft(null);
    }
  }
  return {
    onPointerDown(event: React.PointerEvent<HTMLElement>) {
      if (disabled || event.button !== 0 || state.current) return;
      const surface = event.currentTarget.closest(spatial ? ".overlay-canvas" : ".overlay-lane");
      const bounds = surface?.getBoundingClientRect();
      if (!bounds?.width || !bounds.height) return;
      event.preventDefault();
      event.stopPropagation();
      event.currentTarget.focus();
      editor.select(item.id);
      event.currentTarget.setPointerCapture(event.pointerId);
      state.current = {item, film, pointer: event.pointerId, x: event.clientX, y: event.clientY,
        width: bounds.width, height: bounds.height, mode};
    },
    onPointerMove(event: React.PointerEvent<HTMLElement>) {
      if (state.current?.pointer === event.pointerId) editor.draft(at(event));
    },
    onPointerUp(event: React.PointerEvent<HTMLElement>) {
      if (state.current?.pointer !== event.pointerId) return;
      const value = at(event);
      cancel(event);
      if (value) editor.commit(value);
    },
    onPointerCancel: cancel,
    onLostPointerCapture: cancel,
    onKeyDown(event: React.KeyboardEvent<HTMLElement>) {
      if (event.key === "Escape" && state.current) {
        event.stopPropagation();
        state.current = null;
        editor.draft(null);
      }
    },
  };
}

export function OverlayTracks({film, editor, playhead, disabled}: {film: Film; editor: Editor; playhead: number; disabled: boolean}) {
  const drag = useRef<Gesture | null>(null);
  return <>{[...editor.layers].reverse().map(layer => <OverlayLane key={layer} film={film} editor={editor}
    layer={layer} label={layer + 1} playhead={playhead} drag={drag} disabled={disabled}/>)}</>;
}

function OverlayLane({film, editor, layer, label, playhead, drag, disabled}: {
  film: Film; editor: Editor; layer: number; label: number; playhead: number;
  drag: React.RefObject<Gesture | null>; disabled: boolean;
}) {
  const candidate = editor.draftItem;
  const origin = editor.items.find(item => item.id === candidate?.id);
  const moving = candidate && origin && (candidate.layer !== origin.layer ||
    candidate.start_ms !== origin.start_ms || candidate.end_ms !== origin.end_ms);
  const blocked = moving && editor.blocked(candidate);
  const position = (item: Overlay) => ({left: percent(item.start_ms / film.duration_ms),
    width: percent((item.end_ms - item.start_ms) / film.duration_ms)});
  return <>
    <div className="track-label" title={`Overlay ${label}`}>Overlay {label}</div>
    <div className="overlay-lane" data-overlay-layer={layer}>
      {editor.items.filter(item => item.layer === layer).map(item => {
        const active = item.id === editor.active?.id;
        return <div key={item.id} className={`overlay-segment ${active ? "selected" : ""} ${item.type} ${item.visible ? "" : "hidden-overlay"}`}
          style={position(item)}
          title={`${nameOf(item)} · ${clock(item.start_ms, true)}–${clock(item.end_ms, true)}`}>
          <button type="button" className="overlay-segment-label" aria-pressed={active} onClick={() => editor.select(item.id)}
            {...gestureHandlers(film, item, editor, drag, "move", disabled)}>
            <span aria-hidden="true">{item.type === "text" ? "T" : "▧"}</span> {nameOf(item)}
          </button>
          {active && (["start", "end"] as const).map(edge => <button type="button" key={edge} className={`overlay-edge ${edge}`}
            aria-label={`Trim overlay ${edge}`} {...gestureHandlers(film, item, editor, drag, edge, disabled)}/>)}
        </div>;
      })}
      {moving && candidate.layer === layer && <div aria-hidden="true"
        className={`overlay-drop-preview ${blocked ? "blocked" : ""}`} style={position(candidate)}>{nameOf(candidate)}</div>}
      <span className="wave-playhead timeline-playhead" style={{left: percent(clamp(playhead / film.duration_ms, 0, 1))}}/>
    </div>
  </>;
}

function Raster({project, film, item}: {project: string; film: Film; item: Overlay}) {
  const [src, setSrc] = useState("");
  const [error, setError] = useState("");
  const currentUrl = useRef("");
  const {width, height} = film.render;
  const payload = JSON.stringify({width, height, overlay: {...item, x: 0, y: 0, start_ms: 0, end_ms: 1,
    visible: true, layer: 0}});
  useEffect(() => () => URL.revokeObjectURL(currentUrl.current), []);
  useEffect(() => {
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const response = await fetch(endpoint(project, "/overlay-raster"), {method: "POST",
          headers: {"Content-Type": "application/json"}, body: payload, signal: controller.signal});
        if (!response.ok) throw new Error((await response.json()).detail || "Could not draw the overlay.");
        const image = await response.blob();
        if (controller.signal.aborted) return;
        const url = URL.createObjectURL(image);
        URL.revokeObjectURL(currentUrl.current);
        currentUrl.current = url;
        setSrc(url);
        setError("");
      } catch (error) {
        if (!controller.signal.aborted) {
          setSrc("");
          setError((error as Error).message);
        }
      }
    }, 100);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [project, payload]);
  return error ? <span className="overlay-error" role="status">{error}</span> :
    src ? <img className="overlay-raster" alt="" draggable={false} src={src}/> : null;
}

export function OverlayCanvas({project, film, editor, time, disabled}: {
  project: string; film: Film; editor: Editor; time: number; disabled: boolean;
}) {
  const drag = useRef<Gesture | null>(null);
  const frame = (at: number) => {
    const position = at * film.render.fps / 1000;
    const lower = Math.floor(position);
    return position - lower === .5 ? lower + lower % 2 : Math.round(position);
  };
  const displayed = frame(time);
  return <div className="overlay-canvas" aria-label="Overlay editing canvas">
    {ordered(editor.shown).filter(item => item.visible && displayed >= frame(item.start_ms) &&
      displayed < frame(item.end_ms)).map(item => {
      const active = item.id === editor.active?.id;
      return <div key={item.id} className={`overlay-box ${active ? "selected" : ""}`}
        style={{left: percent(item.x), top: percent(item.y), width: percent(item.width), height: percent(item.height)}}>
        <button type="button" className="overlay-placement" aria-label={`Select and move ${nameOf(item)}`}
          onClick={() => editor.select(item.id)} {...gestureHandlers(film, item, editor, drag, "move", disabled, true)}>
          <Raster project={project} film={film} item={item}/>
        </button>
        {active && <button type="button" className="overlay-scale" aria-label="Resize overlay"
          {...gestureHandlers(film, item, editor, drag, "resize", disabled, true)}/>}
      </div>;
    })}
  </div>;
}

function Numeric({label, value, minimum = 0, maximum, step = 1, update, inline = false}: {
  label: string; value: number; minimum?: number; maximum: number; step?: number; update(value: number): boolean | void; inline?: boolean;
}) {
  return <label className={inline ? "overlay-font-size" : "field compact"}>
    {!inline && <span>{label}</span>}
    <input aria-label={label} title={inline ? label : undefined} type="number" key={value}
      defaultValue={value} min={minimum} max={maximum} step={step} onKeyDown={commitOnEnter}
      onBlur={event => {
        const next = event.target.valueAsNumber;
        if (!Number.isFinite(next) || next < minimum || next > maximum || update(next) === false)
          event.target.value = String(value);
      }}/>
  </label>;
}

function commitOnEnter(event: React.KeyboardEvent<HTMLInputElement>) {
  if (event.key === "Enter" && !event.nativeEvent.isComposing) {
    event.preventDefault();
    event.currentTarget.blur();
  }
}

function Palette({label, color, update}: {label: string; color: string; update(color: string): void}) {
  return <div className="row overlay-color">
    <label className="field compact"><span>{label}</span><input key={color} type="color" defaultValue={color}
      ref={input => {
        if (!input) return;
        const apply = () => { if (input.value !== color.toLowerCase()) update(input.value); };
        // The picker sends input events while dragging and a change event when confirmed.
        input.addEventListener("change", apply);
        return () => input.removeEventListener("change", apply);
      }}/></label>
    <label className="field compact"><span>{label} HEX</span><input key={color} defaultValue={color}
      maxLength={7} onKeyDown={commitOnEnter}
      onBlur={event => {
        if (/^#[\da-f]{6}$/i.test(event.target.value)) update(event.target.value);
        else event.target.value = color;
      }}/></label>
  </div>;
}
const opacity = (label: string, value: number, update: (value: number) => void) =>
  <Numeric label={label + " (%)"} value={Math.round(value * 100)} maximum={100} update={next => update(next / 100)}/>;

function OverlayPopover({label, trigger, children, className}: {
  label: string; trigger: ReactNode; children: ReactNode; className?: string;
}) {
  const id = useId();
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const target = panel.current;
    if (!target) return;
    function place() {
      const anchor = button.current?.getBoundingClientRect();
      if (!target || !anchor) return;
      const above = anchor.top - 14;
      const below = window.innerHeight - anchor.bottom - 14;
      const openAbove = below < 290 && above > below;
      target.style.setProperty("--overlay-anchor-x", `${anchor.left}px`);
      target.style.top = openAbove ? "auto" : `${Math.max(8, anchor.bottom + 6)}px`;
      target.style.bottom = openAbove ? `${Math.max(8, window.innerHeight - anchor.top + 6)}px` : "auto";
      target.style.maxHeight = `${Math.max(0, openAbove ? above : below)}px`;
    }
    function reposition() {
      if (target?.matches(":popover-open")) place();
    }
    target.addEventListener("beforetoggle", place);
    window.addEventListener("resize", reposition);
    window.addEventListener("scroll", reposition, true);
    return () => {
      target.removeEventListener("beforetoggle", place);
      window.removeEventListener("resize", reposition);
      window.removeEventListener("scroll", reposition, true);
    };
  }, []);
  return <>
    <button type="button" ref={button} aria-label={label} title={label} aria-haspopup="dialog"
      className={className} popoverTarget={id}>{trigger}</button>
    <div id={id} ref={panel} popover="auto" className="overlay-popover" role="dialog" aria-label={label}>{children}</div>
  </>;
}

function TextToolbar({item, change, children}: {
  item: TextOverlay; change(update: Partial<TextOverlay>): void; children: ReactNode;
}) {
  const multiline = /[\r\n]/.test(item.text);
  return <div className="overlay-text-toolbar" role="group" aria-label="Text overlay editing">
    <div className="overlay-text-entry">
      {multiline ? <input aria-label="Overlay text" title="Use Expand text to edit multiple lines"
        readOnly value={item.text.replace(/\r\n|\r|\n/g, " ↵ ")}/> :
        <input aria-label="Overlay text" key={item.text} defaultValue={item.text} maxLength={1000} placeholder="Enter text…"
          onKeyDown={commitOnEnter} onBlur={event => change({text: event.target.value})}
          onPaste={event => {
            const text = event.clipboardData.getData("text");
            if (!/[\r\n]/.test(text)) return;
            event.preventDefault();
            const {value, selectionStart, selectionEnd} = event.currentTarget;
            const start = selectionStart ?? value.length;
            const end = selectionEnd ?? start;
            const pasted = text.slice(0, Math.max(0, 1000 - value.length + end - start));
            change({text: value.slice(0, start) + pasted + value.slice(end)});
          }}/>}
      <OverlayPopover label="Expand text" trigger={<span aria-hidden="true">↵</span>} className="overlay-toolbar-icon">
        <label className="field"><span>Multiline text</span>
          <textarea aria-label="Multiline text" key={item.text} rows={4} maxLength={1000} defaultValue={item.text}
            onBlur={event => {
              const text = event.target.value;
              if (text !== item.text.replace(/\r\n?/g, "\n")) change({text});
            }}/></label>
      </OverlayPopover>
    </div>
    <div className="overlay-text-tools">
      <Numeric label="Font size" inline value={item.font_size} minimum={12} maximum={250}
        update={font_size => change({font_size: Math.round(font_size)})}/>
      <OverlayPopover label="Text color settings" trigger={<span className="overlay-color-swatch" aria-hidden="true"
        style={{borderBottomColor: item.text_color}}>A</span>} className="overlay-toolbar-icon">
        <Palette label="Text color" color={item.text_color} update={text_color => change({text_color})}/>
        {opacity("Text opacity", item.text_opacity, text_opacity => change({text_opacity}))}
      </OverlayPopover>
      <div className="overlay-background-tools" role="group" aria-label="Text background">
        <button type="button" aria-label="Background box" title="Toggle background box" aria-pressed={item.background_enabled}
          onClick={() => change({background_enabled: !item.background_enabled})}>BG</button>
        <OverlayPopover label="Background settings" trigger={<span aria-hidden="true">▾</span>} className="overlay-toolbar-icon">
          <label className="check"><input type="checkbox" checked={item.background_enabled}
            onChange={event => change({background_enabled: event.target.checked})}/>Enable background</label>
          <Palette label="Background color" color={item.background_color} update={background_color => change({background_color})}/>
          <div className="overlay-popover-fields">
            {opacity("Background opacity", item.background_opacity, background_opacity => change({background_opacity}))}
            <Numeric label="Padding" value={item.padding} maximum={100} update={padding => change({padding: Math.round(padding)})}/>
            <Numeric label="Corner radius" value={item.radius} maximum={150} update={radius => change({radius: Math.round(radius)})}/>
          </div>
        </OverlayPopover>
      </div>
      <button type="button" className="overlay-toolbar-icon" aria-label="Bold" title="Bold" aria-pressed={item.bold}
        onClick={() => change({bold: !item.bold})}>B</button>
      {children}
    </div>
  </div>;
}

function Typography({item, change}: {item: TextOverlay; change(update: Partial<TextOverlay>): void}) {
  return <div className="row wrap">
      <label className="field compact"><span>Font</span><select aria-label="Overlay font" value={item.font_family}
        onChange={event => change({font_family: event.target.value as TextOverlay["font_family"]})}>
        <option value="sans">Sans</option><option value="serif">Serif</option><option value="cjk">Traditional Chinese</option>
      </select></label>
      <label className="field compact"><span>Alignment</span><select aria-label="Overlay alignment" value={item.align}
        onChange={event => change({align: event.target.value as TextOverlay["align"]})}>
        <option value="left">Left</option><option value="center">Center</option><option value="right">Right</option>
      </select></label>
      <label className="check"><input type="checkbox" checked={item.italic} onChange={event => change({italic: event.target.checked})}/>Italic</label>
  </div>;
}

export function OverlayControls({film, editor, disabled, show}: {
  film: Film; editor: Editor; disabled: boolean; show(time: number): void;
}) {
  const item = editor.active;
  const capacity = editor.items.length >= limit;
  return <fieldset disabled={disabled || editor.uploading} className="overlay-controls">
    <div className="row wrap" aria-label="Overlay actions">
      <button type="button" disabled={!editor.canAddTrack} onClick={editor.addTrack}>Add Overlay Track</button>
      <label className="field compact"><span>Add to track</span><select aria-label="Add to track"
        value={editor.addLayer ?? ""} onChange={event => editor.setAddLayer(event.target.value === "" ? null : +event.target.value)}>
        <option value="">Automatic</option>
        {editor.layers.map(layer => <option key={layer} value={layer}>Overlay {layer + 1}</option>)}
      </select></label>
      <button type="button" disabled={capacity} onClick={() => editor.add({type: "text"})}>Add Text Overlay</button>
      <button type="button" disabled={capacity} onClick={() => editor.upload()}>Add Image Overlay</button>
      <button type="button" disabled={!editor.canPaste || capacity} onClick={editor.paste}>Paste Overlay</button>
      {editor.items.length > 0 && <select aria-label="Select overlay" value={item?.id ?? ""} onChange={event => editor.select(event.target.value)}>
        <option value="">Select overlay</option>
        {editor.items.map((overlay, index) => <option key={overlay.id} value={overlay.id}>{index + 1}. {nameOf(overlay)}</option>)}
      </select>}
      <input type="file" ref={editor.file} accept=".png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp" hidden
        onChange={event => {editor.imagePicked(event.target.files?.[0]); event.target.value = "";}}/>
      {editor.uploading && <small role="status">Importing image…</small>}
    </div>
    {item && <SelectedOverlay key={item.id} film={film} item={item} editor={editor} capacity={capacity} show={show}/>}
  </fieldset>;
}

function SelectedOverlay({film, item, editor, capacity, show}: {
  film: Film; item: Overlay; editor: Editor; capacity: boolean; show(time: number): void;
}) {
  const [advanced, setAdvanced] = useState(false);
  const advancedId = useId();
  const ms = (value: number) => Math.round(value * 1000);
  const secs = (value: number) => value / 1000;
  const minimum = Math.min(film.duration_ms, Math.ceil(1000 / film.render.fps), item.end_ms - item.start_ms);
  const bounds = (change: Partial<OverlayBase>) => editor.commit({...item, ...change});
  const changeText = (change: Partial<TextOverlay>) => {
    if (item.type === "text") editor.commit({...item, ...change});
  };
  const actions = <>
    <button type="button" disabled={capacity} onClick={editor.duplicate}>Duplicate</button>
    <button type="button" className="danger" onClick={editor.remove} aria-label="Delete overlay"
      title="Delete overlay">{item.type === "text" ? "Delete" : "Delete overlay"}</button>
  </>;
  const extraActions = <>
    <button type="button" onClick={() => show(item.start_ms)}>Edit on canvas</button>
    <label className="check"><input type="checkbox" checked={item.visible}
      onChange={event => bounds({visible: event.target.checked})}/>Visible</label>
    <button type="button" onClick={editor.copy}>Copy</button>
  </>;
  const preciseSettings = <>
      <div className="row wrap">
        <Numeric label="Overlay start (s)" value={secs(item.start_ms)} maximum={secs(item.end_ms - minimum)} step={.001}
          update={value => editor.commit(timedOverlay(film, item, "start", ms(value) - item.start_ms))}/>
        <Numeric label="Overlay end (s)" value={secs(item.end_ms)} minimum={secs(item.start_ms + minimum)} maximum={secs(film.duration_ms)} step={.001}
          update={value => editor.commit(timedOverlay(film, item, "end", ms(value) - item.end_ms))}/>
        <Numeric label="Overlay duration (s)" value={secs(item.end_ms - item.start_ms)} minimum={secs(minimum)}
          maximum={secs(film.duration_ms - item.start_ms)} step={.001}
          update={value => editor.commit(timedOverlay(film, item, "end", item.start_ms + ms(value) - item.end_ms))}/>
        <label className="field compact"><span>Overlay track</span><select aria-label="Overlay track" value={item.layer} onChange={event => bounds({layer: +event.target.value})}>
          {editor.layers.map(layer => <option value={layer} key={layer}>Overlay {layer + 1}</option>)}
        </select></label>
      </div>
      <div className="row wrap">
        {([["front", "Bring to Front"], ["forward", "Bring Forward"], ["backward", "Send Backward"], ["back", "Send to Back"]] as const)
          .map(([direction, label]) => <button type="button" key={direction} onClick={() => editor.reorder(direction)}>{label}</button>)}
      </div>
      <div className="row wrap">
        {(["x", "y", "width", "height"] as const).map(field => <Numeric key={field} label={field.toUpperCase() + " (%)"}
          value={+(item[field] * 100).toFixed(2)} minimum={field === "width" || field === "height" ? 1 : 0}
          maximum={((field === "x" ? 1 - item.width : field === "y" ? 1 - item.height :
            field === "width" ? 1 - item.x : 1 - item.y) * 100)} step={.01} update={value => bounds({[field]: value / 100})}/>)}
      </div>
  </>;
  if (item.type === "text") return <div className="overlay-properties compact-overlay-properties">
    <TextToolbar item={item} change={changeText}>
      {actions}
      <button type="button" aria-expanded={advanced} aria-controls={advancedId}
        onClick={() => setAdvanced(value => !value)}>More <span aria-hidden="true">{advanced ? "▴" : "▾"}</span></button>
    </TextToolbar>
    <div className="overlay-advanced" id={advancedId} role="group" aria-label="Advanced overlay settings" hidden={!advanced}>
      {advanced && <>
        <div className="row wrap">{extraActions}</div>
        {preciseSettings}
        <Typography item={item} change={changeText}/>
      </>}
    </div>
  </div>;
  return <div className="overlay-properties">
    <div className="row wrap"><h3>{nameOf(item)}</h3>{extraActions}{actions}</div>
    {preciseSettings}
    <div className="row wrap">
      <button type="button" onClick={() => editor.upload(item.id)}>Replace image</button>
      <button type="button" onClick={() => editor.commit({...item, rotation: ((item.rotation + 90) % 360) as ImageOverlay["rotation"]})}>Rotate image 90°</button>
      <small>{item.rotation}° · Fit within bounds</small>
      {opacity("Image opacity", item.opacity, next => editor.commit({...item, opacity: next}))}
    </div>
  </div>;
}
