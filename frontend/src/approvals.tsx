// Manager: approve the Jira issues employees linked to their goals, and keep or re-rate each weightage.
// Laid out as a tree: employee, then goal type, then goal, then the linked Jira issues.
import { useState } from "react";
import { api } from "./api";
import { ApprovalChip } from "./employee";
import { PageHead, label, useLoad } from "./ui";

type Link = {
  link_id: number; key: string; summary: string; issue_type: string | null; status: string | null; goal_id: number; goal_type: string; goal: string; goal_weight: number;
  contribution_role: string; contribution_note: string; description: string | null; weightage: number | null; employee_weightage: number | null;
  approval_status: string; manager_comment: string | null; auto_linked: boolean; flagged: boolean;
};
type Person = { user_id: number; name: string; title: string | null; pending: number; used: number; limit: number; links: Link[] };
type Data = { pending: number; people: Person[] };

const TYPE_ORDER = ["Customer Success", "Company Goals", "Own Goals", "Future Goals"];

export function JiraApprovals({ onChanged }: { onChanged: () => void }) {
  const data = useLoad<Data>("/manager/jira-links");
  const [filter, setFilter] = useState<"pending" | "all">("pending");
  const [w, setW] = useState<Record<number, string>>({});
  const [asking, setAsking] = useState<Record<number, string | null>>({});  // link id -> comment being written
  const [open, setOpen] = useState<Set<string>>(new Set());  // opened tree nodes ("p:<user>", "t:<user>:<type>", "g:<goal>"); everything starts closed
  const [busy, setBusy] = useState<number | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const flip = (k: string) => setOpen((s) => { const n = new Set(s); if (n.has(k)) n.delete(k); else n.add(k); return n; });
  const empW = (l: Link) => l.employee_weightage ?? l.weightage;  // what the employee proposed
  const weightOf = (l: Link) => w[l.link_id] ?? String(l.weightage ?? l.employee_weightage ?? 10);
  const send = async (l: Link, decision: "approved" | "changes_requested", comment?: string) => {
    setBusy(l.link_id); setMsg(null);
    try {
      await api.post(`/manager/jira-links/${l.link_id}/review`, decision === "approved" ? { decision, weightage: Number(weightOf(l)) } : { decision, comment });
      setMsg({ ok: true, text: decision === "approved" ? `Approved ${l.key} at ${weightOf(l)}%.` : `Asked for changes on ${l.key}.` });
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
      <div className="apv-emp">{empW(l) != null ? <b>{empW(l)}%</b> : <span className="muted small">Not set</span>}</div>
      <div className="apv-you nowrap">
        <input type="number" min={1} max={100} value={weightOf(l)} disabled={l.flagged} aria-label={`Your weightage for ${l.key}`}
          onChange={(e) => setW({ ...w, [l.link_id]: e.target.value })} /> %
      </div>
      <div className="apv-status"><ApprovalChip status={l.approval_status} comment={l.manager_comment} /></div>
      <div className="apv-act">
        {l.flagged ? <span className="muted small">Flagged</span> : <>
          <button className="primary small" disabled={busy === l.link_id || !(Number(weightOf(l)) >= 1)} onClick={() => send(l, "approved")}>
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
      <PageHead title="Jira approvals" sub="Approve the Jira issues your team linked to their goals. Keep each weightage or set a new one; approved values show on the employee's dashboards." />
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
                <span className="muted small">weightage used <b>{p.used}%</b> of {p.limit}%</span>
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
                              <div className="apv-issue">Issue</div><div className="apv-role">Role</div><div className="apv-emp">Employee's weightage</div>
                              <div className="apv-you">Your weightage</div><div className="apv-status">Status</div><div className="apv-act" />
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
