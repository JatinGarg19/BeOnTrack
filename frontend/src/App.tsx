import { useEffect, useState } from "react";
import { api, ApiError, type Cycle, type Goal, type JiraResult, type Me, type ProfileReq, type Reviewee } from "./api";
import { fmtValue, weightedProgress } from "./charts";
import { ExecDashboard } from "./exec";
import { HrDocuments, OrgChart } from "./hr";
import { LearningGuide } from "./learning";
import { JiraApprovals } from "./approvals";
import { ProfileCard, ProfileRequests } from "./profile";
import { Reminders } from "./reminders";
import { EmployeeHome, History, JiraEvidence, Meter, MyGoals, SelfAppraisal, TYPE_KEY, typeColor, type Jira, type Nav } from "./employee";
import { Logo, PageHead, label, useLoad } from "./ui";

// Every role is also an employee with its own goals, evidence and appraisal; `extra` is what the role adds.
const DEMO_USERS = [
  { username: "amit.demo", name: "Amit Demo", dept: "Development · Software Engineer", extra: null, initials: "AM", color: "#0a7a87" },
  { username: "harpreet.demo", name: "Harpreet Demo", dept: "Development · QA Engineer", extra: null, initials: "HA", color: "#6a4ce2" },
  { username: "anshul.demo", name: "Anshul Demo", dept: "Development · Engineering Manager", extra: "Review my team and approve their Jira links", initials: "AN", color: "#2370cd" },
  { username: "prerna.demo", name: "Prerna Demo", dept: "HR · Head of People", extra: "Track the cycle and the organisation", initials: "PR", color: "#c76a12" },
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
      setError(e instanceof ApiError && e.status === 404 ? "Demo sign-in is off (DEMO_MODE=false)." : (e as Error).message);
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
function ReportGoals({ userId, onClose }: { userId: number; onClose: () => void }) {
  const data = useLoad<{ user_id: number; name: string; goals: Goal[] }>(`/manager/reports/${userId}/goals`, [userId]);
  const [editing, setEditing] = useState<{ id: number; label: string; unit: string; start: string; target: string } | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const save = async () => {
    if (!editing) return;
    try {
      await api.put(`/goals/${editing.id}/target`, { label: editing.label, unit: editing.unit, start: Number(editing.start), target: Number(editing.target) });
      setMsg({ ok: true, text: "Target saved. The employee sees it on My goals." }); setEditing(null); data.reload();
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  };
  const agree = async (g: Goal) => {
    try {
      const r = await api.post<Goal & { note: string | null }>(`/goals/${g.id}/agree`);
      setMsg({ ok: true, text: `Agreed: ${g.title}. It now counts toward progress.${r.note ? ` ${r.note}` : ""}` }); data.reload();
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  };
  if (!data.data) return null;
  const overall = weightedProgress(data.data.goals);
  return (
    <section className="card">
      <h2>{data.data.name}: goals and targets <small>{overall != null ? `${overall}% overall progress · ` : ""}progress is not a rating</small>
        <button className="linkbtn small right" onClick={onClose}>Close</button></h2>
      {msg && <p className={msg.ok ? "okbox" : "error"}>{msg.text}</p>}
      <table>
        <thead><tr><th>Goal type</th><th>Goal</th><th>Points</th><th>Measure</th><th>Progress</th><th /></tr></thead>
        <tbody>
          {data.data.goals.map((g) => (
            <tr key={g.id}>
              <td title={g.title}><span className={`typechip ${TYPE_KEY[g.category] ?? ""}`}>{g.category}</span><div className="muted small">{label(g.status)}</div></td>
              <td className="goalcell"><b>{g.title}</b>{g.success_criteria && <div className="muted small">Success criteria: {g.success_criteria}</div>}</td>
              <td>{g.weight} pts</td>
              <td className="small">{g.metric ? <>{g.metric.label}<div className="muted">{fmtValue(g.metric.start, g.metric.unit)} → {fmtValue(g.metric.target, g.metric.unit)}</div></> : <span className="muted">Not set</span>}</td>
              <td><Meter m={g.metric} color={typeColor(g.category)} /></td>
              <td className="nowrap">
                {(g.status === "draft" || g.status === "pending_approval") && <button className="primary" onClick={() => agree(g)}>Agree goal</button>}{" "}
                <button onClick={() => setEditing({ id: g.id, label: g.metric?.label ?? "", unit: g.metric?.unit ?? "", start: String(g.metric?.start ?? ""), target: String(g.metric?.target ?? "") })}>
                {g.metric ? "Change target…" : "Set target…"}</button></td>
            </tr>
          ))}
        </tbody>
      </table>
      {editing && (
        <div className="confirmbox">
          <p className="small">Agree what is measured, where it starts and where it should end. Lower targets work too (e.g. 120 → 60 min). The change is logged.</p>
          <div className="progressform">
            <label className="grow">What is measured<input value={editing.label} maxLength={80} placeholder="e.g. Recurring incidents per month" onChange={(e) => setEditing({ ...editing, label: e.target.value })} /></label>
            <label>Unit<input value={editing.unit} maxLength={12} placeholder="%, min, days" style={{ width: 90 }} onChange={(e) => setEditing({ ...editing, unit: e.target.value })} /></label>
            <label>Baseline<input type="number" step="any" value={editing.start} onChange={(e) => setEditing({ ...editing, start: e.target.value })} /></label>
            <label>Target<input type="number" step="any" value={editing.target} onChange={(e) => setEditing({ ...editing, target: e.target.value })} /></label>
          </div>
          <div className="row right">
            <button onClick={() => setEditing(null)}>Cancel</button>
            <button className="primary" disabled={!editing.label.trim() || editing.start === "" || editing.target === ""} onClick={save}>Save target</button>
          </div>
        </div>
      )}
    </section>
  );
}

function ManagerReview({ focusAppraisal }: { focusAppraisal?: number }) {
  const reviewees = useLoad<Reviewee[]>("/manager/reviewees");
  const [selected, setSelected] = useState<number | null>(focusAppraisal ?? null);  // opened from a reminder: start on that appraisal
  const [goalsFor, setGoalsFor] = useState<number | null>(null);
  type Brief = { answer: string | null; summary: string[]; needs_source: string[]; review: { status: string; feedback: string; rating: string | null } | null };
  const [brief, setBrief] = useState<Brief | null>(null);
  const [question, setQuestion] = useState("What rating should this person get?");
  const [feedback, setFeedback] = useState("");
  const [status, setStatus] = useState<string | null>(null);
  const ask = async (q: string | null) => {
    if (!selected) return;
    const b = await api.post<Brief>(`/ai/manager-brief/${selected}`, { question: q });
    setBrief(b);
    if (q === null) {
      // Opening a reviewee: show the saved draft review, or start empty.
      setFeedback(b.review?.feedback ?? "");
      setStatus(b.review?.status ?? null);
    }
  };
  useEffect(() => { if (selected) ask(null); }, [selected]);
  const save = async (action: string) => {
    if (!selected) return;
    try { setStatus((await api.post<{ status: string }>(`/reviews/${selected}`, { feedback, action })).status); reviewees.reload(); }
    catch (e) { setStatus((e as Error).message); }
  };
  return (
    <>
      <PageHead title="Team reviews" sub="Assigned reviewees only · the AI summarises evidence and never suggests ratings" />
      <div className="grid two">
        <section className="card">
          <h2>Reviewees <small>Assigned only · no ranking</small></h2>
          {reviewees.data?.map((r) => (
            <div key={r.user_id} className="issue">
              <span className="grow">{r.name}</span>
              <span className="chip info">{label(r.stage)}</span>
              <span className="revactions">
                <button className={goalsFor === r.user_id ? "on" : ""} onClick={() => setGoalsFor(r.user_id)}>Goals</button>
                {r.appraisal_id ? <button onClick={() => setSelected(r.appraisal_id)}>Open</button> : <span className="muted small">Not submitted</span>}
              </span>
            </div>
          ))}
        </section>
        <section className="card">
          <h2>Review</h2>
          {!selected && <p className="muted">Open a submitted self-appraisal.</p>}
          {brief && (
            <>
              <div className="aibox"><b>✦ Review brief</b><ul>{brief.summary.map((s) => <li key={s}>{s}</li>)}</ul>
                {brief.needs_source.length > 0 && <p className="small">Needs a source: {brief.needs_source.join("; ")}</p>}</div>
              <label>Ask the AI<input value={question} onChange={(e) => setQuestion(e.target.value)} /></label>
              <button onClick={() => ask(question)}>Ask</button>
              {brief.answer && <p className="aibox">{brief.answer}</p>}
              <label>Feedback<textarea value={feedback} onChange={(e) => setFeedback(e.target.value)} /></label>
              <div className="row">
                <button onClick={() => save("request_clarification")}>Request clarification</button>
                <button onClick={() => save("save")}>Save draft</button>
                <button className="primary" onClick={() => save("submit")}>Submit assessment</button>
              </div>
              {status && <p className="muted">Status: {status}</p>}
            </>
          )}
        </section>
      </div>
      {goalsFor && <ReportGoals userId={goalsFor} onClose={() => setGoalsFor(null)} />}
    </>
  );
}

function HRDashboard() {
  const d = useLoad<{ cycle: string; window_close: string; totals: Record<string, number>; teams: { team: string; people: number; hidden: boolean; submitted?: number; reviewed?: number; acknowledged?: number }[]; note: string }>("/hr/cycle-dashboard");
  if (d.error) return <p className="error">{d.error}</p>;
  if (!d.data) return null;
  const t = d.data.totals;
  const stages: [string, number][] = [["In cycle", t.people], ["Self-appraisals submitted", t.submitted], ["Manager reviews done", t.reviewed], ["Acknowledged", t.acknowledged]];
  return (
    <>
      <PageHead title={`${d.data.cycle.replace("-", " ")} appraisal cycle`} sub={`Window closes ${d.data.window_close} · workflow counts only`} />
      <section className="card">
        <div className="stages">
          {stages.map(([name, n]) => (
            <div key={name} className="stage"><b>{n}</b><span>{name}</span><span className="muted small">{Math.round((100 * n) / (t.people || 1))}% of {t.people}</span></div>
          ))}
        </div>
        <p className="muted">{d.data.note}</p>
        <table>
          <thead><tr><th>Team</th><th>People</th><th>Self-appraisals submitted</th><th>Manager reviews done</th><th>Acknowledged</th></tr></thead>
          <tbody>
            {d.data.teams.map((row) => (
              <tr key={row.team}><td><b>{row.team}</b></td><td>{row.people}</td>
                {row.hidden ? <td colSpan={3} className="muted">Hidden: fewer than 5 people</td>
                  : <><td>{row.submitted} of {row.people}</td><td>{row.reviewed} of {row.submitted}</td><td>{row.acknowledged}</td></>}</tr>
            ))}
          </tbody>
        </table>
      </section>
    </>
  );
}

/** One Jira candidate list shared by Home and the Jira evidence screen. Reading Jira happens only on a user action or screen open. */
function useJira(): Jira {
  const [data, setData] = useState<JiraResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const refresh = async (jql?: string) => {
    setBusy(true);
    try { setData(await api.post<JiraResult>("/jira/issues/search", jql ? { jql } : undefined)); setError(null); } catch (e) { setError((e as Error).message); }
    setBusy(false);
  };
  return { data, busy, error, refresh };
}

const ICONS: Record<string, string> = { approvals: "☑", learn: "✦", reminders: "✉", home: "◧", goals: "◎", jira: "⛓", appraisal: "✎", history: "☰", review: "◉", hr: "▦", exec: "▣", org: "⧉", docs: "▤", profiles: "✓" };

export default function App() {
  const me = useLoad<Me>("/users/me");
  // HR sees how many profile requests are waiting, as a badge in the sidebar.
  const waiting = useLoad<ProfileReq[]>(me.data?.capabilities.includes("hr") ? "/hr/profile-requests?status=pending" : null, [me.data?.id]);
  const cycle = useLoad<Cycle>("/cycles/current");
  const unread = useLoad<{ unread: number }>(me.data ? "/reminders/unread" : null, [me.data?.id]);
  const jira = useJira();
  // Managers see how many linked Jira issues wait for their approval, as a badge in the sidebar.
  const approvals = useLoad<{ pending: number }>(me.data?.capabilities.includes("manager") ? "/manager/jira-links" : null, [me.data?.id]);
  const [view, setView] = useState<{ tab: string; issue?: string; goal?: number; type?: string; appraisal?: number; n: number }>({ tab: "home", n: 0 });
  const [signedIn, setSignedIn] = useState(0);
  useEffect(() => { me.reload(); cycle.reload(); }, [signedIn]);
  // Each role starts on its main page: HR → Cycle dashboard, Executive → Company view, Manager → Team reviews, Employee → Home.
  // A person with several roles gets the first match in that order.
  useEffect(() => {
    const caps = me.data?.capabilities;
    if (!caps) return;
    const tab = caps.includes("hr") ? "hr" : caps.includes("executive") ? "exec" : caps.includes("manager") ? "review" : "home";
    setView((v) => ({ tab, n: v.n + 1 }));
  }, [me.data?.id]);
  if (!me.data && !me.error) return <Splash />;
  if (!me.data) return <Login onSignedIn={() => setSignedIn((n) => n + 1)} />;

  const go: Nav = (tab, opts) => setView((v) => ({ tab, ...opts, n: v.n + 1 }));
  const caps = me.data.capabilities;
  const tabs: [string, string][] = [
    ["home", "Home"], ["goals", "My goals"], ["jira", "Jira evidence"], ["appraisal", "Self-appraisal"],
    ...(caps.includes("manager") ? [["review", "Team reviews"], ["approvals", "Jira approvals"]] as [string, string][] : []),
    ["reminders", "Reminders"],  // the Learning guide is hidden for now (its code stays; add ["learn", "Learning guide"] here to bring it back)
    ...(caps.includes("hr") ? [["hr", "Cycle dashboard"], ["org", "Organisation"], ["profiles", "Profile requests"], ["docs", "HR documents"]] as [string, string][] : []),
    ...(caps.includes("executive") ? [["exec", "Company view"] as [string, string]] : []),
    ...(caps.includes("hr") ? [["history", "History"] as [string, string]] : []),  // HR only, last in the menu
  ];
  const logout = async () => { await api.post("/auth/logout"); me.setData(null); me.reload(); setView({ tab: "home", n: 0 }); };
  return (
    <div className="app">
      <aside>
        <Logo />
        <nav>
          {tabs.map(([id, name]) => (
            <button key={id} className={view.tab === id ? "nav on" : "nav"} onClick={() => go(id)}><span className="ico">{ICONS[id]}</span>{name}
              {id === "profiles" && waiting.data && waiting.data.length > 0 && <span className="navbadge">{waiting.data.length}</span>}
              {id === "approvals" && approvals.data && approvals.data.pending > 0 && <span className="navbadge">{approvals.data.pending}</span>}
              {id === "reminders" && unread.data && unread.data.unread > 0 && <span className="navbadge">{unread.data.unread}</span>}</button>
          ))}
        </nav>
        <ProfileCard me={me.data} onSignOut={logout} onClosed={() => me.reload()} />
      </aside>
      <main key={view.tab === "jira" ? "jira" : view.n}>
        {view.tab === "home" && <EmployeeHome me={me.data} cycle={cycle.data} jira={jira} go={go} />}
        {view.tab === "goals" && <MyGoals go={go} focus={view.goal} focusType={view.type} n={view.n} optional={!!me.data.goals_optional} />}
        {view.tab === "jira" && <JiraEvidence jira={jira} focus={view.issue} onChanged={() => undefined} />}
        {view.tab === "appraisal" && <SelfAppraisal optional={!!me.data.goals_optional} />}
        {view.tab === "learn" && <LearningGuide />}
        {view.tab === "reminders" && <Reminders onUnread={(n) => unread.setData({ unread: n })} go={go} />}
        {view.tab === "history" && caps.includes("hr") && <History />}
        {view.tab === "review" && <ManagerReview focusAppraisal={view.appraisal} />}
        {view.tab === "approvals" && caps.includes("manager") && <JiraApprovals onChanged={() => approvals.reload()} />}
        {view.tab === "hr" && <HRDashboard />}
        {view.tab === "exec" && <ExecDashboard />}
        {view.tab === "org" && <OrgChart />}
        {view.tab === "docs" && <HrDocuments />}
        {view.tab === "profiles" && <ProfileRequests onChange={() => waiting.reload()} />}
      </main>
    </div>
  );
}
