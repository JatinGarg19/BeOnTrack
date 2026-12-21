// Company view for senior management: company-level counts (no employee names, ratings or rankings). Managers are named only
// in two drill-downs: the managers behind on a cycle step, and a team's managers.
import { useEffect, useState, type ReactNode } from "react";
import { Legend, Ring, SERIES, TRACK, useCountUp } from "./charts";
import { PageHead, day, useLoad } from "./ui";

type Team = { id: number; team: string; people: number; hidden: boolean; submitted?: number; reviewed?: number; acknowledged?: number; goals?: number; at_risk?: number };
/** One manager with counts over their direct reports (employees are never named). */
type MgrRow = {
  id: number; name: string; title: string | null; department: string | null; reports: number; without_agreed_goals: number; goals_to_agree: number;
  not_started: number; draft: number; submitted: number; reviews_pending: number; reviews_done: number; not_acknowledged: number; acknowledged: number;
  behind?: number; parent_id?: number | null; reports_to?: string | null;
};
const STEP_KEYS = ["in_cycle", "submitted", "reviewed", "acknowledged"] as const;
type StepKey = typeof STEP_KEYS[number];
type Overview = {
  cycle: string; window_close: string; is_open?: boolean;
  totals: { people: number; submitted: number; reviewed: number; acknowledged: number };
  goals: { total: number; evidenced: number; status: Record<string, number>; categories: { category: string; goals: number }[] };
  teams: Team[]; note: string;
};

const pct = (a: number, b: number) => (b ? Math.round((100 * a) / b) : 0);
const STATUS = [
  { key: "completed", label: "Completed", color: "#0aac23", icon: "✓" },
  { key: "active", label: "Active", color: "#257de0", icon: "●" },
  { key: "at_risk", label: "At risk", color: "#f18a59", icon: "!" },
];

function Tile({ label, value, sub, done, of, color, unit }: { label: string; value: number; sub: string; done: number; of: number; color: string; unit: string }) {
  const n = useCountUp(value);
  return (
    <div className="stat" tabIndex={0}>
      <div className="stattext"><span>{label}</span><b>{n}</b><small>{sub}</small></div>
      <Ring total={Math.max(1, of)} label={`${label}: ${done} of ${of} (${pct(done, of)}%)`}
        segments={[{ value: done, color, label, detail: `${done} of ${of} ${unit}` }]}
        center={(h) => h ? <><b>{done}</b><small>of {of}</small></> : <><b>{pct(done, of)}%</b><small>of {of}</small></>} />
      <Legend items={[{ color, text: `${done} done` }, { color: TRACK, text: `${of - done} to go` }]} />
    </div>
  );
}

