// HR only: export the organisation structure as CSV, and import one from the HR system (preview first, then apply).
import { useState } from "react";
import { createPortal } from "react-dom";
import { api } from "./api";

type Detail = { field: string; from: string | null; to: string | null };
type Change = { row: number; employee_id: string; name: string | null; kind: "manager" | "update" | "new" | "rejoin" | "remove"; details: Detail[] };
type Preview = { rows: number; file_sha256: string; counts: Record<Change["kind"], number>; changes: Change[];
  errors: { row: number | null; employee_id: string | null; message: string }[]; warnings: string[]; can_apply: boolean };

const KIND = { manager: "Manager changes", update: "Other updates", new: "New people", rejoin: "Returning people", remove: "Leavers" } as const;
const FIELD: Record<string, string> = { manager_id: "Manager", name: "Name", title: "Title", department: "Department", team: "Team",
  location: "Location", start_date: "Start date" };

async function download() {
  const res = await fetch("/api/hr/org/export", { credentials: "same-origin" });
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail ?? res.statusText);
  const name = /filename="([^"]+)"/.exec(res.headers.get("content-disposition") ?? "")?.[1] ?? "organisation.csv";
  const url = URL.createObjectURL(await res.blob());
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  document.body.appendChild(a); a.click(); a.remove(); URL.revokeObjectURL(url);
}

function ImportDialog({ onClose, onApplied }: { onClose: () => void; onApplied: (text: string) => void }) {
  const [file, setFile] = useState<{ name: string; text: string } | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const pick = async (f: File | undefined) => {
    setPreview(null); setConfirm(false); setErr(null);
    if (!f) return;
    if (f.size > 1_000_000) { setErr("The file is larger than 1 MB."); return; }
    const text = await f.text();
    setFile({ name: f.name, text });
    setBusy(true);
    try { setPreview(await api.post<Preview>("/hr/org/import/preview", { csv: text })); } catch (e) { setErr((e as Error).message); }
    setBusy(false);
  };
  const apply = async () => {
    if (!file || !preview) return;
    setBusy(true);
    try {
      const r = await api.post<{ counts: Record<string, number>; changes: number }>("/hr/org/import/apply", { csv: file.text, file_sha256: preview.file_sha256 });
      onApplied(`Import applied from ${file.name}: ${r.changes} change${r.changes === 1 ? "" : "s"} (${r.counts.manager} manager, ${r.counts.update} other, ${r.counts.new} new, ${r.counts.rejoin} returning, ${r.counts.remove} leaver${r.counts.remove === 1 ? "" : "s"}). Each change is in the audit log.`);
    } catch (e) { setErr((e as Error).message); setBusy(false); }
  };
  const total = preview ? preview.changes.length : 0;
  return createPortal(
    <div className="modalback" onClick={onClose}>
      <div className="modal os-modal" onClick={(e) => e.stopPropagation()}>
        <div className="row"><h2>Import organisation from the HR system</h2><button className="linkbtn right" onClick={onClose}>Close</button></div>
        <p className="muted small">CSV with columns employee_id, name, manager_id (required) and title, department, team, location, start_date, status.
          {" "}Nothing changes until you apply. People not in the file stay as they are. Sample files: docs/samples/org.</p>
        <label className="os-file"><input type="file" accept=".csv,text/csv" onChange={(e) => pick(e.target.files?.[0])} />
          <span>{file ? `▤ ${file.name}` : "Choose a CSV file…"}</span></label>
        {busy && !preview && <p className="muted">Checking the file…</p>}
        {err && <p className="error">{err}</p>}
        {preview && (
          <>
            <div className="os-counts">
              <span className="os-count"><b>{preview.rows}</b> rows</span>
              {(Object.keys(KIND) as Change["kind"][]).map((k) => <span key={k} className={`os-count ${k}`}><b>{preview.counts[k]}</b> {KIND[k].toLowerCase()}</span>)}
              <span className={`os-count ${preview.errors.length ? "bad" : "ok"}`}><b>{preview.errors.length}</b> error{preview.errors.length === 1 ? "" : "s"}</span>
            </div>
            {preview.errors.length > 0 && (
              <div className="os-errors">
                <b>Fix these in the file, then choose it again. Nothing can be applied while there are errors.</b>
                <table><thead><tr><th>Row</th><th>Employee</th><th>Problem</th></tr></thead>
                  <tbody>{preview.errors.map((e, i) => <tr key={i}><td>{e.row ?? "—"}</td><td><code>{e.employee_id ?? "—"}</code></td><td>{e.message}</td></tr>)}</tbody></table>
              </div>
            )}
            {preview.warnings.map((w) => <p key={w} className="warnbox small">{w}</p>)}
            {total === 0 && !preview.errors.length && <p className="okbox">Nothing to change: BeOnTrack already matches this file.</p>}
            {(Object.keys(KIND) as Change["kind"][]).map((k) => {
              const list = preview.changes.filter((c) => c.kind === k);
              if (!list.length) return null;
              return (
                <div key={k} className="os-group"><h3>{KIND[k]} <small>{list.length}</small></h3>
                  <table><tbody>{list.map((c) => (
                    <tr key={c.employee_id}><td className="nowrap"><b>{c.name ?? c.employee_id}</b><div className="muted small"><code>{c.employee_id}</code> · row {c.row}</div></td>
                      <td>{k === "rejoin" && <div className="os-rejoin small">Removed in BeOnTrack, active in the HR system: comes back with their records</div>}
                        {k === "remove" ? <span className="os-leave">Removed from BeOnTrack (records kept)</span>
                        : c.details.map((d) => <div key={d.field} className="small">{FIELD[d.field] ?? d.field}: {d.from ? <><s>{d.from}</s> → </> : ""}<b>{d.to ?? "—"}</b></div>)}</td></tr>
                  ))}</tbody></table>
                </div>
              );
            })}
            {preview.can_apply && (confirm
              ? <div className="confirmbox"><b>Apply {total} change{total === 1 ? "" : "s"} to the organisation?</b> Reporting lines change straight away for reviews, reminders and Team reviews.
                  <div className="row"><button className="primary" onClick={apply} disabled={busy}>{busy ? "Applying…" : "Yes, apply"}</button><button onClick={() => setConfirm(false)}>Cancel</button></div></div>
              : <button className="primary" onClick={() => setConfirm(true)}>Apply {total} change{total === 1 ? "" : "s"}…</button>)}
          </>
        )}
      </div>
    </div>,
    document.body,
  );
}

export function OrgSyncButtons({ onApplied }: { onApplied: (text: string) => void }) {
  const [open, setOpen] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  return (
    <span className="os-btns">
      <button onClick={() => download().then(() => setErr(null)).catch((e: Error) => setErr(e.message))} title="Download everyone and their manager as CSV">⇩ Export CSV</button>
      <button onClick={() => setOpen(true)} title="Update managers and details from an HR-system CSV">⇧ Import CSV</button>
      {err && <span className="error small">{err}</span>}
      {open && <ImportDialog onClose={() => setOpen(false)} onApplied={(t) => { setOpen(false); onApplied(t); }} />}
    </span>
  );
}
