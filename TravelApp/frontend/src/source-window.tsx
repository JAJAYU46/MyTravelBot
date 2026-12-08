import { useEffect, useRef, useState } from "react";
import { MediaPreview } from "./media-preview";
import { clock, filename } from "./model";
import type { Media } from "./model";

export type SourceRange = { source_in_ms: number; source_out_ms: number };

export function sourceRange(start: number, total: number, slot: number): SourceRange {
  const length = Math.min(slot, total);
  const source_in_ms = Math.min(total - length, Math.max(0, Math.round(start)));
  return {source_in_ms, source_out_ms: source_in_ms + length};
}

export function SourceWindow({project, row, slot, rate = 1, range, commit}: {
  project: string; row: Media; slot: number; rate?: number; range: SourceRange; commit(range: SourceRange): void;
}) {
  const total = row.duration_ms || 0;
  const [draft, setDraft] = useState<SourceRange | null>(null);
  const [loop, setLoop] = useState(false);
  const [playWindow, setPlayWindow] = useState(false);
  const [playerEpoch, setPlayerEpoch] = useState(0);
  const [ready, setReady] = useState(false);
  const video = useRef<HTMLVideoElement>(null);
  const dragging = useRef<number | null>(null);
  const selection = draft || range;
  const start = selection.source_in_ms, end = selection.source_out_ms;
  const sourceSlot = Math.ceil(slot * rate);
  const playbackEnd = rate === 1 ? end : Math.min(end, start + sourceSlot);
  const remaining = Math.max(0, Math.round(slot - (end - start) / rate));
  const label = "Source start (s)";

  function select(next: SourceRange) {
    if (video.current && video.current.readyState >= 1) {
      video.current.pause();
      video.current.currentTime = next.source_in_ms / 1000;
    }
    setPlayWindow(false);
    if (next.source_in_ms !== range.source_in_ms || next.source_out_ms !== range.source_out_ms) commit(next);
  }

  useEffect(() => {
    if (video.current) video.current.playbackRate = rate;
  }, [rate]);

  useEffect(() => {
    const node = video.current;
    if (!playWindow || !node) return;
    let frame = 0;
    const check = (_: number, metadata: VideoFrameCallbackMetadata) => {
      if (metadata.mediaTime * 1000 >= playbackEnd) {
        if (loop) node.currentTime = start / 1000;
        else {node.pause(); setPlayWindow(false); return;}
      }
      frame = node.requestVideoFrameCallback(check);
    };
    if (node.requestVideoFrameCallback) frame = node.requestVideoFrameCallback(check);
    return () => { if (frame) node.cancelVideoFrameCallback(frame); };
  }, [playWindow, loop, start, playbackEnd, playerEpoch]);

  const atPointer = (event: React.PointerEvent<HTMLDivElement>) => {
    const bounds = event.currentTarget.getBoundingClientRect();
    return (event.clientX - bounds.left) / bounds.width * total;
  };

  return <div className="source-window">
    <div className="section-header"><div><h3>Source window</h3>
      <small>{filename(row.path)} · Full source {clock(total, true)} · Fixed timeline slot {clock(slot, true)}</small>
    </div></div>
    <MediaPreview key={row.id} project={project} row={row} video={video} onReady={event => {
      setReady(true); setPlayerEpoch(epoch => epoch + 1);
      event.currentTarget.playbackRate = rate;
      event.currentTarget.currentTime = start / 1000;
    }} onTime={event => {
      const node = event.currentTarget;
      if (playWindow && !node.requestVideoFrameCallback && node.currentTime >= playbackEnd / 1000) {
        if (loop) node.currentTime = start / 1000;
        else {node.pause(); setPlayWindow(false);}
      }
      if (playWindow && node.ended && loop) {
        node.currentTime = start / 1000; void node.play().catch(() => setPlayWindow(false));
      }
    }}/>
    <div className="source-window-track" aria-hidden="true" onPointerDown={event => {
      if (!total) return;
      const at = atPointer(event);
      dragging.current = at >= start && at <= end ? at - start : (end - start) / 2;
      event.currentTarget.setPointerCapture(event.pointerId);
      setDraft(sourceRange(at - dragging.current, total, sourceSlot));
    }} onPointerMove={event => {
      if (dragging.current !== null) setDraft(sourceRange(atPointer(event) - dragging.current, total, sourceSlot));
    }} onPointerUp={event => {
      if (dragging.current === null) return;
      const result = sourceRange(atPointer(event) - dragging.current, total, sourceSlot);
      dragging.current = null; setDraft(null); select(result);
    }} onPointerCancel={() => {dragging.current = null; setDraft(null);}}>
      <span style={{left: start / Math.max(total, 1) * 100 + "%", width: (end - start) / Math.max(total, 1) * 100 + "%"}}/>
    </div>
    <div className="row wrap">
      <label className="field compact"><span>{label}</span><input type="number" aria-label={label} step=".001" min={0}
        max={Math.max(0, total - sourceSlot) / 1000} key={start} defaultValue={(start / 1000).toFixed(3)}
        onBlur={event => {
          const value = Number(event.target.value);
          if (event.target.value && Number.isFinite(value) && Math.round(value * 1000) !== start) {
            select(sourceRange(value * 1000, total, sourceSlot));
          }
          event.target.value = (sourceRange(value * 1000 || 0, total, sourceSlot).source_in_ms / 1000).toFixed(3);
        }} onKeyDown={event => {if (event.key === "Enter") event.currentTarget.blur();}}/></label>
      {[-1000, -100, 100, 1000].map(offset => <button key={offset} aria-label={"Slip " + offset + " milliseconds"}
        disabled={sourceRange(start + offset, total, sourceSlot).source_in_ms === start && end - start === Math.min(total, sourceSlot)}
        onClick={() => select(sourceRange(start + offset, total, sourceSlot))}>{offset > 0 ? "+" : "−"}{Math.abs(offset / 1000)}s</button>)}
      <small>In {clock(start, true)} · Out {clock(end, true)}</small>
    </div>
    <div className="row wrap">
      <button disabled={!ready} onClick={() => {
        if (!video.current) return;
        video.current.currentTime = start / 1000;
        setPlayWindow(true);
        void video.current.play().catch(() => setPlayWindow(false));
      }}>Play source window</button>
      <button disabled={!ready || !playWindow} onClick={() => {
        video.current?.pause(); setPlayWindow(false);
      }}>Stop window</button>
      <label className="check"><input type="checkbox" checked={loop} onChange={event => setLoop(event.target.checked)}/>Loop window</label>
      {remaining > 0 && <small role="status">The final frame holds for {clock(remaining, true)}.</small>}
    </div>
  </div>;
}
