// Manager: approve the Jira issues employees linked to their goals, or ask for changes. Each issue shows its read-only effort score.
// Laid out as a tree: employee, then goal type, then goal, then the linked Jira issues.
import { useState } from "react";
import { api } from "./api";
import { ApprovalChip, EffortBar } from "./employee";
import { PageHead, label, useLoad } from "./ui";

type Link = {
  link_id: number; key: string; summary: string; issue_type: string | null; status: string | null; goal_id: number; goal_type: string; goal: string; goal_weight: number;
  contribution_role: string; contribution_note: string; description: string | null; hours: number | null; score: number | null;
  approval_status: string; manager_comment: string | null; auto_linked: boolean; flagged: boolean;
};
type Person = { user_id: number; name: string; title: string | null; pending: number; links: Link[] };
type Data = { pending: number; people: Person[] };

const TYPE_ORDER = ["Customer Success", "Company Goals", "Own Goals", "Future Goals"];

export function JiraApprovals({ onChanged }: { onChanged: () => void }) {
  const data = useLoad<Data>("/manager/jira-links");
  const [filter, setFilter] = useState<"pending" | "all">("pending");
  const [asking, setAsking] = useState<Record<number, string | null>>({});  // link id -> comment being written
  const [open, setOpen] = useState<Set<string>>(new Set());  // opened tree nodes ("p:<user>", "t:<user>:<type>", "g:<goal>"); everything starts closed
  const [busy, setBusy] = useState<number | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const flip = (k: string) => setOpen((s) => { const n = new Set(s); if (n.has(k)) n.delete(k); else n.add(k); return n; });
  const send = async (l: Link, decision: "approved" | "changes_requested", comment?: string) => {
    setBusy(l.link_id); setMsg(null);
    try {
      await api.post(`/manager/jira-links/${l.link_id}/review`, decision === "approved" ? { decision } : { decision, comment });
      setMsg({ ok: true, text: decision === "approved" ? `Approved ${l.key}.` : `Asked for changes on ${l.key}.` });
      setAsking((a) => ({ ...a, [l.link_id]: null }));
      await data.reload(); onChanged();
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    setBusy(null);
  };
  const people = (data.data?.people ?? []).map((p) => ({ ...p, shown: p.links.filter((l) => filter === "all" || l.approval_status === "pending") })).filter((p) => p.shown.length > 0);
  const toggle = (key: string, open: boolean) => ({
    role: "button" as const, tabIndex: 0, "aria-expanded": open, onClick: () => flip(key),
    onKeyDown: (e: React.KeyboardEvent) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); flip(key); } },
  });

  const row = (l: Link) => (
    <div key={l.link_id} className="apv-row">
      <div className="apv-issue">
        <div><code>{l.key}</code> <b>{l.summary}</b></div>
        <div className="muted small">{l.issue_type} · {l.status}{l.auto_linked ? " · linked automatically" : ""}</div>
        {l.description && <div className="small">“{l.description}”</div>}
        {l.contribution_note && <div className="muted small">Employee's note: {l.contribution_note}</div>}
        {l.manager_comment && l.approval_status === "changes_requested" && <div className="small error">You asked: {l.manager_comment}</div>}
      </div>
      <div className="apv-role">{label(l.contribution_role)}</div>
      <div className="apv-emp">{l.score != null ? <EffortBar score={l.score} hours={l.hours} /> : <span className="muted small">—</span>}</div>
      <div className="apv-you muted small">{l.hours != null ? `${l.hours}h logged` : ""}</div>
      <div className="apv-status"><ApprovalChip status={l.approval_status} comment={l.manager_comment} /></div>
      <div className="apv-act">
        {l.flagged ? <span className="muted small">Flagged</span> : <>
          <button className="primary small" disabled={busy === l.link_id} onClick={() => send(l, "approved")}>
            {l.approval_status === "approved" ? "Update" : "Approve"}</button>
          <button className="small" disabled={busy === l.link_id} onClick={() => setAsking({ ...asking, [l.link_id]: asking[l.link_id] == null ? "" : null })}>Request changes</button></>}
      </div>
      {asking[l.link_id] != null && (
        <div className="apv-ask">
          <input className="grow" value={asking[l.link_id] ?? ""} maxLength={500} placeholder="What should the employee change?" autoFocus
            onChange={(e) => setAsking({ ...asking, [l.link_id]: e.target.value })} />
          <button className="primary" disabled={busy === l.link_id || (asking[l.link_id] ?? "").trim().length < 3} onClick={() => send(l, "changes_requested", asking[l.link_id] ?? "")}>Send</button>
          <button onClick={() => setAsking({ ...asking, [l.link_id]: null })}>Cancel</button>
        </div>
      )}
    </div>
  );

  return (
    <>
      <PageHead title="Jira approvals" sub="Approve the Jira issues your team linked to their goals. The effort score shows which issues took the most time. Approved issues show as approved on the employee's dashboards." />
      <section className="card">
        <div className="row">
          <h2>Linked Jira issues <small className="muted">{data.data ? `${data.data.pending} waiting for you` : ""}</small></h2>
          <div className="right row">
            <button className={filter === "pending" ? "primary" : ""} onClick={() => setFilter("pending")}>Pending</button>
            <button className={filter === "all" ? "primary" : ""} onClick={() => setFilter("all")}>All</button>
          </div>
        </div>
        {data.error && <p className="error">{data.error}</p>}
        {msg && <p className={msg.ok ? "okbox" : "error"}>{msg.text}</p>}
        {data.data && people.length === 0 && <p className="muted">{filter === "pending" ? "Nothing is waiting for your approval." : "Your team has not linked any Jira issues yet."}</p>}
        {people.map((p) => {
          const pOpen = open.has(`p:${p.user_id}`);
          const types = [...new Set(p.shown.map((l) => l.goal_type))].sort((a, b) => (TYPE_ORDER.indexOf(a) + 99) % 99 - (TYPE_ORDER.indexOf(b) + 99) % 99);
          return (
            <div key={p.user_id} className="apv-person">
              <div className="apv-head" {...toggle(`p:${p.user_id}`, pOpen)}>
                <span className="goaltoggle" aria-hidden>{pOpen ? "▾" : "▸"}</span>
                <h3>{p.name}</h3>
                <span className="muted small grow">{p.title}</span>
                <span className="chip amberchip">{p.pending} pending</span>
              </div>
              {pOpen && types.map((t) => {
                const tLinks = p.shown.filter((l) => l.goal_type === t);
                const tOpen = open.has(`t:${p.user_id}:${t}`);
                const goalIds = [...new Set(tLinks.map((l) => l.goal_id))];
                return (
                  <div key={t} className="apv-type">
                    <div className="apv-typehead" {...toggle(`t:${p.user_id}:${t}`, tOpen)}>
                      <span className="goaltoggle" aria-hidden>{tOpen ? "▾" : "▸"}</span>
                      <b>{t}</b>
                      <span className="muted small">{tLinks.length} issue{tLinks.length === 1 ? "" : "s"}</span>
                    </div>
                    {tOpen && goalIds.map((gid) => {
                      const gl = tLinks.filter((l) => l.goal_id === gid);
                      const gOpen = open.has(`g:${gid}`);
                      return (
                        <div key={gid} className="apv-goal">
                          <div className="apv-goalhead" {...toggle(`g:${gid}`, gOpen)}>
                            <span className="goaltoggle" aria-hidden>{gOpen ? "▾" : "▸"}</span>
                            <b className="grow">{gl[0].goal}</b>
                            <span className="muted small">{gl[0].goal_weight} weightage · {gl.length} issue{gl.length === 1 ? "" : "s"}</span>
                          </div>
                          {gOpen && <div className="apv-table">
                            <div className="apv-row apv-cols muted small">
                              <div className="apv-issue">Issue</div><div className="apv-role">Role</div><div className="apv-emp">Effort</div>
                              <div className="apv-you">Time</div><div className="apv-status">Status</div><div className="apv-act" />
                            </div>
                            {gl.map(row)}
                          </div>}
                        </div>
                      );
                    })}
                  </div>
                );
              })}
            </div>
          );
        })}
      </section>
    </>
  );
}
