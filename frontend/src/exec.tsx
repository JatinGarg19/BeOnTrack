// Company view for senior management: company-level counts only (no names, ratings or rankings; teams under 5 hidden).
import { Legend, Ring, SERIES, TRACK, useCountUp } from "./charts";
import { PageHead, day, useLoad } from "./ui";

type Team = { team: string; people: number; hidden: boolean; submitted?: number; reviewed?: number; acknowledged?: number; goals?: number; at_risk?: number; evidenced?: number };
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
        <Tile label="Goals with evidence" value={g.evidenced} sub={`of ${g.total} goals company-wide`} done={g.evidenced} of={g.total} color={SERIES[1]} unit="goals" />
      </div>

      <div className="grid two">
        <section className="card">
          <h2>Cycle progress <small>Each step as a share of everyone in the cycle</small></h2>
          <div className="funnel">
            {funnel.map((f, i) => (
              <div key={f.label} className="frow" title={`${f.label}: ${f.n} of ${t.people}`}>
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

      <section className="card">
        <h2>Teams <small>Shares within each team · teams under 5 people are hidden</small></h2>
        <table className="teams">
          <thead><tr><th>Team</th><th>People</th><th>Self-appraisals submitted</th><th>Manager reviews done</th><th>Goals with evidence</th><th>Goals at risk</th></tr></thead>
          <tbody>
            {teams.map((r) => r.hidden ? (
              <tr key={r.team}><td><b>{r.team}</b></td><td>{r.people}</td><td colSpan={4} className="muted">Hidden: fewer than 5 people (counted in the company totals)</td></tr>
            ) : (
              <tr key={r.team}>
                <td><b>{r.team}</b></td><td>{r.people}</td>
                <td><Meter v={r.submitted!} of={r.people} color={SERIES[0]} /></td>
                <td><Meter v={r.reviewed!} of={r.submitted!} color={SERIES[6]} /></td>
                <td><Meter v={r.evidenced!} of={r.goals!} color={SERIES[1]} /></td>
                <td className="nowrap">{r.at_risk ? <span className="chip warn">! {r.at_risk} of {r.goals}</span> : <span className="muted">0 of {r.goals}</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="muted small">{d.data.note}</p>
      </section>
    </>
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
