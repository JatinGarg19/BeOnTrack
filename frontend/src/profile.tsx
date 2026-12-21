// Profile changes through HR approval: the sidebar card with its edit icon, the request dialog, and HR's approvals page.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { api, type Me, type MyProfile, type ProfileFields, type ProfileReq } from "./api";
import { PageHead, stamp, useLoad } from "./ui";

const LABELS: Record<keyof ProfileFields, string> = { name: "Name", title: "Job title", location: "Location", phone: "Work phone", photo: "Photo" };
const ORDER: (keyof ProfileFields)[] = ["photo", "name", "title", "location", "phone"];
const LOCATIONS = ["London", "Bengaluru", "Pune", "Dallas", "Remote"];

export const initials = (n: string) => n.split(" ").map((w) => w[0]).join("").slice(0, 2).toUpperCase();

export function Avatar({ name, photo, size = 34, color = "#0a7a87" }: { name: string; photo?: string | null; size?: number; color?: string }) {
  return photo
    ? <img className="avatar-img" src={photo} alt="" width={size} height={size} style={{ width: size, height: size }} />
    : <span className="avatar-ini" style={{ width: size, height: size, background: color, fontSize: size * 0.38 }}>{initials(name)}</span>;
}

/** Resizes a picked image to a 160 px square JPEG (centre crop), so requests stay small. */
async function toAvatar(file: File): Promise<string> {
  if (!file.type.startsWith("image/")) throw new Error("Choose an image file");
  if (file.size > 5_000_000) throw new Error("Choose an image under 5 MB");
  const url = URL.createObjectURL(file);
  try {
    const img = new Image();
    img.src = url;
    await img.decode();
    const s = Math.min(img.naturalWidth, img.naturalHeight);
    const c = document.createElement("canvas");
    c.width = c.height = 160;
    c.getContext("2d")!.drawImage(img, (img.naturalWidth - s) / 2, (img.naturalHeight - s) / 2, s, s, 0, 0, 160, 160);
    return c.toDataURL("image/jpeg", 0.85);
  } finally { URL.revokeObjectURL(url); }
}

/** The signed-in person's card at the bottom of the sidebar. */
export function ProfileCard({ me, onSignOut, onClosed }: { me: Me; onSignOut: () => void; onClosed: () => void }) {
  const [open, setOpen] = useState(false);
  const close = () => { setOpen(false); onClosed(); };
  const prof = useLoad<MyProfile>("/profile", [open]);
  const pending = prof.data?.pending;
  return (
    <div className="who">
      <div className="whotop">
        <Avatar name={me.name} photo={me.photo} size={38} />
        <div className="grow">
          <b>{me.name}</b>
          <span>{[me.department, me.title].filter(Boolean).join(" · ")}</span>
        </div>
        <button className="editbtn" title="Edit my profile" aria-label="Edit my profile" onClick={() => setOpen(true)}>✎</button>
      </div>
      {pending && <span className="pendingchip" title="Your profile updates after HR approves the request">Change pending HR approval</span>}
      <span className="demo">DEMO MODE</span>
      <button onClick={onSignOut} title="Sign out" aria-label="Sign out">Sign out</button>
      {/* rendered at page level, so the dialog does not inherit the sidebar's styles */}
      {open && prof.data && createPortal(<ProfileDialog me={me} data={prof.data} onClose={close} />, document.body)}
    </div>
  );
}

function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  useEffect(() => {
    const esc = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onClose]);
  return (
    <>
      <div className="drawerback modalback" onClick={onClose} />
      <div className="modal" role="dialog" aria-modal="true" aria-label={title}>
        <button className="drawerx" onClick={onClose} aria-label="Close">✕</button>
        <h2>{title}</h2>
        {children}
      </div>
    </>
  );
}

