import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api, ApiError, type Cycle, type CycleOptions, type Goal, type JiraResult, type Me, type ProfileReq, type Reviewee } from "./api";
import { fmtValue, weightedProgress } from "./charts";
import { ExecDashboard } from "./exec";
import { HrDocuments, Modal, OrgChart, TeamProgress } from "./hr";
import { LearningGuide } from "./learning";
import { JiraApprovals } from "./approvals";
import { GoalPlan } from "./goalplan";
import { ProfileCard, ProfileRequests } from "./profile";
import { Reminders } from "./reminders";
import { EmployeeHome, History, JiraEvidence, Meter, SelfAppraisal, TYPE_KEY, typeColor, type Jira, type Nav } from "./employee";
import { Logo, PageHead, label, stamp, useLoad } from "./ui";

// Every role is also an employee with its own goals, evidence and appraisal; `extra` is what the role adds.
const DEMO_USERS = [
  { username: "amit.demo", name: "Amit Demo", dept: "Development · Software Engineer", extra: null, initials: "AM", color: "#0a7a87" },
  { username: "harpreet.demo", name: "Harpreet Demo", dept: "Development · QA Engineer", extra: null, initials: "HA", color: "#6a4ce2" },
  { username: "anshul.demo", name: "Anshul Demo", dept: "Development · Engineering Manager", extra: "Review my team and approve their Jira links", initials: "AN", color: "#2370cd" },
  { username: "prerna.demo", name: "Prerna Demo", dept: "HR · Head of People", extra: "Track the cycle and the organisation", initials: "PR", color: "#c76a12" },
  { username: "kaval.demo", name: "Kaval Demo", dept: "Leadership · Chief Financial Officer", extra: "Company overview", initials: "KA", color: "#6a4ce2" },
];

function Login({ onSignedIn }: { onSignedIn: () => void }) {
  const [error, setError] = useState<string | null>(null);
  const [pick, setPick] = useState(DEMO_USERS[0].username);
  const [busy, setBusy] = useState(false);
  const chosen = DEMO_USERS.find((u) => u.username === pick)!;
  const signIn = async () => {
    setBusy(true);
    try {
      await api.post("/auth/demo-login", { username: pick });
      onSignedIn();
    } catch (e) {
      setError(e instanceof ApiError && e.status === 404 ? (e.message === "Unknown demo user" ? `${chosen.name} does not exist in this database yet. Pick another person, or ask whoever manages the data to run the organisation update.` : "Demo sign-in is off (DEMO_MODE=false).") : (e as Error).message);
    }
    setBusy(false);
  };
  return (
    <div className="login">
      <section className="hero">
        <div className="herobody">
        <p className="fgroup">For employees and managers</p>
        <ul className="features">
          <li><span>⛓</span><div><b>Connect</b>Link Jira work to your goals.</div></li>
          <li><span>➚</span><div><b>Stay on track</b>AI tips, daily and weekly status, and reminders keep your goals moving.</div></li>
          <li><span>✎</span><div><b>Prepare</b>Get an AI draft of your appraisal, linked to your evidence.</div></li>
          <li><span>✓</span><div><b>Review</b>Managers review the evidence. People decide, not the AI.</div></li>
        </ul>
        <p className="fgroup">For HR and leaders</p>
        <ul className="features">
          <li><span>▦</span><div><b>Track the cycle</b>HR tracks progress team by team and opens a record only when needed. Every view is logged.</div></li>
          <li><span>▣</span><div><b>See the big picture</b>Leaders see company-wide progress and goal health. No one is ranked.</div></li>
          <li><span>⚖</span><div><b>Fair and transparent</b>Claims show their evidence or are marked unverified. Every change is logged.</div></li>
        </ul>
        </div>
        <p className="foot">Hackathon demo · sample data only</p>
      </section>
      <section className="signin">
        <div className="signwrap">
        <header className="brandhead">
          <Logo variant="horizontal" size={56} />
          <div>
            <h2>Performance &amp; Appraisal Copilot</h2>
            <p>Link your work to your goals each week. When the cycle closes, your appraisal is almost ready.</p>
          </div>
        </header>
        <div className="card signcard">
          <div className="signtop"><h1>Sign in</h1><span className="synthetic">Synthetic demo data</span></div>
          <p className="muted">Choose a role to try.</p>
          <div className="tiles">
            {DEMO_USERS.map((u) => (
              <button key={u.username} className={`tile ${pick === u.username ? "on" : ""}`} onClick={() => setPick(u.username)} onDoubleClick={signIn}>
                <span className="avatar" style={{ background: u.color }}>{u.initials}</span>
                <span className="tilebody">
                  <b>{u.name}</b>
                  <span className="dept">{u.dept}</span>
                  <span className="access"><i>✓</i>My goals and appraisal</span>
                  {u.extra && <span className="access plus"><i>+</i>{u.extra}</span>}
                </span>
                {pick === u.username && <span className="tick">✓</span>}
              </button>
            ))}
          </div>
          <p className="warnbox"><b>Demo mode:</b> no password needed. It is off outside the demo.</p>
          {error && <p className="error">{error}</p>}
          <button className="primary big" onClick={signIn} disabled={busy}>{busy ? "Signing in…" : `Continue as ${chosen.name}`}</button>
          <p className="note center">You only see what your role allows.</p>
        </div>
        </div>
      </section>
    </div>
  );
}

