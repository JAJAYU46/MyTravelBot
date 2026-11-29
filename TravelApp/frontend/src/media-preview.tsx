import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { RefObject } from "react";
import { activeJob, api, endpoint, filename } from "./model";
import type { Job, Media } from "./model";

export function useMediaKeys(close: (() => void) | null, move: (step: number) => void) {
  useEffect(() => {
    if (!close) return;
    const listener = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) return;
      if (event.key === "Escape") { event.preventDefault(); close(); return; }
      if (event.composedPath().some(node => node instanceof HTMLElement &&
        (node.isContentEditable || node.matches("input,textarea,select,video,audio,[role=slider],[role=combobox]")))) return;
      if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
        event.preventDefault();
        move(event.key === "ArrowLeft" ? -1 : 1);
      }
    };
    window.addEventListener("keydown", listener);
    return () => window.removeEventListener("keydown", listener);
  }, [close, move]);
}

export function MediaPreview({ project, row, video, onTime, onReady, lowQuality, onLowQuality }: {
  project: string; row: Media; video?: RefObject<HTMLVideoElement | null>;
  lowQuality?: boolean; onLowQuality?(low: boolean): void;
  onTime?: (event: React.SyntheticEvent<HTMLVideoElement>) => void;
  onReady?: (event: React.SyntheticEvent<HTMLVideoElement>) => void;
}) {
  const [localLow, setLocalLow] = useState(false);
  const low = row.kind === "video" && (lowQuality ?? localLow);
  const restore = useRef<{time: number; playing: boolean} | null>(null);
  const [proxy, setProxy] = useState(false);
  const [url, setUrl] = useState("");
  const [error, setError] = useState("");
  const [ready, setReady] = useState(false);
  const player = useRef<HTMLVideoElement>(null);
  useLayoutEffect(() => {
    const element = player.current;
    if (element?.readyState) restore.current = {time: element.currentTime, playing: !element.paused};
  }, [low]);
  useEffect(() => {
    const element = player.current;
    return () => {
      if (!element) return;
      element.pause();
      element.removeAttribute("src");
      element.load();
    };
  }, [url]);
  useEffect(() => {
    if (!row.kind || row.missing || row.error) return;
    let disposed = false;
    let waiting: string | undefined;
    const cancel = (id: string) => { void api("/api/jobs/" + id + "/cancel", "POST").catch(() => {}); };
    setUrl(""); setError(""); setReady(false);
    const path = endpoint(project, "/source-preview/" + row.id) + "?proxy=" + proxy + "&low=" + low;
    async function load() {
      const result = await api<{url?: string; job?: string}>(path, "POST");
      if (disposed) { if (result.job) cancel(result.job); return; }
      if (result.url) { setUrl(result.url); return; }
      if (!result.job) throw new Error("Source preview is unavailable.");
      waiting = result.job;
      while (!disposed) {
        const job = await api<Job>("/api/jobs/" + result.job);
        if (disposed) return;
        if (!activeJob(job)) {
          waiting = undefined;
          if (job.status !== "done" || !job.result?.preview) throw new Error(job.message);
          setUrl(job.result.preview);
          return;
        }
        await new Promise(resolve => window.setTimeout(resolve, 250));
      }
    }
    void load().catch(reason => { if (!disposed) setError(reason.message); });
    return () => { disposed = true; if (waiting) cancel(waiting); };
  }, [project, row.id, row.kind, row.missing, row.error, proxy, low]);
  const fail = () => {
    if (row.kind === "video" && !proxy) setProxy(true);
    else setError("This media could not be played or displayed.");
  };
  return <><div className="source-preview" aria-label="Media preview">
    {error || row.missing || row.error || !row.kind ? <p role="status">{error || "This source is unavailable."}</p> :
      <>{!ready && <p role="status" className="preview-state">{proxy ? "Preparing compatible video…" : "Loading media…"}</p>}
        {url && (row.kind === "image" ? <img src={url} alt={filename(row.path)} onLoad={() => setReady(true)} onError={fail}/> :
          <video key={url} ref={node => {player.current = node; if (video) video.current = node;}} controls playsInline preload="metadata" src={url} aria-label={filename(row.path)}
            onLoadedMetadata={event => {
              setReady(true); onReady?.(event);
              const node = event.currentTarget;
              if (restore.current) {
                const previous = restore.current;
                restore.current = null;
                node.currentTime = Math.min(previous.time, node.duration || previous.time);
                if (previous.playing) void node.play().catch(() => {});
              }
            }} onTimeUpdate={onTime} onError={fail}/>)}</>}
  </div>
    {row.kind === "video" && <label className="check"><input type="checkbox" checked={low} onChange={event => {
      (onLowQuality ?? setLocalLow)(event.target.checked);
    }}/>Low Resolution Mode</label>}
  </>;
}

export function MediaNavigation({ index, count, move }: { index: number; count: number; move(step: number): void }) {
  return <div className="row end preview-navigation">
    <button disabled={index <= 0} onClick={() => move(-1)}>Previous</button>
    <span aria-live="polite">{index >= 0 ? index + 1 : 0} / {count}</span>
    <button disabled={index < 0 || index >= count - 1} onClick={() => move(1)}>Next</button>
  </div>;
}
