// Shared UI pieces: logo, data loading, page header and date formatting.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { api } from "./api";

/**
 * BeOnTrack brand marks (files in public/brand, cut from the team's logo sheet).
 * - "sidebar": horizontal logo with white "BeOn", for the navy sidebar
 * - "horizontal": full-colour horizontal logo for light backgrounds
 * - "horizontal-dark": horizontal logo with white "BeOn", for navy backgrounds
 * - "square": app icon with wordmark
 * - "icon": the app icon alone (splash, small spaces)
 */
export function Logo({ variant = "sidebar", size }: { variant?: "sidebar" | "horizontal" | "horizontal-dark" | "square" | "icon"; size?: number }) {
  if (variant === "horizontal") return <img className="logo-h" src="/brand/logo-horizontal.png" alt="BeOnTrack" style={size ? { height: size } : undefined} />;
  if (variant === "horizontal-dark" || variant === "sidebar") {
    return <img className={variant === "sidebar" ? "logo-side" : "logo-h"} src="/brand/logo-horizontal-dark.png" alt="BeOnTrack" style={size ? { height: size } : undefined} />;
  }
  if (variant === "square") return <img className="logo-sq" src="/brand/logo-square-512.png" alt="BeOnTrack" width={size ?? 168} />;
  return <img className="logo-icon" src="/brand/icon-180.png" alt="BeOnTrack" width={size ?? 64} />;
}

export function useLoad<T>(path: string | null, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const seq = useRef(0);  // only the newest request may set the data: a slow older answer must not overwrite a newer one
  const reload = () => {
    if (!path) return;
    const mine = ++seq.current;
    api.get<T>(path).then((d) => { if (mine === seq.current) { setData(d); setError(null); } }).catch((e: Error) => { if (mine === seq.current) setError(e.message); });
  };
  useEffect(reload, [path, ...deps]);
  // No path (for example after signing out): drop what was loaded, so the next person never sees it.
  useEffect(() => { if (!path) { seq.current++; setData(null); setError(null); } }, [path]);
  // When the shell sees that something changed for this person (a manager's decision, a request from the other side), every open
  // loader reloads in place. Local form state is untouched.
  const latest = useRef(reload);
  latest.current = reload;
  useEffect(() => {
    if (!path) return;
    const h = () => latest.current();
    window.addEventListener("bot:changed", h);
    return () => window.removeEventListener("bot:changed", h);
  }, [path]);
  return { data, error, reload, setData };
}

export function PageHead({ title, sub, right }: { title: string; sub?: ReactNode; right?: ReactNode }) {
  return (
    <header className="pagehead">
      <div>
        <h1>{title}</h1>
        {sub && <p className="muted">{sub}</p>}
      </div>
      <div className="headright">{right}<span className="synthetic">Synthetic demo data</span></div>
    </header>
  );
}

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

function utc(iso: string): Date {
  return new Date(iso.length === 10 ? `${iso}T00:00:00Z` : iso);
}

/** "2026-12-17" -> "17 Dec" */
export function day(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = utc(iso);
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()].slice(0, 3)}`;
}

/** "2026-12-21" -> "Monday 21 December 2026" */
export function longDay(iso: string): string {
  const d = utc(iso);
  return `${DAYS[d.getUTCDay()]} ${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
}

/** "2027-01-08" -> "8 January 2027" */
export function fullDay(iso: string): string {
  const d = utc(iso);
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
}

/** Local time of a timestamp: "18 Dec 10:42" */
export function stamp(iso: string | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso.endsWith("Z") ? iso : `${iso}Z`);
  return `${d.getDate()} ${MONTHS[d.getMonth()].slice(0, 3)} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

export function daysBetween(a: string, b: string): number {
  return Math.round((utc(b).getTime() - utc(a).getTime()) / 86400000);
}

export const label = (s: string) => s.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

export function statusChip(status: string) {
  const s = status.toLowerCase();
  const cls = s === "done" || s === "completed" ? "ok" : s.includes("progress") || s === "active" ? "info" : s.includes("risk") ? "warn" : "grey";
  return <span className={`chip ${cls}`}>{label(status)}</span>;
}