export function ExecDashboard() {
  const d = useLoad<Overview>("/exec/overview");
  const [step, setStep] = useState<StepKey | null>(null);
  const [team, setTeam] = useState<number | null>(null);
  useEffect(() => { if (step) setTimeout(() => document.getElementById("step-managers")?.scrollIntoView({ behavior: "smooth", block: "start" }), 50); }, [step]);
  useEffect(() => { if (team != null) setTimeout(() => document.getElementById("team-managers")?.scrollIntoView({ behavior: "smooth", block: "start" }), 50); }, [team]);
  if (d.error) return <p className="error">{d.error}</p>;
  if (!d.data) return <div className="stats"><div className="stat skeleton" /><div className="stat skeleton" /><div className="stat skeleton" /><div className="stat skeleton" /></div>;
  const { totals: t, goals: g, teams } = d.data;
  const funnel = [
    { label: "In the cycle", n: t.people },
    { label: "Self-appraisals submitted", n: t.submitted },
    { label: "Manager reviews done", n: t.reviewed },
    { label: "Acknowledged by the employee", n: t.acknowledged },
  ];
  const maxCat = Math.max(1, ...g.categories.map((c) => c.goals));
  return (
    <>
      <PageHead title="Company view" sub={<>{d.data.cycle.replace("-", " ")} appraisal cycle · window {d.data.is_open ? "closes" : "closed"} {day(d.data.window_close)} · company-level counts, no individuals</>} />
      <div className="stats">
        <Tile label="Self-appraisals submitted" value={t.submitted} sub={`of ${t.people} people in the cycle`} done={t.submitted} of={t.people} color={SERIES[0]} unit="people" />
        <Tile label="Manager reviews done" value={t.reviewed} sub={`of ${t.submitted} submitted appraisals`} done={t.reviewed} of={t.submitted} color={SERIES[6]} unit="appraisals" />
        <Tile label="Reviews acknowledged" value={t.acknowledged} sub={`of ${t.reviewed} finished reviews`} done={t.acknowledged} of={t.reviewed} color={SERIES[2]} unit="reviews" />
      </div>

      <div className="grid two">
        <section className="card">
          <h2>Cycle progress <small>Click a step to see which managers are behind on it</small></h2>
          <div className="funnel">
            {funnel.map((f, i) => (
              <div key={f.label} className={`frow flink ${step === STEP_KEYS[i] ? "on" : ""}`} title={`${f.label}: ${f.n} of ${t.people}. Click to see the managers behind on this step.`}
                role="button" tabIndex={0} onClick={() => setStep(step === STEP_KEYS[i] ? null : STEP_KEYS[i])}
                onKeyDown={(e) => e.key === "Enter" && setStep(step === STEP_KEYS[i] ? null : STEP_KEYS[i])}>
                <span className="flabel">{f.label}</span>
                <span className="fbar"><i style={{ width: `${pct(f.n, t.people)}%`, animationDelay: `${i * 90}ms` }} /></span>
                <span className="fval"><b>{f.n}</b> <span className="muted">{pct(f.n, t.people)}%</span></span>
                {i > 0 && <span className="fdrop muted small">−{funnel[i - 1].n - f.n} from the step before</span>}
              </div>
            ))}
          </div>
        </section>
        <section className="card">
          <h2>Goal status <small>{g.total} goals</small></h2>
          <div className="segbar" role="img" aria-label={STATUS.map((s) => `${s.label} ${g.status[s.key] ?? 0}`).join(", ")}>
            {STATUS.map((s) => (g.status[s.key] ?? 0) > 0 && (
              <i key={s.key} style={{ flexGrow: g.status[s.key], background: s.color }} title={`${s.label}: ${g.status[s.key]} (${pct(g.status[s.key], g.total)}%)`} />
            ))}
          </div>
          <div className="statuslist">
            {STATUS.map((s) => (
              <div key={s.key}><span className="sicon" style={{ background: s.color }}>{s.icon}</span><span>{s.label}</span>
                <b>{g.status[s.key] ?? 0}</b><span className="muted">{pct(g.status[s.key] ?? 0, g.total)}%</span></div>
            ))}
          </div>
          <h2 className="sub2">Goals by type</h2>
          <div className="catbars">
            {g.categories.map((c, i) => (
              <div key={c.category} className="crow" title={`${c.category}: ${c.goals} goals`}>
                <span className="clabel">{c.category}</span>
                <span className="cbar"><i style={{ width: `${(100 * c.goals) / maxCat}%`, animationDelay: `${i * 60}ms` }} /></span>
                <b>{c.goals}</b>
              </div>
            ))}
          </div>
        </section>
      </div>

      {step && <StepManagers step={step} onClose={() => setStep(null)} />}

      <section className="card">
        <h2>Teams <small>Workflow counts by team · click a team to see its managers</small></h2>
        <table className="teams">
          <thead><tr><th>Team</th><th>People</th><th>Self-appraisals submitted</th><th>Manager reviews done</th></tr></thead>
          <tbody>
            {teams.map((r) => (
              <tr key={r.team} className={`teamrow ${team === r.id ? "on" : ""}`} onClick={() => setTeam(team === r.id ? null : r.id)}
                tabIndex={0} onKeyDown={(e) => e.key === "Enter" && setTeam(team === r.id ? null : r.id)} title={`Show ${r.team}'s managers`}>
                <td><b className="teamlink">{r.team}</b> <span className="muted small">{team === r.id ? "▾" : "▸"}</span></td><td>{r.people}</td>
                <td>{r.hidden ? "—" : r.submitted}</td><td>{r.hidden ? "—" : r.reviewed}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="muted small">{d.data.note}</p>
      </section>
      {team != null && <TeamManagers departmentId={team} onClose={() => setTeam(null)} />}
    </>
  );
}

/** The managers behind on one cycle step: how many of their direct reports are not past it (managers only). */
function StepManagers({ step, onClose }: { step: StepKey; onClose: () => void }) {
  const d = useLoad<{ label: string; managers: MgrRow[]; note: string }>(`/exec/steps/${step}/managers`, [step]);
  if (d.error) return <section className="card"><p className="error">{d.error}</p></section>;
  if (!d.data) return <section className="card skeleton" style={{ height: 120 }} />;
  return (
    <section className="card xm" id="step-managers">
      <div className="row xm-head"><h2 className="plain">Managers behind on: {d.data.label}</h2>
        <span className="muted small">{d.data.managers.length} manager{d.data.managers.length === 1 ? "" : "s"}</span>
        <button className="linkbtn small right" onClick={onClose}>Close</button></div>
      {d.data.managers.length === 0 && <p className="okbox">No manager is behind on this step.</p>}
      {d.data.managers.map((m) => <MgrLine key={m.id} m={m} step={step} />)}
      <p className="muted small">{d.data.note}</p>
    </section>
  );
}

/** One team's managers as a tree, each with counts over their direct reports (managers only). */
function TeamManagers({ departmentId, onClose }: { departmentId: number; onClose: () => void }) {
  const d = useLoad<{ team: string; people: number; managers: MgrRow[]; note: string }>(`/exec/teams/${departmentId}/managers`, [departmentId]);
  if (d.error) return <section className="card"><p className="error">{d.error}</p></section>;
  if (!d.data) return <section className="card skeleton" style={{ height: 120 }} />;
  const kids = new Map<number, MgrRow[]>();
  d.data.managers.forEach((m) => m.parent_id && kids.set(m.parent_id, [...(kids.get(m.parent_id) ?? []), m]));
  const node = (m: MgrRow, depth: number): ReactNode => (
    <div key={m.id}>
      <div style={{ marginLeft: depth * 26 }}><MgrLine m={m} /></div>
      {(kids.get(m.id) ?? []).map((k) => node(k, depth + 1))}
    </div>
  );
  return (
    <section className="card xm" id="team-managers">
      <div className="row xm-head"><h2 className="plain">{d.data.team} · managers</h2>
        <span className="muted small">{d.data.people} people · {d.data.managers.length} manager{d.data.managers.length === 1 ? "" : "s"}</span>
        <button className="linkbtn small right" onClick={onClose}>Close</button></div>
      {d.data.managers.length === 0 && <p className="muted">Nobody in this team manages anyone.</p>}
      {d.data.managers.filter((m) => !m.parent_id).map((m) => node(m, 0))}
      <p className="muted small">{d.data.note}</p>
    </section>
  );
}

/** A manager and the status of their direct reports' appraisals; the chip for the chosen step comes first and is highlighted. */
function MgrLine({ m, step }: { m: MgrRow; step?: StepKey }) {
  const chips: { key: StepKey; n: number; text: string }[] = [
    { key: "in_cycle", n: m.without_agreed_goals, text: `${m.without_agreed_goals} without agreed goals${m.goals_to_agree ? ` (${m.goals_to_agree} goal${m.goals_to_agree === 1 ? "" : "s"} waiting for them)` : ""}` },
    { key: "submitted", n: m.not_started + m.draft, text: `${m.not_started + m.draft} not submitted (${m.not_started} not started, ${m.draft} draft)` },
    { key: "reviewed", n: m.reviews_pending, text: `${m.reviews_pending} review${m.reviews_pending === 1 ? "" : "s"} pending · ${m.reviews_done} done` },
    { key: "acknowledged", n: m.not_acknowledged, text: `${m.not_acknowledged} not acknowledged` },
  ];
  const ordered = step ? [...chips.filter((c) => c.key === step), ...chips.filter((c) => c.key !== step)] : chips;
  return (
    <div className="xm-row">
      <span className="oav">{m.name.split(" ").map((w) => w[0]).join("").slice(0, 2).toUpperCase()}</span>
      <span className="xm-who"><b>{m.name}</b><small className="muted">{m.title} · {m.department}{m.reports_to ? ` · reports to ${m.reports_to}` : ""}</small></span>
      <span className="xm-facts">
        <span className="chip grey">{m.reports} direct report{m.reports === 1 ? "" : "s"}</span>
        {ordered.map((c) => (
          <span key={c.key} className={`chip ${c.n ? (c.key === step ? "warn" : "info") : "ok"} ${c.key === step ? "xm-hot" : ""}`}>{c.text}</span>
        ))}
      </span>
    </div>
  );
}

function Meter({ v, of, color }: { v: number; of: number; color: string }) {
  return (
    <span className="meter" title={`${v} of ${of} (${pct(v, of)}%)`}>
      <span className="mtrack"><i style={{ width: `${pct(v, of)}%`, background: color }} /></span>
      <span className="mval"><b>{pct(v, of)}%</b> <span className="muted small">{v}/{of}</span></span>
    </span>
  );
}