function PhotoField({ value, name, onChange }: { value: string; name: string; onChange: (v: string) => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [err, setErr] = useState<string | null>(null);
  return (
    <div className="photofield">
      <Avatar name={name || "?"} photo={value || null} size={64} />
      <div className="row">
        <button type="button" onClick={() => input.current?.click()}>Upload photo</button>
        {value && <button type="button" onClick={() => onChange("")}>Use initials</button>}
      </div>
      <input ref={input} type="file" accept="image/png,image/jpeg,image/webp" hidden
        onChange={async (e) => { const f = e.target.files?.[0]; if (!f) return; try { setErr(null); onChange(await toAvatar(f)); } catch (x) { setErr((x as Error).message); } e.target.value = ""; }} />
      {err && <span className="error small">{err}</span>}
    </div>
  );
}

function ProfileForm({ v, setV }: { v: ProfileFields; setV: (v: ProfileFields) => void }) {
  return (
    <>
      <PhotoField value={v.photo} name={v.name} onChange={(photo) => setV({ ...v, photo })} />
      <div className="formgrid">
        <label>Name<input value={v.name} maxLength={80} onChange={(e) => setV({ ...v, name: e.target.value })} /></label>
        <label>Job title<input value={v.title} maxLength={120} onChange={(e) => setV({ ...v, title: e.target.value })} /></label>
        <label>Location<select value={LOCATIONS.includes(v.location) ? v.location : "__other"} onChange={(e) => setV({ ...v, location: e.target.value === "__other" ? v.location : e.target.value })}>
          {LOCATIONS.map((l) => <option key={l}>{l}</option>)}
          {!LOCATIONS.includes(v.location) && <option value="__other">{v.location || "Not set"}</option>}
        </select></label>
        <label>Work phone<input value={v.phone} maxLength={30} placeholder="+44 20 7946 0000" onChange={(e) => setV({ ...v, phone: e.target.value })} /></label>
      </div>
    </>
  );
}

function ProfileDialog({ me, data, onClose }: { me: Me; data: MyProfile; onClose: () => void }) {
  const base = { ...data.profile, ...(data.pending?.requested ?? {}) } as ProfileFields;
  const [v, setV] = useState<ProfileFields>({ name: base.name, title: base.title, location: base.location, phone: base.phone, photo: base.photo });
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState(data.pending);
  const changed = ORDER.filter((k) => (v[k] ?? "") !== (data.profile[k] ?? ""));
  const isHr = me.capabilities.includes("hr");  // HR people update their own profile directly, without approval
  const [saved, setSaved] = useState<Partial<ProfileFields>>({});
  const unsaved = changed.filter((k) => (v[k] ?? "") !== (saved[k] ?? data.profile[k] ?? ""));
  const send = async () => {
    setBusy(true);
    try {
      const r = await api.post<ProfileReq>("/profile/requests", v);
      if (r.status === "applied") {
        setPending(null); setSaved({ ...saved, ...r.applied });
        setMsg({ ok: true, text: "Saved. Your profile is updated, and the change is logged." });
      } else {
        setPending(r);
        setMsg({ ok: true, text: "Sent to HR. Your profile updates after HR approves it." });
      }
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    setBusy(false);
  };
  const withdraw = async () => {
    if (!pending) return;
    try { await api.del(`/profile/requests/${pending.id}`); setPending(null); setMsg({ ok: true, text: "Request withdrawn. Nothing was changed." }); }
    catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  };
  const last = data.recent[0];
  return (
    <Modal title="Edit my profile" onClose={onClose}>
      <p className="muted small">{isHr ? "As HR, your changes apply straight away. Each change is logged." : "Changes go to HR for approval. Your profile updates once HR approves them."}</p>
      {pending && (
        <p className="warnbox">A request sent {stamp(pending.created_at)} is waiting for HR: {Object.keys(pending.requested).map((k) => LABELS[k as keyof ProfileFields]).join(", ")}.
          {isHr ? "Save changes applies it now." : "Sending again replaces it."} <button className="linkbtn small" onClick={withdraw}>Withdraw it</button></p>
      )}
      {!pending && last && (
        <p className={last.status === "rejected" ? "warnbox" : "okbox"}>
          {last.status === "applied" ? `Your last change was applied directly${last.decided_at ? ` on ${stamp(last.decided_at)}` : ""}.`
            : `Your last request was ${last.status === "changed" ? "approved with changes" : last.status} by HR${last.decided_at ? ` on ${stamp(last.decided_at)}` : ""}.`}
          {last.decision_note ? ` Note: “${last.decision_note}”` : ""}
        </p>
      )}
      <ProfileForm v={v} setV={setV} />
      <p className="muted small">{unsaved.length ? `Changing: ${unsaved.map((k) => LABELS[k]).join(", ")}.` : isHr ? "Change at least one field to save." : "Change at least one field to send a request."} Signed in as {me.name}.</p>
      {msg && <p className={msg.ok ? "okbox" : "error"}>{msg.text}</p>}
      <div className="row right">
        <button onClick={onClose}>Close</button>
        <button className="primary" disabled={busy || !unsaved.length} onClick={send}>{busy ? (isHr ? "Saving…" : "Sending…") : isHr ? "Save changes" : "Send to HR for approval"}</button>
      </div>
    </Modal>
  );
}

// ---------------------------------------------------------------- HR approvals

function Value({ k, v }: { k: keyof ProfileFields; v?: string }) {
  if (k === "photo") return v ? <img className="avatar-img" src={v} alt="" width={44} height={44} /> : <span className="muted">Initials</span>;
  return v ? <>{v}</> : <span className="muted">Not set</span>;
}

export function ProfileRequests({ onChange }: { onChange: () => void }) {
  const [tab, setTab] = useState<"pending" | "decided">("pending");
  const list = useLoad<ProfileReq[]>(`/hr/profile-requests?status=${tab}`);
  const [editing, setEditing] = useState<{ id: number; v: ProfileFields } | null>(null);
  const [rejecting, setRejecting] = useState<{ id: number; note: string } | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const decide = async (r: ProfileReq, action: string, extra: object = {}) => {
    try {
      await api.post(`/hr/profile-requests/${r.id}/decision`, { action, ...extra });
      setMsg({ ok: true, text: `${r.person?.name}: ${action === "approve" ? "approved" : action === "change" ? "changed and approved" : "rejected"}. The change is logged.` });
      setEditing(null); setRejecting(null); list.reload(); onChange();
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  };
  return (
    <>
      <PageHead title="Profile requests" sub="Employees ask to change their name, job title, location, work phone or photo. Nothing changes until you decide." />
      <div className="seg modeseg">
        <button className={tab === "pending" ? "on" : ""} onClick={() => setTab("pending")}>Waiting</button>
        <button className={tab === "decided" ? "on" : ""} onClick={() => setTab("decided")}>Decided</button>
      </div>
      {msg && <p className={msg.ok ? "okbox" : "error"}>{msg.text}</p>}
      {list.data?.length === 0 && <section className="card"><p className="muted">{tab === "pending" ? "No requests waiting. You're all caught up." : "No decided requests yet."}</p></section>}
      {list.data?.map((r) => {
        const keys = ORDER.filter((k) => k in r.requested);
        return (
          <section key={r.id} className="card preq">
            <div className="row preqhead">
              <Avatar name={r.person!.name} photo={r.person!.photo} size={40} />
              <div className="grow"><b>{r.person!.name}</b><div className="muted small">{r.person!.title} · {r.person!.department} · sent {stamp(r.created_at)}</div></div>
              {r.status !== "pending" && <span className={`chip ${r.status === "rejected" || r.status === "withdrawn" ? "grey" : "ok"}`}>
                {r.status === "changed" ? "Approved with changes" : r.status === "applied" ? "Applied directly" : r.status[0].toUpperCase() + r.status.slice(1)}{r.decided_by ? ` by ${r.decided_by}` : ""}</span>}
            </div>
            <table className="preqtable">
              <thead><tr><th>Field</th><th>{r.status === "pending" ? "Current" : "Before"}</th><th>Requested</th>{r.applied && r.status === "changed" && <th>Applied</th>}</tr></thead>
              <tbody>
                {keys.map((k) => (
                  <tr key={k}><td>{LABELS[k]}</td><td><Value k={k} v={r.status === "pending" ? r.current?.[k] : r.previous[k]} /></td>
                    <td><b><Value k={k} v={r.requested[k]} /></b></td>
                    {r.applied && r.status === "changed" && <td><Value k={k} v={r.applied[k]} /></td>}</tr>
                ))}
              </tbody>
            </table>
            {r.decision_note && <p className="small">Note to employee: “{r.decision_note}”</p>}
            {r.status === "pending" && editing?.id !== r.id && rejecting?.id !== r.id && (
              <div className="row right">
                <button className="danger" onClick={() => setRejecting({ id: r.id, note: "" })}>Reject…</button>
                <button onClick={() => setEditing({ id: r.id, v: { ...r.current!, ...r.requested } as ProfileFields })}>Change…</button>
                <button className="primary" onClick={() => decide(r, "approve")}>Approve</button>
              </div>
            )}
            {editing?.id === r.id && (
              <div className="confirmbox">
                <p className="small">Edit the values to apply, then approve. The employee sees what you applied.</p>
                <ProfileForm v={editing.v} setV={(v) => setEditing({ id: r.id, v })} />
                <div className="row right">
                  <button onClick={() => setEditing(null)}>Cancel</button>
                  <button className="primary" onClick={() => decide(r, "change", {
                    values: Object.fromEntries(keys.map((k) => [k, editing.v[k]])), note: "HR adjusted your request before approving it." })}>Approve with changes</button>
                </div>
              </div>
            )}
            {rejecting?.id === r.id && (
              <div className="confirmbox">
                <label>Reason for the employee
                  <textarea value={rejecting.note} maxLength={500} placeholder="e.g. Job titles follow the approved job architecture." onChange={(e) => setRejecting({ id: r.id, note: e.target.value })} />
                </label>
                <div className="row right">
                  <button onClick={() => setRejecting(null)}>Cancel</button>
                  <button className="danger solid" disabled={!rejecting.note.trim()} onClick={() => decide(r, "reject", { note: rejecting.note })}>Reject request</button>
                </div>
              </div>
            )}
          </section>
        );
      })}
    </>
  );
}