function Splash() {
  return <div className="splash"><Logo variant="icon" size={84} /><span>Loading BeOnTrack…</span></div>;
}

/** A manager's view of one report's goals: progress against target, and agreeing or changing a target. */
function ReportGoals({ userId, onClose, onChanged }: { userId: number; onClose: () => void; onChanged?: () => void }) {
  const data = useLoad<{ user_id: number; name: string; goals: Goal[]; appraisal_submitted?: boolean }>(`/manager/reports/${userId}/goals`, [userId]);
  const [editing, setEditing] = useState<{ id: number; title: string; current: number; weight: string; reason: string; draft: boolean } | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const save = async () => {
    if (!editing) return;
    try {
      const r = await api.put<Goal & { note: string | null }>(`/goals/${editing.id}/weightage`, { weight: Number(editing.weight), reason: editing.reason.trim() });
      setMsg({ ok: true, text: editing.draft ? (r.note ?? "Sent back to the employee.") : `Weightage of ${editing.title} changed from ${editing.current} to ${editing.weight}. The employee sees it on My goals.${r.note ? ` ${r.note}` : ""}` });
      setEditing(null); data.reload(); onChanged?.();
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  };
  // Deleting a goal needs the employee's approval (and the manager's, when the employee asks). Nothing is removed until the other side agrees.
  const [del, setDel] = useState<{ id: number; title: string; mode: "reject" | "decline" | "decline_change"; text: string } | null>(null);
  const delCall = async (path: string, body: unknown, done: string) => {
    try { const r = await api.post<{ deleted?: number }>(path, body); setMsg({ ok: true, text: done }); setDel(null); data.reload(); onChanged?.(); return r; }
    catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  };
  const deleteControls = (g: Goal) => {
    const r = g.delete_request;
    if (g.change_request) return <>
      <button className="primary" onClick={() => delCall(`/goals/${g.id}/change-decision`, { approve: true }, `Approved the change to “${g.title}”.`)}>Approve change</button>{" "}
      <button onClick={() => setDel({ id: g.id, title: g.title, mode: "decline_change", text: "" })}>Decline…</button></>;
    if (r?.by === "employee") return <>
      <button className="danger solid" onClick={() => delCall(`/goals/${g.id}/delete-decision`, { approve: true }, `Deleted “${g.title}”.`)}>Approve deletion</button>{" "}
      <button onClick={() => setDel({ id: g.id, title: g.title, mode: "decline", text: "" })}>Decline…</button></>;
    // Managers cannot delete goals. A proposed goal can be rejected, with a reason the employee sees; the employee then deletes it or proposes a new one.
    if (g.status === "draft" || g.status === "pending_approval") return <button className="danger" disabled={editing?.id === g.id} onClick={() => setDel({ id: g.id, title: g.title, mode: "reject", text: "" })}>Reject</button>;
    return null;
  };
  const agree = async (g: Goal) => {
    try {
      const r = await api.post<Goal & { note: string | null }>(`/goals/${g.id}/agree`);
      setMsg({ ok: true, text: `Agreed: ${g.title}. It now counts toward progress.${r.note ? ` ${r.note}` : ""}` }); data.reload(); onChanged?.();
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  };
  if (!data.data) return null;
  const overall = weightedProgress(data.data.goals);
  const empFirst = data.data.name.split(" ")[0];
  return (
    <section className="card">
      <h2>{data.data.name}: goals and targets <small>{overall != null ? `${overall}% overall progress · ` : ""}progress is not a rating</small>
        <button className="linkbtn small right" onClick={onClose}>Close</button></h2>
      {msg && <p className={msg.ok ? "okbox" : "error"}>{msg.text}</p>}
      <table>
        <thead><tr><th>Goal type</th><th>Goal</th><th>Weightage</th><th>Measure</th><th>Progress</th><th /></tr></thead>
        <tbody>
          {data.data.goals.map((g) => (
            <tr key={g.id} className={g.status === "draft" || g.status === "pending_approval" ? "proposed" : ""}>
              <td title={g.title}><span className={`typechip ${TYPE_KEY[g.category] ?? ""}`}>{g.category}</span><div className="muted small">{g.status === "draft" || g.status === "pending_approval"
                ? (g.awaiting === "employee" ? <b className="newgoal">Back with the employee · you recommended {g.recommended_weight}</b>
                  : <b className="newgoal">{g.manager_reason ? "Resubmitted · waiting for you" : "New · waiting for you"}</b>)
                : g.status === "rejected" ? <b className="newgoal">Rejected</b> : label(g.status)}</div></td>
              <td className="goalcell"><b>{g.title}</b>{g.success_criteria && <div className="muted small">Success criteria: {g.success_criteria}</div>}
                {g.delete_request?.by === "employee" && <div className="delnote">{g.delete_request.by_name} asks to delete this goal: “{g.delete_request.reason}”</div>}
                {g.change_request && <div className="delnote">{empFirst} asks to change this goal: {[g.change_request.weight != null ? `weightage ${g.weight} → ${g.change_request.weight}` : "", g.change_request.title ? `title “${g.change_request.title}”` : "", g.change_request.success_criteria != null ? "description" : ""].filter(Boolean).join(", ")} · “{g.change_request.reason}”</div>}
                {g.status === "rejected" && <div className="delnote">Rejected: “{g.manager_reason}”. {empFirst} can delete it or propose a new goal.</div>}
                {!g.delete_request && g.delete_declined && <div className="small muted">Deletion declined: “{g.delete_declined}”</div>}</td>
              <td>{g.weight} weightage</td>
              <td className="small">{g.metric ? <>{g.metric.label}<div className="muted">{fmtValue(g.metric.start, g.metric.unit)} → {fmtValue(g.metric.target, g.metric.unit)}</div></> : <span className="muted">Not set</span>}</td>
              <td><Meter m={g.metric} color={typeColor(g.category)} /></td>
              <td className="nowrap">
                {(g.status === "draft" || g.status === "pending_approval") && <button className="primary" disabled={editing?.id === g.id || g.awaiting === "employee" || !!g.delete_request || !!g.change_request}
                  title={g.awaiting === "employee" ? "Waiting for the employee to review your recommendation and resubmit" : editing?.id === g.id ? "Finish or cancel Modify first" : undefined} onClick={() => agree(g)}>Agree</button>}{" "}
                {g.status !== "rejected" && !data.data?.appraisal_submitted && <button onClick={() => setEditing({ id: g.id, title: g.title, current: g.weight, weight: "", reason: "", draft: g.status === "draft" || g.status === "pending_approval" })}>Modify</button>}{" "}{deleteControls(g)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {del && (
        <div className="confirmbox">
          <p className="small"><b>{del.mode === "reject" ? `Reject “${del.title}”.` : del.mode === "decline_change" ? `Decline the change to “${del.title}”.` : `Decline deleting “${del.title}”.`}</b>{" "}
            {del.mode === "reject" ? `${empFirst} sees your reason and can delete the goal or propose a new one.` : "They will see your comment."}</p>
          <label className="grow">{del.mode === "reject" ? "Reason (required)" : "Comment (required)"}<input value={del.text} maxLength={300} autoFocus
            placeholder={del.mode === "reject" ? "Why is this goal being rejected?" : "Why is it staying?"} onChange={(e) => setDel({ ...del, text: e.target.value })} /></label>
          <div className="row right">
            <button onClick={() => setDel(null)}>Cancel</button>
            <button className="primary" disabled={del.text.trim().length < 3}
              onClick={() => del.mode === "reject" ? delCall(`/goals/${del.id}/reject`, { reason: del.text.trim() }, "Rejected. The employee sees your reason.")
                : delCall(del.mode === "decline_change" ? `/goals/${del.id}/change-decision` : `/goals/${del.id}/delete-decision`, { approve: false, comment: del.text.trim() }, "Declined. The employee sees your comment.")}>
              {del.mode === "reject" ? "Reject" : "Decline"}</button>
          </div>
        </div>
      )}
      {editing && (
        <div className="confirmbox">
          <p className="small"><b>{editing.draft ? "Recommend a weightage for" : "Modify the weightage of"} “{editing.title}”.</b> It is {editing.current} now. {editing.draft
              ? "The goal goes back to the employee, who reviews your recommendation and resubmits it. You can agree it after that."
              : "The employee sees the new value on My goals; your reason is logged."}</p>
          {(() => {
            const limit = data.data.goals[0]?.weightage_limit ?? 80;
            const others = data.data.goals.filter((x) => x.id !== editing.id && x.status !== "closed" && x.status !== "rejected").reduce((n, x) => n + x.weight, 0);
            const room = Math.max(limit - others, 0);
            const over = Number(editing.weight) > editing.current && Number(editing.weight) > room;
            return <p className={`small ${over ? "error" : "muted"}`}>{over
              ? `At most ${limit} in total across all goal types: this person's other goals use ${others}, so at most ${room} is left for this goal.`
              : `Total across all goal types is capped at ${limit}. Their other goals use ${others}, so up to ${room} fits here.`}</p>;
          })()}
          <div className="progressform">
            <label>New weightage
              <select value={editing.weight} style={{ width: 140 }} autoFocus onChange={(e) => setEditing({ ...editing, weight: e.target.value })}>
                <option value="">Choose…</option>
                {Array.from({ length: 16 }, (_, i) => (i + 1) * 5).filter((n) => n !== editing.current && (n < editing.current || n <= Math.max(((data.data?.goals ?? [])[0]?.weightage_limit ?? 80) - (data.data?.goals ?? []).filter((x) => x.id !== editing.id && x.status !== "closed" && x.status !== "rejected").reduce((a, x) => a + x.weight, 0), 0))).map((n) => <option key={n} value={n}>{n}</option>)}
              </select></label>
            <label className="grow">Reason (required)<input value={editing.reason} maxLength={300} placeholder="Why is the weightage changing?"
              onChange={(e) => setEditing({ ...editing, reason: e.target.value })} /></label>
          </div>
          <div className="row right">
            <button onClick={() => setEditing(null)}>Cancel</button>
            <button className="primary" disabled={editing.reason.trim().length < 3 || editing.weight === "" || Number(editing.weight) === editing.current || Number(editing.weight) < 0 || Number(editing.weight) > 100
              || (Number(editing.weight) > editing.current && Number(editing.weight) > Math.max((data.data.goals[0]?.weightage_limit ?? 80) - data.data.goals.filter((x) => x.id !== editing.id && x.status !== "closed" && x.status !== "rejected").reduce((n, x) => n + x.weight, 0), 0))}
              onClick={save}>{editing.draft ? "Send to employee" : "Save"}</button>
          </div>
        </div>
      )}
    </section>
  );
}

function ManagerReview({ focusAppraisal, onChanged }: { focusAppraisal?: number; onChanged?: () => void }) {
  const reviewees = useLoad<Reviewee[]>("/manager/reviewees");
  const [goalsFor, setGoalsFor] = useState<number | null>(null);
  const [rating, setRating] = useState<Reviewee | null>(null);  // the person being rated
  return (
    <>
      <PageHead title="Team reviews" sub="Assigned reviewees only · agree, change or reject your team's goals" />
      <div>
        <section className="card">
          <h2>Reviewees <small>Assigned only · no ranking</small></h2>
          {reviewees.data?.map((r) => (
            <div key={r.user_id} className="revrow">
              <span className="revname">{r.name}</span>
              <span>{(r.goals_to_agree ?? 0) > 0 && <span className="chip amberchip" title="Goals this person proposed that wait for you to agree">{r.goals_to_agree} new goal{r.goals_to_agree === 1 ? "" : "s"} to agree</span>}
                {(r.change_requests ?? 0) > 0 && <span className="chip amberchip" title="The employee asked to change an agreed goal; you approve or decline">{r.change_requests} change request{r.change_requests === 1 ? "" : "s"}</span>}
                {(r.delete_requests ?? 0) > 0 && <span className="chip bad" title="The employee asked to delete a goal; you approve or decline">{r.delete_requests} deletion request{r.delete_requests === 1 ? "" : "s"}</span>}
                {!(r.goals_to_agree ?? 0) && !(r.delete_requests ?? 0) && (r.goals_with_employee ?? 0) > 0 && <span className="chip grey" title="You sent these back with a recommendation; they come back when the employee resubmits">{r.goals_with_employee} back with employee</span>}</span>
              <span className="revstage">
                {r.approved
                  ? <span className="chip ok" title="Submitted, and you decided every goal and Jira approval">{r.rating ? `Approved · Rated ${r.rating}` : "Approved"}</span>
                  : <span className="chip info">{label(r.stage)}</span>}
              </span>
              {r.approved && r.appraisal_id ? <button className="revrate" onClick={() => setRating(r)}>{r.rating ? "Change rating" : "Rating"}</button> : <span />}
              <button className={goalsFor === r.user_id ? "on" : ""} onClick={() => setGoalsFor(r.user_id)}>Goals{(r.goals_to_agree ?? 0) > 0 && <span className="navbadge inline">{r.goals_to_agree}</span>}</button>
            </div>
          ))}
        </section>
      </div>
      {rating && <RatingDialog r={rating} onClose={() => setRating(null)} onSaved={() => { setRating(null); reviewees.reload(); onChanged?.(); }} />}
      {goalsFor && <ReportGoals key={goalsFor} userId={goalsFor} onChanged={() => { reviewees.reload(); onChanged?.(); }} onClose={() => setGoalsFor(null)} />}
    </>
  );
}

/** The manager enters a rating by hand: 0.5 to 5 in steps of 0.5, where 0.5 is super excellent. The AI never rates. */
function RatingDialog({ r, onClose, onSaved }: { r: Reviewee; onClose: () => void; onSaved: () => void }) {
  const [value, setValue] = useState(r.rating ?? "");
  const [feedback, setFeedback] = useState(r.feedback ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const steps = Array.from({ length: 10 }, (_, i) => (i + 1) / 2);
  const save = async () => {
    setBusy(true); setError(null);
    try { await api.post(`/reviews/${r.appraisal_id}/rating`, { rating: Number(value), feedback }); onSaved(); } catch (e) { setError((e as Error).message); }
    setBusy(false);
  };
  return (
    <Modal title={`Rating · ${r.name}`} onClose={onClose}>
      <p className="muted small">Enter a rating from 0.5 to 5 in steps of 0.5. <b>0.5 is super excellent</b>, the best; a higher number is lower. You enter it; the AI never rates.</p>
      <label>Rating
        <select value={value} onChange={(e) => setValue(e.target.value)} style={{ width: 220 }} autoFocus>
          <option value="">Choose…</option>
          {steps.map((n) => <option key={n} value={String(n)}>{n}{n === 0.5 ? " · Super excellent" : ""}</option>)}
        </select></label>
      <label style={{ display: "block", marginTop: 12 }}>Feedback / details <span className="muted small">(optional)</span>
        <textarea value={feedback} onChange={(e) => setFeedback(e.target.value)} rows={4} maxLength={4000} style={{ width: "100%" }}
          placeholder="Add anything you want to say about the rating, for example what went well or what to improve." /></label>
      {error && <p className="error">{error}</p>}
      <div className="row" style={{ marginTop: 12 }}>
        <button className="primary" onClick={save} disabled={busy || value === ""}>{busy ? "Saving…" : "Save rating"}</button>
        <button onClick={onClose} disabled={busy}>Cancel</button>
      </div>
    </Modal>
  );
}

const SOURCE_TEXT = { self: "your own choice", everyone: "chosen by HR for everyone", default: "the open quarter" };

/**
 * HR's cycle switch: Quarterly (this year's quarters) or Yearly (this year and the two before).
 * Apply to self changes only this HR person's view; Apply to all asks for confirmation, then switches every login.
 */
function CycleSwitch({ onApplied }: { onApplied: () => void }) {
  const o = useLoad<CycleOptions>("/hr/cycle-options");
  const [kind, setKind] = useState<"QUARTERLY" | "ANNUAL" | null>(null);
  const [picked, setPicked] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (o.error) return <section className="card"><p className="error">{o.error}</p></section>;
  if (!o.data) return null;
  const cur = o.data.current;
  const k = kind ?? cur.type;
  const list = k === "QUARTERLY" ? o.data.quarterly : o.data.yearly;
  const code = list.some((x) => x.code === picked) ? picked! : (list.find((x) => x.code === cur.code) ?? list.find((x) => x.is_open) ?? list[0])?.code;
  const chosen = list.find((x) => x.code === code);
  const everyoneLabel = cur.everyone?.label ?? cur.default_code.replace("-", " ");
  const apply = async (scope: "self" | "all") => {
    if (!chosen) return;
    setBusy(true);
    setError(null);
    try {
      await api.post("/hr/cycle/apply", { code: chosen.code, scope });
      setConfirm(false);
      onApplied();
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  };
  return (
    <section className="card cycleswitch">
      <h2>Appraisal cycle <small>Choose the cycle the app shows</small></h2>
      <div className="cs-row">
        <div className="seg" role="group" aria-label="Cycle type">
          <button className={k === "QUARTERLY" ? "on" : ""} onClick={() => { setKind("QUARTERLY"); setPicked(null); }}>Quarterly</button>
          <button className={k === "ANNUAL" ? "on" : ""} onClick={() => { setKind("ANNUAL"); setPicked(null); }}>Yearly</button>
        </div>
        <div className="seg" role="group" aria-label={k === "QUARTERLY" ? "Quarter" : "Year"}>
          {list.map((x) => (
            <button key={x.code} className={x.code === code ? "on" : ""} onClick={() => setPicked(x.code)}
              title={`${x.start} to ${x.end} · ${x.is_open ? "open" : "closed"}`}>{x.label}</button>
          ))}
        </div>
        <div className="cs-actions">
          <button disabled={busy || !chosen || (chosen.code === cur.code)} onClick={() => apply("self")}>Apply to self</button>
          <button className="primary" disabled={busy || !chosen} onClick={() => setConfirm(true)}>Apply to all</button>
        </div>
      </div>
      {chosen && !chosen.is_open && <p className="note">{chosen.label} is closed: it can be viewed, but goals, evidence and self-appraisals can no longer be changed.</p>}
      <p className="note">
        You see <b>{cur.label}</b> ({SOURCE_TEXT[cur.source]}{cur.source !== "default" && cur.set_at ? `, ${stamp(cur.set_at)}` : ""}).
        {" "}Everyone else sees <b>{everyoneLabel}</b>{cur.everyone ? ` (set by ${cur.everyone.set_by}, ${stamp(cur.everyone.set_at)})` : " (the open quarter)"}.
      </p>
      {error && !confirm && <p className="error">{error}</p>}
      {/* Portal: the card's entrance animation leaves a transform, which would trap a fixed popup inside the card */}
      {confirm && chosen && createPortal(
        <Modal title={`Apply ${chosen.label} to everyone?`} onClose={() => setConfirm(false)}>
          <p>Are you sure you want to make this change? Every login (employees, managers, HR and executives) will switch to <b>{chosen.label}</b>:
            goals, Jira evidence, self-appraisals, team reviews, reminders and dashboards.</p>
          {!chosen.is_open && <p className="warnbox">{chosen.label} is closed, so goals, evidence and self-appraisals become read-only for everyone until HR switches back to an open cycle.</p>}
          <p className="muted small">Anyone who chose their own cycle with Apply to self is switched too. The change is logged.</p>
          {error && <p className="error">{error}</p>}
          <div className="row right">
            <button onClick={() => setConfirm(false)}>Cancel</button>
            <button className="primary" disabled={busy} onClick={() => apply("all")}>{busy ? "Applying…" : "Yes, apply to all"}</button>
          </div>
        </Modal>, document.body,
      )}
    </section>
  );
}

/** Shown above every page when the app is not on the open quarter, so nobody mistakes a past cycle for the current one. */
function CycleBanner({ cycle, isHr, go }: { cycle: Cycle; isHr: boolean; go: Nav }) {
  if (cycle.source === "default" && cycle.is_open) return null;
  const who = cycle.source === "self" ? "your own choice" : cycle.source === "everyone" ? `set for everyone by ${cycle.set_by ?? "HR"}` : "the open quarter";
  return (
    <div className={`cyclebanner ${cycle.is_open ? "" : "closed"}`} role="status">
      <span>Showing <b>{cycle.label}</b> ({who}).{!cycle.is_open && " This cycle is closed: you can view it, but goals, evidence and self-appraisals can't be changed."}</span>
      {isHr && <button className="linkbtn" onClick={() => go("hr")}>Change cycle</button>}
    </div>
  );
}

function HRDashboard({ onCycleChange }: { onCycleChange: () => void }) {
  const d = useLoad<{ cycle: string; is_open: boolean; window_close: string; totals: Record<string, number>; teams: { id: number; team: string; people: number; hidden: boolean; submitted?: number; reviewed?: number }[]; note: string }>("/hr/cycle-dashboard");
  const [team, setTeam] = useState<number | null>(null);
  useEffect(() => { if (team != null) setTimeout(() => document.getElementById("team-progress")?.scrollIntoView({ behavior: "smooth", block: "start" }), 50); }, [team]);
  if (d.error) return <p className="error">{d.error}</p>;
  if (!d.data) return null;
  const t = d.data.totals;
  const stages: [string, number][] = [["In cycle", t.people], ["Self-appraisals submitted", t.submitted], ["Manager reviews done", t.reviewed]];
  return (
    <>
      <PageHead title={`${d.data.cycle.replace("-", " ")} appraisal cycle`} sub={`Window ${d.data.is_open ? "closes" : "closed"} ${d.data.window_close} · workflow counts only`} />
      <CycleSwitch onApplied={onCycleChange} />
      <section className="card">
        <div className="stages three">
          {stages.map(([name, n]) => (
            <div key={name} className="stage"><b>{n}</b><span>{name}</span><span className="muted small">{Math.round((100 * n) / (t.people || 1))}% of {t.people}</span></div>
          ))}
        </div>
        <p className="muted">{d.data.note}</p>
        <table>
          <thead><tr><th>Team</th><th>People</th><th>Self-appraisals submitted</th><th>Manager reviews done</th></tr></thead>
          <tbody>
            {d.data.teams.map((row) => (
              <tr key={row.team} className={`teamrow ${team === row.id ? "on" : ""}`} onClick={() => setTeam(team === row.id ? null : row.id)}
                tabIndex={0} onKeyDown={(e) => e.key === "Enter" && setTeam(team === row.id ? null : row.id)} title={`Show ${row.team}'s progress`}>
                <td><b className="teamlink">{row.team}</b> <span className="muted small">{team === row.id ? "▾" : "▸"}</span></td>
                <td>{row.people}</td>
                {row.hidden ? <td colSpan={2} className="muted">Hidden: fewer than 5 people</td> : <><td>{row.submitted}</td><td>{row.reviewed}</td></>}</tr>
            ))}
          </tbody>
        </table>
      </section>
      {team != null && <TeamProgress departmentId={team} onClose={() => setTeam(null)} />}
    </>
  );
}

/** One Jira candidate list shared by Home and the Jira evidence screen. Reading Jira happens only on a user action or screen open. */
function useJira(): Jira {
  const [data, setData] = useState<JiraResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const seq = useRef(0);  // only the newest refresh may set the list; a slow older answer must not overwrite a newer one
  const refresh = async (jql?: string) => {
    const mine = ++seq.current;
    setBusy(true);
    try { const r = await api.post<JiraResult>("/jira/issues/search", jql ? { jql } : undefined); if (mine === seq.current) { setData(r); setError(null); } }
    catch (e) { if (mine === seq.current) setError((e as Error).message); }
    if (mine === seq.current) setBusy(false);
  };
  // Forget everything: used when a different person signs in, so they never see the previous person's issues, even for a moment.
  const reset = () => { seq.current++; setData(null); setBusy(false); setError(null); };
  const loaded = useRef(false);
  loaded.current = data !== null;
  const latest = useRef(refresh);
  latest.current = refresh;
  useEffect(() => {
    const h = () => { if (loaded.current) latest.current(); };
    window.addEventListener("bot:changed", h);
    return () => window.removeEventListener("bot:changed", h);
  }, []);
  return { data, busy, error, refresh, reset };
}

const ICONS: Record<string, string> = { plan: "◈", approvals: "☑", learn: "✦", reminders: "✉", home: "◧", goals: "◎", jira: "⛓", appraisal: "✎", history: "☰", review: "◉", hr: "▦", exec: "▣", org: "⧉", docs: "▤", profiles: "✓" };

/** The menu for a person's roles, in display order: [screen id, label]. */
function tabsFor(caps: string[]): [string, string][] {
  return [
    ["home", "Home"], ["goals", "My goals"], ["jira", "Jira evidence"], ["appraisal", "Self-appraisal"],
    ...(caps.includes("manager") ? [["review", "Team reviews"], ["approvals", "Jira approvals"]] as [string, string][] : []),
    ["reminders", "Reminders"],  // the Learning guide is hidden for now (its code stays; add ["learn", "Learning guide"] here to bring it back)
    ...(caps.includes("hr") ? [["hr", "Cycle dashboard"], ["org", "Organisation"], ["profiles", "Profile requests"], ["docs", "HR documents"]] as [string, string][] : []),
    ...(caps.includes("executive") ? [["exec", "Company view"] as [string, string]] : []),
    ...(caps.includes("executive") && !caps.includes("hr") ? [["org", "Organisation"] as [string, string]] : []),  // view only: HR edits it
    ...(caps.includes("hr") ? [["history", "History"] as [string, string]] : []),  // HR only, last in the menu
  ];
}

/** The open screen is kept in the address (#learn, #hr, ...) so a reload stays on it. */
const tabInAddress = () => decodeURIComponent(window.location.hash.replace(/^#\/?/, ""));

/**
 * Each screen change is a browser history entry, so the in-app Back button and the browser's own Back both return to the
 * previous screen. The entry remembers how deep we are inside the app and which screen came before (for the button label).
 */
type NavEntry = { depth: number; from?: string };
const navEntry = (): NavEntry => (window.history.state as NavEntry | null) ?? { depth: 0 };

/** Each role's main page: HR → Cycle dashboard, Executive → Company view, Manager → Team reviews, Employee → Home. */
const roleStart = (caps: string[]) => caps.includes("hr") ? "hr" : caps.includes("executive") ? "exec" : caps.includes("manager") ? "review" : "home";

export default function App() {
  const me = useLoad<Me>("/users/me");
  // HR sees how many profile requests are waiting, as a badge in the sidebar.
  const waiting = useLoad<ProfileReq[]>(me.data?.capabilities.includes("hr") ? "/hr/profile-requests?status=pending" : null, [me.data?.id]);
  const cycle = useLoad<Cycle>("/cycles/current");
  const unread = useLoad<{ unread: number }>(me.data ? "/reminders/unread" : null, [me.data?.id]);
  const jira = useJira();
  useEffect(() => { jira.reset(); }, [me.data?.id]);  // a different person (or nobody) is signed in: start clean
  // Managers see how many linked Jira issues wait for their approval, as a badge in the sidebar.
  // ...and how many goals and appraisals wait for them in Team reviews (re-checked every minute and when the tab regains focus).
  const team = useLoad<Reviewee[]>(me.data?.capabilities.includes("manager") ? "/manager/reviewees" : null, [me.data?.id]);
  const teamWaiting = (team.data ?? []).reduce((n, r) => n + (r.goals_to_agree ?? 0) + (r.delete_requests ?? 0) + (r.change_requests ?? 0) + (r.stage === "submitted" ? 1 : 0), 0);
  // Everyone: how many of my goals the manager changed or sent back, as a badge on My goals.
  // Checks every few seconds whether anything changed for this person; if so every open screen reloads in place (see useLoad).
  const stamp = useRef<string | null>(null);
  useEffect(() => {
    if (!me.data) return;
    stamp.current = null;
    const check = async () => {
      if (document.hidden) return;
      try {
        const { stamp: s } = await api.get<{ stamp: string }>("/updates/stamp");
        if (stamp.current !== null && s !== stamp.current) window.dispatchEvent(new Event("bot:changed"));
        stamp.current = s;
      } catch { /* a missed check is retried on the next tick */ }
    };
    check();
    const id = window.setInterval(check, 4000);
    window.addEventListener("focus", check);
    return () => { window.clearInterval(id); window.removeEventListener("focus", check); };
  }, [me.data?.id]);
  const approvals = useLoad<{ pending: number }>(me.data?.capabilities.includes("manager") ? "/manager/jira-links" : null, [me.data?.id]);
  const [view, setView] = useState<{ tab: string; issue?: string; goal?: number; type?: string; appraisal?: number; n: number }>(
    () => ({ tab: tabInAddress() || "home", n: 0 }));
  const [signedIn, setSignedIn] = useState(0);
  // Collapsible side menu (icons only); the choice is remembered on this computer.
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem("bot.sidebar") === "collapsed");
  const toggleMenu = () => setCollapsed((c) => { localStorage.setItem("bot.sidebar", c ? "open" : "collapsed"); return !c; });
  const caps0 = useRef<string[] | null>(null);
  caps0.current = me.data?.capabilities ?? null;
  useEffect(() => { me.reload(); cycle.reload(); }, [signedIn]);
  // After sign-in or a reload: stay on the screen named in the address if this person may open it. Otherwise each role starts
  // on its main page: HR → Cycle dashboard, Executive → Company view, Manager → Team reviews, Employee → Home.
  // A person with several roles gets the first match in that order.
  useEffect(() => {
    const caps = me.data?.capabilities;
    if (!caps) return;
    const wanted = tabInAddress();
    const tab = tabsFor(caps).some(([id]) => id === wanted) ? wanted : roleStart(caps);
    setView((v) => ({ tab, n: v.n + 1 }));
  }, [me.data?.id]);
  // Keep the address in step with the open screen without adding a history entry (sign-in, start page, first load).
  useEffect(() => {
    if (me.data && (tabInAddress() !== view.tab || !window.history.state)) window.history.replaceState(navEntry(), "", `#${view.tab}`);
  }, [view.tab, me.data?.id]);
  // Back (the in-app button or the browser's): open the screen named in the address we went back to, if this person may.
  useEffect(() => {
    const onBack = () => {
      const caps = caps0.current;
      if (!caps) return;
      const wanted = tabInAddress();
      const tab = tabsFor(caps).some(([id]) => id === wanted) ? wanted : roleStart(caps);
      setView((v) => ({ tab, n: v.n + 1 }));
    };
    window.addEventListener("popstate", onBack);
    return () => window.removeEventListener("popstate", onBack);
  }, []);
  if (!me.data && !me.error) return <Splash />;
  if (!me.data) return <Login onSignedIn={() => setSignedIn((n) => n + 1)} />;

  const go: Nav = (tab, opts) => {
    if (tab !== view.tab) window.history.pushState({ depth: navEntry().depth + 1, from: view.tab } satisfies NavEntry, "", `#${tab}`);
    setView((v) => ({ tab, ...opts, n: v.n + 1 }));
  };
  const caps = me.data.capabilities;
  const tabs = tabsFor(caps);
  // Only a screen this person may open is drawn (a reloaded address could name another role's screen for a moment).
  const shown = tabs.some(([id]) => id === view.tab) ? view.tab : null;
  const entry = navEntry();
  const backTo = entry.depth > 0 ? tabs.find(([id]) => id === entry.from)?.[1] : undefined;
  // After HR switches the cycle: reload it and redraw the page, so every figure comes from the new cycle.
  const cycleChanged = () => { cycle.reload(); setView((v) => ({ ...v, n: v.n + 1 })); };
  const logout = async () => {
    await api.post("/auth/logout");
    window.history.replaceState(null, "", window.location.pathname);  // the next person starts on their own main page
    me.setData(null); me.reload(); setView({ tab: "home", n: 0 });
  };
  return (
    <div className={collapsed ? "app collapsed" : "app"}>
      <aside>
        <Logo variant={collapsed ? "icon" : "sidebar"} size={collapsed ? 40 : undefined} />
        <button className="sidetoggle" onClick={toggleMenu} aria-expanded={!collapsed}
          title={collapsed ? "Expand menu" : "Collapse menu"} aria-label={collapsed ? "Expand menu" : "Collapse menu"}>{collapsed ? "›" : "‹"}</button>
        <nav>
          {tabs.map(([id, name]) => (
            <button key={id} className={view.tab === id ? "nav on" : "nav"} onClick={() => go(id)} title={collapsed ? name : undefined}><span className="ico">{ICONS[id]}</span><span className="navtext">{name}</span>
              {id === "profiles" && waiting.data && waiting.data.length > 0 && <span className="navbadge">{waiting.data.length}</span>}
              {id === "review" && teamWaiting > 0 && <span className="navbadge" title="Goals to agree and appraisals to review">{teamWaiting}</span>}
              {id === "approvals" && approvals.data && approvals.data.pending > 0 && <span className="navbadge">{approvals.data.pending}</span>}
              {id === "reminders" && unread.data && unread.data.unread > 0 && <span className="navbadge">{unread.data.unread}</span>}</button>
          ))}
        </nav>
        <ProfileCard me={me.data} onSignOut={logout} onClosed={() => me.reload()} />
      </aside>
      <main key={view.tab === "jira" ? "jira" : view.n}>
        {entry.depth > 0 && (
          <button className="backbtn" onClick={() => window.history.back()} title="Go back to the previous screen (Alt + ←)">
            <span aria-hidden="true">←</span> Back{backTo ? ` to ${backTo}` : ""}
          </button>
        )}
        {cycle.data && <CycleBanner cycle={cycle.data} isHr={caps.includes("hr")} go={go} />}
        {shown === "home" && <EmployeeHome me={me.data} cycle={cycle.data} jira={jira} go={go} />}
        {shown === "goals" && <GoalPlan />}
        {shown === "jira" && <JiraEvidence jira={jira} focus={view.issue} onChanged={() => undefined} />}
        {shown === "appraisal" && <SelfAppraisal optional={!!me.data.goals_optional} />}
        {shown === "learn" && <LearningGuide />}
        {shown === "reminders" && <Reminders onUnread={(n) => unread.setData({ unread: n })} go={go} />}
        {shown === "history" && caps.includes("hr") && <History />}
        {shown === "review" && <ManagerReview focusAppraisal={view.appraisal} onChanged={() => team.reload()} />}
        {shown === "approvals" && caps.includes("manager") && <JiraApprovals onChanged={() => approvals.reload()} />}
        {shown === "hr" && <HRDashboard onCycleChange={cycleChanged} />}
        {shown === "exec" && <ExecDashboard />}
        {shown === "org" && <OrgChart />}
        {shown === "docs" && <HrDocuments />}
        {shown === "profiles" && <ProfileRequests onChange={() => waiting.reload()} />}
      </main>
    </div>
  );
}
