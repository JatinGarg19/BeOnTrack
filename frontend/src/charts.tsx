// Small SVG ring charts for the Home stat tiles: animated draw-in, a pop-out on hover and a per-segment tooltip.
import { useEffect, useState, type ReactNode } from "react";

/** Categorical slots in fixed order (validated palette); goal N always wears slot N. */
export const SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"];
export const TRACK = "#e6ebf0";

/** `group`: segments sharing a group (e.g. a goal type's done and in-progress parts) hover and pop out together as one piece. */
export type Segment = { value: number; color: string; label: string; detail?: string; group?: string };

const reduceMotion = () => typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

/** Counts from 0 up to `to` once on mount. */
export function useCountUp(to: number, ms = 900): number {
  const [n, setN] = useState(reduceMotion() ? to : 0);
  useEffect(() => {
    if (reduceMotion()) { setN(to); return; }
    let raf = 0;
    const t0 = performance.now();
    const step = (t: number) => {
      const p = Math.min(1, (t - t0) / ms);
      setN(Math.round(to * (1 - Math.pow(1 - p, 3))));
      if (p < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [to]);
  return n;
}

/** A lighter shade of a hex colour (mixed toward white), e.g. the "in progress" partner of a type colour. */
export function tint(hex: string, amount = 0.55): string {
  const n = parseInt(hex.slice(1), 16);
  const mix = (c: number) => Math.round(c + (255 - c) * amount).toString(16).padStart(2, "0");
  return `#${mix((n >> 16) & 255)}${mix((n >> 8) & 255)}${mix(n & 255)}`;
}

/** A number with its unit: 75%, 4.2/5, 15 min, 6. */
export function fmtValue(v: number, unit: string): string {
  if (!unit) return `${v}`;
  return unit === "%" || unit.startsWith("/") ? `${v}${unit}` : `${v} ${unit}`;
}

/** Overall progress across agreed, measured goals, weighted by goal weight. Null when none has a measurable target. */
export function weightedProgress(goals: { weight: number; status?: string; metric: { pct: number } | null }[]): number | null {
  const measured = goals.filter((g) => g.metric && g.status !== "draft" && g.status !== "pending_approval");
  const w = measured.reduce((n, g) => n + g.weight, 0);
  return w ? Math.round(measured.reduce((n, g) => n + g.weight * g.metric!.pct, 0) / w) : null;
}

export type BarItem = { key: string; label: string; color: string; pct: number | null; title: string; detail: string };

/** Horizontal progress bars, one per goal, filled to the goal's progress %; the fill grows in on first paint. */
export function ProgressBars({ items, compact }: { items: BarItem[]; compact?: boolean }) {
  const [shown, setShown] = useState(reduceMotion());
  useEffect(() => { const raf = requestAnimationFrame(() => setShown(true)); return () => cancelAnimationFrame(raf); }, []);
  return (
    <div className={`pbars${compact ? " compact" : ""}`}>
      {items.map((it) => (
        <div key={it.key} className="pbar" title={`${it.title}\n${it.detail}`}>
          <span className="pbarlabel">{it.label}</span>
          <span className="pbartrack" role="progressbar" aria-label={`${it.title}: ${it.pct == null ? "no measurable target" : `${it.pct}% of target`}`}
            aria-valuemin={0} aria-valuemax={100} aria-valuenow={it.pct ?? undefined}>
            {it.pct != null && <i style={{ width: shown ? `${Math.max(it.pct, 1.5)}%` : 0, background: it.color }} />}
          </span>
          <span className="pbarpct">{it.pct == null ? "—" : `${it.pct}%`}</span>
        </div>
      ))}
    </div>
  );
}

/**
 * Donut / ring. Segments are drawn clockwise from 12 o'clock with a 2px surface gap between them.
 * `total` lets a ring stay partly empty (a meter); by default the segments fill the circle.
 */
export function Ring({ segments, total, size = 92, thickness = 11, center, label, onSelect }: {
  segments: Segment[]; total?: number; size?: number; thickness?: number; center?: (hovered: Segment | null) => ReactNode; label: string;
  onSelect?: (index: number) => void;  // makes each segment clickable (mouse, Enter or Space)
}) {
  const [drawn, setDrawn] = useState(reduceMotion());
  const [hover, setHover] = useState<number | null>(null);
  useEffect(() => { const id = requestAnimationFrame(() => setDrawn(true)); return () => cancelAnimationFrame(id); }, []);

  const r = (size - thickness) / 2 - 4; // leave room for the pop-out
  const c = 2 * Math.PI * r;
  const sum = total ?? segments.reduce((s, x) => s + x.value, 0);
  const visible = segments.filter((s) => s.value > 0);
  const gap = visible.length > 1 ? 2 : 0;
  let offset = 0;
  const arcs = segments.map((s, i) => {
    const len = sum > 0 ? (s.value / sum) * c : 0;
    const start = offset;
    offset += len;
    return { s, i, len, start };
  });
  // Pieces: a group of adjacent segments, or a single segment. Each piece pops out along the middle of its whole span.
  const pieceOf = (i: number) => segments[i].group ?? `#${i}`;
  const midOf: Record<string, number> = {};
  for (const key of new Set(segments.map((_, i) => pieceOf(i)))) {
    const mine = arcs.filter((a) => pieceOf(a.i) === key && a.len > 0);
    if (!mine.length) continue;
    const from = Math.min(...mine.map((a) => a.start)), to = Math.max(...mine.map((a) => a.start + a.len));
    midOf[key] = (((from + to) / 2) / c) * 2 * Math.PI;  // angle of the piece's middle, in the group's rotated frame
  }
  const hoverPiece = hover != null ? pieceOf(hover) : null;
  const pieceSegs = hoverPiece != null ? segments.filter((_, i) => pieceOf(i) === hoverPiece) : [];
  // The hovered piece as one segment: its total value, the first segment's colour and label, and the shared detail.
  const hovered: Segment | null = hover == null ? null
    : { ...segments[hover], color: pieceSegs[0].color, label: pieceSegs[0].label, detail: pieceSegs[0].detail ?? segments[hover].detail,
        value: pieceSegs.reduce((n, x) => n + x.value, 0) };

  return (
    <div className="ring" onMouseLeave={() => setHover(null)}>
      <div className="ringspin">
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img" aria-label={label}>
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={TRACK} strokeWidth={thickness} />
        <g transform={`rotate(-90 ${size / 2} ${size / 2})`}>
          {arcs.map(({ s, i, len, start }) => {
            if (s.value <= 0) return null;
            const dash = Math.max(0, len - gap);
            const on = hoverPiece != null && pieceOf(i) === hoverPiece;
            const pop = on ? 4 : 0;
            const mid = midOf[pieceOf(i)] ?? 0;
            const dx = Math.cos(mid) * pop, dy = Math.sin(mid) * pop; // slide the hovered piece outward, all its parts together
            return (
              <circle key={i} className="arc" cx={size / 2} cy={size / 2} r={r} fill="none" stroke={s.color}
                strokeWidth={on ? thickness + 4 : thickness}
                strokeDasharray={drawn ? `${dash} ${c - dash}` : `0 ${c}`} strokeDashoffset={-start}
                style={{ transform: `translate(${dx}px, ${dy}px)`, transitionDelay: drawn && hover == null ? `${i * 90}ms` : "0ms" }}
                tabIndex={0} aria-label={`${s.label}: ${s.detail ?? s.value}${onSelect ? ". Open" : ""}`} role={onSelect ? "button" : undefined}
                onClick={onSelect ? (e) => { e.stopPropagation(); onSelect(i); } : undefined}
                onKeyDown={onSelect ? (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSelect(i); } } : undefined}
                onMouseEnter={() => setHover(i)} onFocus={() => setHover(i)} onBlur={() => setHover(null)} />
            );
          })}
        </g>
      </svg>
      {center && <div className="ringcenter">{center(hovered)}</div>}
      </div>
      {hovered && <div className="ringtip" role="status"><i style={{ background: hovered.color }} /><b>{hovered.label}</b><span>{hovered.detail ?? hovered.value}</span></div>}
    </div>
  );
}

export function Legend({ items }: { items: { color: string; text: string; onClick?: () => void }[] }) {
  return (
    <div className="legend">
      {items.map((x) => x.onClick
        ? <button key={x.text} type="button" className="legendbtn" onClick={(e) => { e.stopPropagation(); x.onClick!(); }}><i style={{ background: x.color }} />{x.text}</button>
        : <span key={x.text}><i style={{ background: x.color }} />{x.text}</span>)}
    </div>
  );
}
