// Employee screens: Home, My goals, Jira evidence, Self-appraisal and History (mockups v2.1).
import { useEffect, useRef, useState } from "react";
import { api, type Activity, type Appraisal, type Coach, type Cycle, type Goal, type GoalEvidence, type GoalType, type Issue, type JiraResult, type Me, type ProgressHistory } from "./api";
import { Legend, Ring, SERIES, TRACK, fmtValue, tint, useCountUp, weightedProgress } from "./charts";
import { PageHead, day, daysBetween, fullDay, label, longDay, stamp, statusChip, useLoad } from "./ui";

export type Nav = (tab: string, opts?: { issue?: string; addOther?: boolean; goal?: number; type?: string }) => void;
export type Jira = { data: JiraResult | null; busy: boolean; error: string | null; refresh: () => Promise<void> };

const ROLES = ["owner", "implementer", "reviewer", "investigator", "coordinator", "mentor"];
const EVIDENCE_TYPES = ["mentoring", "talk", "design_review", "certificate", "other"];

function goalChip(status: string) {
  const cls = status === "active" ? "ok" : status === "completed" ? "info" : status === "at_risk" ? "warn" : "grey";
  return <span className={`chip ${cls}`}>{label(status)}</span>;
}

function coverageChip(coverage: string) {
  return <span className={`chip ${coverage === "gap" ? "warn" : "ok"}`}>Evidence: {coverage}</span>;
}

/** Resolved in the 7 days up to the demo date, not linked yet and not flagged. */
export function unlinkedThisWeek(issues: Issue[], today: string): Issue[] {
  return issues.filter((i) => !i.linked_goal_id && !i.flagged && i.resolved && daysBetween(i.resolved, today) <= 7 && daysBetween(i.resolved, today) >= 0);
}

function goalNo(goals: Goal[] | null, id: number | null): number | null {
  if (!goals || id == null) return null;
  const n = goals.findIndex((g) => g.id === id);
  return n < 0 ? null : n + 1;
}

// ---------------------------------------------------------------- Home

type ReopenedItem = { link_id: number; key: string; summary: string; status: string; updated: string | null; goal_id: number; goal_type: string;
  goal_title: string; owner: { id: number; name: string }; mine: boolean; linked_on: string };

/** Linked Jira work that was done when linked and is open again in Jira. The employee and their manager both see it; whoever
 *  unlinks it clears it for both, because the list is worked out from the live link. */
const REOPENED_POLL_MS = 15000;

function ReopenedNotice({ onChanged }: { onChanged: () => void }) {
  const d = useLoad<{ available: boolean; items: ReopenedItem[]; note?: string }>("/jira/reopened");
  const [confirm, setConfirm] = useState<number | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const mineUnlinked = useRef(new Set<number>());  // unlinked here: the live check must not report these as someone else's
  const items = d.data?.items ?? [];
  // Live refresh: while Home is open, re-check the stored links every 15 s and whenever the window gets focus again, so a
  // notice disappears within seconds when the other person (employee or manager) unlinks it. This check makes no Jira call.
  useEffect(() => {
    let stop = false;
    const check = async () => {
      if (stop || document.hidden || !d.data) return;
      try {
        type Cleared = { link_id: number; key: string; by: { id: number; name: string } | null; by_me: boolean };
        const now = await api.get<{ available: boolean; items: ReopenedItem[]; cleared?: Cleared[] }>("/jira/reopened?refresh=false");
        if (stop) return;
        const ids = new Set(now.items.map((i) => i.link_id));
        const gone = (d.data?.items ?? []).filter((i) => !ids.has(i.link_id) && !mineUnlinked.current.has(i.link_id));
        if (gone.length || now.items.length !== (d.data?.items ?? []).length) {
          d.setData({ ...d.data!, items: now.items });
          if (gone.length) {
            setConfirm(null);
            // Who unlinked it comes from the server's audit log, never a guess.
            const text = (i: ReopenedItem) => {
              const c = (now.cleared ?? []).find((x) => x.link_id === i.link_id);
              if (c?.by_me) return `You unlinked ${i.key} in another window`;
              if (c?.by) return `${c.by.name} unlinked ${i.key}`;
              return `${i.key} is no longer linked`;
            };
            setMsg({ ok: true, text: gone.map(text).join("; ") + ", so the notice is cleared." });
            onChanged();
          }
        }
      } catch { /* a failed check just waits for the next one */ }
    };
    const timer = window.setInterval(check, REOPENED_POLL_MS);
    const onFocus = () => check();
    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onFocus);
    return () => { stop = true; window.clearInterval(timer); window.removeEventListener("focus", onFocus); document.removeEventListener("visibilitychange", onFocus); };
  }, [d.data]);
  const unlink = async (it: ReopenedItem) => {
    mineUnlinked.current.add(it.link_id);  // before the request, so a live check that lands meanwhile ignores it
    try {
      await api.del(`/goal-jira-links/${it.link_id}`);
      setMsg({ ok: true, text: `Unlinked ${it.key} from ${it.mine ? "your" : `${it.owner.name}'s`} goal. The notice is cleared for ${it.mine ? "your manager" : it.owner.name.split(" ")[0]} too.` });
      setConfirm(null); d.reload(); onChanged();
    } catch (e) { mineUnlinked.current.delete(it.link_id); setMsg({ ok: false, text: (e as Error).message }); }
  };
  if (!items.length) return msg ? <p className={msg.ok ? "okbox" : "error"}>{msg.text}</p> : null;
  return (
    <section className="card ro-card">
      <h2>⟲ Reopened in Jira <small>{items.length === 1 ? "1 linked issue is" : `${items.length} linked issues are`} no longer done</small></h2>
      {items.map((it) => (
        <div key={it.link_id} className="ro-row">
          <code>{it.key}</code>
          <div className="grow">
            <b>{it.summary}</b>
            <div className="muted small">{it.mine ? `Your ${it.goal_type} goal` : `${it.owner.name}'s ${it.goal_type} goal`} · linked as done on {day(it.linked_on)}
              {" "}· now <b>{it.status}</b>{it.updated ? ` since ${day(it.updated)}` : ""}</div>
            <p className="small">It is not completely done, so unlink it from the goal until it is finished, then link it again.
              {" "}{it.mine ? "Your manager sees this notice too." : `${it.owner.name.split(" ")[0]} sees this notice too.`} Whoever unlinks it clears it for both.</p>
          </div>
          {confirm === it.link_id
            ? <div className="ro-acts"><button className="primary" onClick={() => unlink(it)}>Yes, unlink</button><button onClick={() => setConfirm(null)}>Cancel</button></div>
            : <button className="ro-btn" onClick={() => setConfirm(it.link_id)}>Unlink</button>}
        </div>
      ))}
      {msg && !msg.ok && <p className="error">{msg.text}</p>}
    </section>
  );
}

export function EmployeeHome({ me, cycle, jira, go }: { me: Me; cycle: Cycle | null; jira: Jira; go: Nav }) {
  const goals = useLoad<Goal[]>("/goals");
  const mine = useLoad<{ appraisal: Appraisal | null }>("/appraisals/mine");
  useEffect(() => { if (!jira.data && !jira.busy) jira.refresh(); }, []);

  const g = goals.data ?? [];
  const week = cycle && jira.data ? unlinkedThisWeek(jira.data.issues, cycle.today) : [];
  const ap = mine.data?.appraisal;
  const hour = new Date().getHours();
  const greeting = hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
  const weekCard = (
    <section className="card accent weekcard">
      <h2>This week's work <small>2 minutes · weekly habit</small></h2>
      {jira.busy && !jira.data && <p className="muted">Reading Jira…</p>}
      {jira.data && !jira.data.available && <p className="warnbox">{jira.data.reason}</p>}
      {jira.data && week.length === 0 && <p className="muted">Nothing new to link this week.</p>}
      {/* The list scrolls when there is more work than fits; the heading and the add link stay in view. */}
      <div className="weeklist">
        {week.map((i) => (
          <div key={i.key} className="weekrow">
            <code>{i.key}</code>
            <div className="grow"><b>{i.summary}</b><div className="muted small">{i.issue_type} · {i.status} {day(i.resolved)} · {i.relation}</div></div>
            <button onClick={() => go("jira", { issue: i.key })}>Link</button>
          </div>
        ))}
      </div>
      <button className="linkbtn" onClick={() => go("jira", { addOther: true })}>+ Add a non-Jira contribution</button>
    </section>
  );

  return (
    <>
      <PageHead
        title={`${greeting}, ${me.name.split(" ")[0]}`}
        sub={cycle && <>{longDay(cycle.today)} · {cycle.code.replace("-", " ")} self-appraisal window open until {fullDay(cycle.window_close)}</>}
        right={cycle && <span className="pill">{cycle.code.replace("-", " ")} · FY {cycle.code.slice(-4)}</span>}
      />
      <ReopenedNotice onChanged={() => { goals.reload(); jira.refresh(); }} />
      <GoalBand goals={g} loaded={!!goals.data} go={go} optional={!!me.goals_optional} />
      <StatTiles goals={g} jira={jira.data?.issues ?? null} today={cycle?.today ?? null} ap={ap ?? null} loaded={!!goals.data && !!mine.data}
        optional={!!me.goals_optional && !g.some(isAgreed)}
        windowClose={cycle?.window_close} onOpen={go} />

      {/* Stay on track | this week's work with a vertical cycle timeline, so both columns end at about the same height */}
      <div className="grid homeb">
        <CoachCard go={go} today={cycle?.today} />
        <div className="sidecol"><div className="sideinner">{weekCard}{cycle && <Timeline cycle={cycle} vertical />}</div></div>
      </div>
    </>
  );
}

const REMINDER_ICON: Record<string, string> = { link: "⛓", appraisal: "✎", at_risk: "!", stale: "◷", clarification: "?", progress: "▰" };

/** Stay on track: today and this week, follow-ups (fixed rules) and up to three tips (AI, or fixed rules as a fallback). */
function CoachCard({ go, today }: { go: Nav; today?: string }) {
  const c = useLoad<Coach>("/coach");
  const [busy, setBusy] = useState(false);
  const refresh = async () => {
    setBusy(true);
    try { c.setData(await api.post<Coach>("/coach/refresh")); } catch { /* keep the tips shown */ }
    setBusy(false);
  };
  if (c.error) return <section className="card coach"><h2>Stay on track</h2><p className="error">{c.error}</p></section>;
  if (!c.data) return <section className="card coach skeleton" style={{ minHeight: 260 }} />;
  const { status: s, reminders, tips } = c.data;
  return (
    <section className="card coach">
      <h2>➚ Stay on track <span className="pill sm">{s.days_left} days left</span></h2>
      <div className="coachstatus">
        <div><span className="muted small">Today{today ? ` · ${day(today)}` : ""}</span>
          <b>{s.today.resolved_to_link}</b><small>new to link</small><b>{s.today.evidence_added}</b><small>evidence added</small></div>
        <div><span className="muted small">This week</span>
          <b>{s.week.evidence_added}</b><small>evidence added</small><b>{s.week.resolved_to_link}</b><small>to link</small></div>
      </div>

      <h3>Follow-ups <span className="muted small">{reminders.length}</span></h3>
      {reminders.length === 0 && <p className="muted small">All caught up. Nothing to follow up today.</p>}
      <div className="reminders">
        {reminders.map((r, i) => (
          <div key={i} className={`reminder ${r.kind}`}>
            <span className="ricon">{REMINDER_ICON[r.kind] ?? "•"}</span>
            <span className="grow">{r.text}</span>
            <button onClick={() => go(r.action.tab, { issue: r.action.issue, addOther: r.action.addOther })}>{r.action.label}</button>
          </div>
        ))}
      </div>

      <h3>✦ Tips <span className={`tag ${c.data.tips_source === "ai" ? "aitag" : ""}`}>{c.data.tips_source === "ai" ? "AI suggestion" : "Fixed rules"}</span>
        <button className="linkbtn small right" onClick={refresh} disabled={busy}>{busy ? "Thinking…" : "↻ New tips"}</button></h3>
      <ul className="tips">
        {tips.map((t, i) => <li key={i}>{t.goal_type && <span className={`typechip ${TYPE_KEY[t.goal_type] ?? ""}`}>{t.goal_type}</span>} {t.text}</li>)}
      </ul>
      <p className="muted small">{c.data.tips_note ?? "Tips use only your own goals and evidence counts. You decide what to do; the AI never rates you."}</p>
    </section>
  );
}

const STAGES = ["Not started", "Draft", "Submitted", "Manager reviewed", "Acknowledged"];

/** The four goal types, in display order (the master list is GET /api/goal-types; these are its seeded labels). */
export const TYPE_ORDER = ["Customer Success", "Company Goals", "Own Goals", "Future Goals"];
/** Goal type label -> CSS key for its tag. */
export const TYPE_KEY: Record<string, string> = {
  "Customer Success": "customer_success", "Company Goals": "company", "Own Goals": "own", "Future Goals": "future",
};
/** Each goal type always wears the same colour: bars, rings, tables and My goals. */
export const typeColor = (label: string) => SERIES[TYPE_ORDER.indexOf(label)] ?? SERIES[6];
export const isAgreed = (g: Goal) => g.status !== "draft" && g.status !== "pending_approval";

export type TypeSummary = { label: string; key: string; weight: number; pct: number | null; jira: number; jiraDone: number; other: number; goals: Goal[] };

/** Agreed goals rolled up by type: total weight, weighted progress, and evidence counts. */
export function summariseTypes(goals: Goal[], labels: string[] = TYPE_ORDER): TypeSummary[] {
  return labels.map((label) => {
    const mine = goals.filter((g) => g.category === label && isAgreed(g));
    return { label, key: TYPE_KEY[label] ?? label, goals: mine, weight: mine.reduce((n, g) => n + g.weight, 0), pct: weightedProgress(mine),
             jira: mine.reduce((n, g) => n + g.linked_jira, 0), jiraDone: mine.reduce((n, g) => n + (g.linked_jira_done ?? 0), 0),
             other: mine.reduce((n, g) => n + g.other_evidence, 0) };
  });
}

/**
 * Goal progress by type: one line per goal type (name, actual weightage, bar, %). The bar's length is the type's
 * weight (the heaviest type spans the full width) and its fill is progress to target. A click opens that type on My goals.
 */
function GoalBand({ goals, loaded, go, optional }: { goals: Goal[]; loaded: boolean; go: Nav; optional?: boolean }) {
  const overall = weightedProgress(goals);
  const nOverall = useCountUp(overall ?? 0);
  const [shown, setShown] = useState(false);
  useEffect(() => { if (!loaded) return; const raf = requestAnimationFrame(() => setShown(true)); return () => cancelAnimationFrame(raf); }, [loaded]);
  if (!loaded) return <section className="card goalband skeleton" style={{ minHeight: 150 }} />;
  const types = summariseTypes(goals);
  const drafts = goals.filter((g) => !isAgreed(g)).length;
  const maxWeight = Math.max(1, ...types.map((t) => t.weight));
  if (!goals.some(isAgreed)) return (
    <section className="card goalband">
      <div className="goalbandhead"><h2 className="plain">Goal progress</h2></div>
      <div className="emptyband">
        <span>{optional ? "Goals are optional for your role. Add one on My goals if you'd like to track your own progress here."
          : drafts > 0 ? "Your proposed goals count here once your manager agrees them." : "No agreed goals yet."}</span>
        <button onClick={() => go("goals")}>{optional ? "Add a goal" : "Open My goals"}</button>
      </div>
    </section>
  );
  return (
    <section className="card goalband">
      <div className="goalbandhead">
        <h2 className="plain">Goal progress</h2>
        <span className="grow">{drafts > 0 && <button className="linkbtn small" onClick={() => go("goals")}>{drafts} proposed goal{drafts > 1 ? "s" : ""} waiting for your manager</button>}</span>
        <span className="overall"><b>{overall == null ? "—" : `${nOverall}%`}</b><small>overall progress</small></span>
      </div>
      <div className="goalrows">
        {types.map((t) => (
          <button key={t.key} className="goalrow" onClick={() => go("goals", { type: t.key })}
            title={t.goals.length ? t.goals.map((g) => `• ${g.metric?.label ?? g.title}: ${g.metric ? `${g.metric.pct}%` : "no target"} (${g.weight} pts)`).join("\n") : "No agreed goals of this type yet"}
            aria-label={`${t.label}. ${t.weight} points. ${t.pct == null ? "No measured progress yet" : `${t.pct}% of target`}. Open in My goals`}>
            <span className="gtype"><i style={{ background: typeColor(t.label) }} />{t.label}</span>
            <span className="gweight">{t.weight}<small> pts</small></span>
            <span className="gbar">
              {t.weight > 0
                ? <span className="gtrack" style={{ width: `${(100 * t.weight) / maxWeight}%` }}>
                    {t.pct != null && <i style={{ width: shown ? `${Math.max(t.pct, 2)}%` : 0, background: typeColor(t.label) }} />}
                  </span>
                : <span className="muted small">No goals yet</span>}
            </span>
            <span className="gpct">{t.pct == null ? "—" : `${t.pct}%`}</span>
            <span className="gchev" aria-hidden>›</span>
          </button>
        ))}
      </div>
    </section>
  );
}

function StatTiles({ goals, jira, today, ap, loaded, windowClose, onOpen, optional }: {
  goals: Goal[]; jira: Issue[] | null; today: string | null; ap: Appraisal | null; loaded: boolean; windowClose?: string; onOpen: Nav;
  optional?: boolean;  // goals and the self-appraisal are optional (executives with no goals)
}) {
  const jiraCount = goals.reduce((n, x) => n + x.linked_jira, 0);
  const otherCount = goals.reduce((n, x) => n + x.other_evidence, 0);
  const resolvedWeek = jira && today ? jira.filter((i) => !i.flagged && i.resolved && daysBetween(i.resolved, today) >= 0 && daysBetween(i.resolved, today) <= 7) : [];
  const toReview = resolvedWeek.filter((i) => !i.linked_goal_id).length;
  const stage = !ap ? 0 : ap.status === "submitted" ? 2 : 1;
  const nJira = useCountUp(jiraCount);
  const nReview = useCountUp(toReview);
  if (!loaded) return <div className="stats three"><div className="stat skeleton" /><div className="stat skeleton" /><div className="stat skeleton" /></div>;

  // Jira issues linked per goal type, in the type colours used by the goal progress bars above.
  const types = summariseTypes(goals);
  // Two shades per type: dark = linked issues that are done (resolved), light = linked issues still in progress.
  const segTypes = types.flatMap((t) => [t, t]);
  const evidenceSegs = types.flatMap((t) => [
    { value: t.jiraDone, color: typeColor(t.label), label: t.label, group: t.key, detail: `${t.jiraDone} done · ${t.jira - t.jiraDone} in progress` },
    { value: t.jira - t.jiraDone, color: tint(typeColor(t.label)), label: t.label, group: t.key, detail: `${t.jiraDone} done · ${t.jira - t.jiraDone} in progress` },
  ]);
  const jiraDone = types.reduce((n, t) => n + t.jiraDone, 0);
  // "Linked / To review" uses colours no goal type wears.
  const reviewSegs = [
    { value: resolvedWeek.length - toReview, color: SERIES[5], label: "Linked", detail: `${resolvedWeek.length - toReview} of ${resolvedWeek.length} resolved this week` },
    { value: toReview, color: SERIES[4], label: "To review", detail: `${toReview} of ${resolvedWeek.length} resolved this week` },
  ];
  const stageSegs = STAGES.slice(1).map((s, i) => ({
    value: 1, color: i < stage ? SERIES[6] : i === stage ? "#b9acf3" : TRACK, label: s,
    detail: i < stage ? "Done" : i === stage ? "Next step" : "Later",
  }));

  return (
    <div className="stats three">
      <div className="stat" role="group" aria-label="Jira issues linked by goal type">
        <div className="stattext"><span>Jira issues linked</span><b>{nJira}</b><small>{jiraDone} done · {jiraCount - jiraDone} in progress · plus {otherCount} other</small></div>
        <Ring segments={evidenceSegs} total={Math.max(1, jiraCount)} label={`Jira issues linked per goal type, done and in progress: ${types.map((t) => `${t.label} ${t.jiraDone} done, ${t.jira - t.jiraDone} in progress`).join("; ")}`}
          center={(h) => h ? <><b>{h.value}</b><small>Jira</small></> : <><b>{jiraCount}</b><small>Jira</small></>}
          onSelect={(i) => onOpen("goals", { type: segTypes[i].key })} />
        <Legend items={types.map((t) => ({ color: typeColor(t.label), text: `${t.label} ${t.jira}`, onClick: () => onOpen("goals", { type: t.key }) }))} />
      </div>
      <button className="stat" onClick={() => onOpen("jira")}>
        <div className="stattext"><span>Unlinked this week</span><b className="amber">{jira ? nReview : "…"}</b><small>Resolved Jira issues to review</small></div>
        <Ring segments={reviewSegs} total={Math.max(1, resolvedWeek.length)} label={`${toReview} of ${resolvedWeek.length} issues resolved this week still to link`}
          center={(h) => h ? <><b>{h.value}</b><small>{h.label.toLowerCase()}</small></> : <><b>{resolvedWeek.length ? Math.round((100 * (resolvedWeek.length - toReview)) / resolvedWeek.length) : 100}%</b><small>linked</small></>} />
        <Legend items={[{ color: SERIES[5], text: "Linked" }, { color: SERIES[4], text: "To review" }]} />
      </button>
      <button className="stat" onClick={() => onOpen("appraisal")}>
        <div className="stattext"><span>Self-appraisal</span><b>{optional && !ap ? "Optional" : STAGES[stage]}</b>
          <small>{ap ? (ap.status === "submitted" ? `Version ${ap.version} submitted` : `Draft version ${ap.version}, ready to review`)
            : optional ? "Not required for your role" : `Window closes ${day(windowClose)}`}</small></div>
        <Ring segments={stageSegs} label={`Self-appraisal stage ${stage} of 4: ${STAGES[stage]}`}
          center={(h) => h ? <><b className="sm">{h.detail}</b><small>{h.label}</small></> : <><b>{stage}/4</b><small>steps</small></>} />
        <Legend items={[{ color: SERIES[6], text: "Done" }, { color: "#b9acf3", text: "Next" }, { color: TRACK, text: "Later" }]} />
      </button>
    </div>
  );
}

/** One goal's progress: a bar filled to its % plus "now → target" in the goal's own unit. */
export function Meter({ m, color }: { m: Goal["metric"]; color: string }) {
  if (!m) return <span className="muted small">No target yet</span>;
  return (
    <div className="gmeter" title={`${m.label}: ${fmtValue(m.current, m.unit)} now, target ${fmtValue(m.target, m.unit)} (from ${fmtValue(m.start, m.unit)})`}>
      <div className="pbar">
        <span className="pbartrack" role="progressbar" aria-label={`${m.label}: ${m.pct}% of target`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={m.pct}>
          <i style={{ width: `${Math.max(m.pct, 1.5)}%`, background: color }} />
        </span>
        <span className="pbarpct">{m.pct}%</span>
      </div>
      <small>{fmtValue(m.current, m.unit)} → {fmtValue(m.target, m.unit)}{m.exceeded ? " · target beaten" : ""}</small>
    </div>
  );
}

function Timeline({ cycle, vertical }: { cycle: Cycle; vertical?: boolean }) {
  return (
    <section className="card">
      <h2>Cycle timeline <small>Set by HR for {cycle.code.replace("-", " ")}</small></h2>
      <div className={`timeline${vertical ? " vertical" : ""}`}>
        {cycle.milestones.map((m) => {
          const end = m.end ?? m.date;
          const done = daysBetween(end, cycle.today) > 0;
          const started = daysBetween(m.date, cycle.today) >= 0;
          const pct = done ? 100 : started ? Math.max(8, Math.round((100 * daysBetween(m.date, cycle.today)) / Math.max(1, daysBetween(m.date, end)))) : 0;
          return (
            <div key={m.label} className="milestone">
              <div className="bar"><i className={done ? "done" : "now"} style={{ width: `${pct}%` }} /></div>
              <b>{m.label}</b>
              <span className="muted small">{m.by ? "by " : ""}{day(m.date)}{m.end ? ` – ${day(m.end)}` : ""}</span>
            </div>
          );
        })}
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- My goals

/** Target vs actual for one goal on My goals: the bar, the numbers, the owner's update form and the history. */
function GoalProgressBox({ goal, color, onSaved }: { goal: Goal; color: string; onSaved: () => void }) {
  const [hist, setHist] = useState<ProgressHistory | null>(null);
  const [value, setValue] = useState("");
  const [note, setNote] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api.get<ProgressHistory>(`/goals/${goal.id}/progress`).then(setHist).catch(() => setHist(null)); }, [goal.id, goal.metric?.current]);
  const m = goal.metric;
  if (!m) return <div className="progressbox empty"><b>Progress</b><span className="muted small">No measurable target agreed yet. Your manager sets the baseline and target in Team reviews.</span></div>;
  const canUpdate = goal.status === "active" || goal.status === "at_risk";
  const isDraft = goal.status === "draft" || goal.status === "pending_approval";
  const save = async () => {
    setBusy(true);
    try {
      await api.post(`/goals/${goal.id}/progress`, { value: Number(value), note });
      setMsg({ ok: true, text: "Saved. Your progress is updated." }); setValue(""); setNote(""); onSaved();
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
    setBusy(false);
  };
  return (
    <div className="progressbox">
      <div className="progresshead">
        <div className="grow"><b>{m.label}</b>
          <div className="muted small">Baseline {fmtValue(m.start, m.unit)} · target {fmtValue(m.target, m.unit)}{m.direction === "down" ? " (lower is better)" : ""}
            {m.updated_at ? ` · updated ${stamp(m.updated_at)}` : " · no actual value yet"}</div></div>
        <span className="bigpct">{m.pct}%</span>
      </div>
      <Meter m={m} color={color} />
      {isDraft && <p className="muted small">You can record progress once your manager agrees this goal.</p>}
      {canUpdate && (
        <div className="progressform">
          <label>Actual value now{m.unit ? ` (${m.unit})` : ""}<input type="number" step="any" value={value} placeholder={String(m.current)} onChange={(e) => setValue(e.target.value)} /></label>
          <label className="grow">What changed (optional)<input value={note} maxLength={280} placeholder="e.g. Second pilot measured" onChange={(e) => setNote(e.target.value)} /></label>
          <button className="primary" disabled={busy || value.trim() === "" || !Number.isFinite(Number(value))} onClick={save}>{busy ? "Saving…" : "Update actual"}</button>
        </div>
      )}
      {msg && <p className={msg.ok ? "okbox" : "error"}>{msg.text}</p>}
      {hist && hist.history.length > 0 && (
        <ol className="phist">
          {[...hist.history].reverse().slice(0, 5).map((h, i) => (
            <li key={i}><span className="muted small">{stamp(h.at)}</span> <b>{fmtValue(h.value, m.unit)}</b>{h.note ? ` · ${h.note}` : ""}</li>
          ))}
        </ol>
      )}
    </div>
  );
}

export function MyGoals({ go, focus, focusType, n, optional }: { go: Nav; focus?: number; focusType?: string; n?: number; optional?: boolean }) {
  const goals = useLoad<Goal[]>("/goals");
  const types = useLoad<GoalType[]>("/goal-types");
  const [details, setDetails] = useState<Record<number, GoalEvidence>>({});
  const [flash, setFlash] = useState<string | null>(null);
  useEffect(() => {
    goals.data?.forEach((g) => api.get<GoalEvidence>(`/goals/${g.id}/evidence`).then((d) => setDetails((s) => ({ ...s, [g.id]: d }))));
  }, [goals.data]);
  // Opened from Home: bring that goal type (or goal) into view and highlight it briefly (once per navigation).
  useEffect(() => {
    const target = focusType ? `type-${focusType}` : focus ? `goal-${focus}` : null;
    if (!target || !goals.data || !types.data) return;
    const find = () => document.getElementById(target);
    if (!find()) return;
    setFlash(target);
    // Smooth scroll first; evidence lists load in afterwards and shift the cards, and a background tab may skip the
    // animation, so check again and jump straight there if the goal is not at the top yet.
    const t1 = setTimeout(() => find()?.scrollIntoView({ behavior: "smooth", block: "start" }), 120);
    const t2 = setTimeout(() => {
      const el = find();
      const room = document.scrollingElement!.scrollHeight - window.innerHeight - window.scrollY;
      if (el && el.getBoundingClientRect().top > 40 && room > 4) el.scrollIntoView({ block: "start" });
    }, 950);
    const t3 = setTimeout(() => setFlash(null), 2800);
    return () => { clearTimeout(t1); clearTimeout(t2); clearTimeout(t3); };
  }, [focus, focusType, n, !!goals.data, !!types.data]);
  const [adding, setAdding] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const all = goals.data ?? [];
  const total = all.filter(agreed).reduce((n, g) => n + g.weight, 0);
  const overall = goals.data ? weightedProgress(goals.data) : null;
  const removeDraft = async (g: Goal) => {
    try { await api.del(`/goals/${g.id}`); setMsg({ ok: true, text: `Draft goal removed: ${g.title}` }); goals.reload(); }
    catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  };
  const card = (g: Goal) => {
    const d = details[g.id];
    const draft = !agreed(g);
    return (
          <section key={g.id} id={`goal-${g.id}`} title={g.title} className={`card goalcard${flash === `goal-${g.id}` ? " flash" : ""}${draft ? " draft" : ""}`}>
            <div className="goalhead">
              <span className={`typechip ${TYPE_KEY[g.category] ?? ""}`}>{g.category}</span>
              <span className="itemweight grow"><b>{g.weight}</b> pts</span>
              {draft ? <><span className="chip grey">Proposed · waiting for your manager</span><button className="linkbtn small" onClick={() => removeDraft(g)}>Remove draft</button></>
                : <>{coverageChip(g.coverage)} {goalChip(g.status)}</>}
            </div>
            <p className="criteria"><span className="muted">Success criteria:</span> {g.success_criteria || "Not set"}</p>
            <GoalProgressBox goal={g} color={typeColor(g.category)} onSaved={goals.reload} />
            <div className="grid evid">
              <div>
                <h3>Jira evidence <small className="muted">{g.linked_jira}</small></h3>
                {d?.jira.length === 0 && <p className="muted small">No Jira issues linked.</p>}
                {d?.jira.map((j) => (
                  <div key={j.link_id} className="evrow">
                    <code>{j.key}</code>
                    <div className="grow"><b>{j.summary}</b>
                      <div className="muted small">{j.status}{j.resolved ? ` ${day(j.resolved)}` : ""} · role: {j.contribution_role}</div>
                      {j.contribution_note && <div className="small">“{j.contribution_note}”</div>}</div>
                  </div>
                ))}
              </div>
              <div>
                <h3>Other contributions <small className="muted">{g.other_evidence}</small></h3>
                {d?.other.length === 0 && <p className="muted small">None yet.</p>}
                {d?.other.map((o) => (
                  <div key={o.id} className="evrow"><span className="src employee_provided">{label(o.evidence_type)}</span><div className="grow">{o.description}</div></div>
                ))}
              </div>
            </div>
          </section>
    );
  };
  return (
    <>
      <PageHead title="My goals" sub={<>{optional ? "Goals are optional for your role · " : ""}Four goal types · {total} points in total{overall != null ? ` · ${overall}% overall progress` : ""} · progress is not a rating</>}
        right={<button onClick={() => go("jira")}>Link Jira work</button>} />
      {goals.error && <p className="error">{goals.error}</p>}
      {msg && <p className={msg.ok ? "okbox" : "error"}>{msg.text}</p>}
      {goals.data && types.data?.map((t) => {
        const mine = all.filter((g) => g.category === t.label);
        const sum = summariseTypes(all, [t.label])[0];
        return (
          <div key={t.key} id={`type-${t.key}`} className={`typegroup${flash === `type-${t.key}` ? " flash" : ""}`}>
            <div className="typehead">
              <h2 className="typetitle"><i style={{ background: typeColor(t.label) }} />{t.label}</h2>
              <span className="typestat"><b>{sum.weight}</b> pts</span>
              <span className="typestat">{sum.pct == null ? "No measured progress yet" : <>Progress <b>{sum.pct}%</b></>}</span>
              <span className="muted small grow">{t.hint}</span>
              <button className="small" onClick={() => { setAdding(adding === t.label ? null : t.label); setMsg(null); }}>{adding === t.label ? "Cancel" : "+ Add goal"}</button>
            </div>
            {adding === t.label && <AddGoalForm type={t} onDone={(text) => { setAdding(null); setMsg({ ok: true, text }); goals.reload(); }} />}
            {mine.length === 0 && adding !== t.label && <p className="muted small typeempty">No {t.label.toLowerCase()} yet.</p>}
            {mine.map(card)}
          </div>
        );
      })}
    </>
  );
}

const agreed = (g: Goal) => g.status !== "draft" && g.status !== "pending_approval";

/** Propose a goal under one type. It is saved as a draft until the manager agrees it in Team reviews. */
function AddGoalForm({ type, onDone }: { type: GoalType; onDone: (text: string) => void }) {
  const [v, setV] = useState({ title: "", criteria: "", weight: "10", label: "", unit: "", start: "", target: "" });
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const measured = v.label.trim() !== "";
  const ok = v.title.trim().length >= 5 && (!measured || (v.start !== "" && v.target !== "" && v.start !== v.target));
  const save = async () => {
    setBusy(true); setErr(null);
    try {
      await api.post("/goals", {
        title: v.title, category: type.label, success_criteria: v.criteria, weight: Number(v.weight) || 0,
        metric: measured ? { label: v.label, unit: v.unit, start: Number(v.start), target: Number(v.target) } : null,
      });
      onDone(`Goal proposed under ${type.label}. It counts toward your progress once your manager agrees it.`);
    } catch (e) { setErr((e as Error).message); }
    setBusy(false);
  };
  return (
    <section className="card addgoal">
      <div className="progressform">
        <label className="grow">Description<input value={v.title} maxLength={200} placeholder={type.key === "customer_success" ? "e.g. Resolve three customer escalations end to end"
          : type.key === "company" ? "e.g. Cut connector setup steps from 12 to 6" : type.key === "own" ? "e.g. Learn to use AI coding tools in my daily setup"
          : "e.g. Work on the HSC App connector settings feature"} onChange={(e) => setV({ ...v, title: e.target.value })} /></label>
        <label>Points<input type="number" min={0} max={100} value={v.weight} style={{ width: 90 }} onChange={(e) => setV({ ...v, weight: e.target.value })} /></label>
      </div>
      <div className="progressform">
        <label className="grow">Success criteria (optional)<input value={v.criteria} maxLength={500} placeholder="What does done look like?" onChange={(e) => setV({ ...v, criteria: e.target.value })} /></label>
      </div>
      <div className="progressform">
        <label className="grow">Measure (optional)<input value={v.label} maxLength={80} placeholder="e.g. Escalations resolved" onChange={(e) => setV({ ...v, label: e.target.value })} /></label>
        <label>Unit<input value={v.unit} maxLength={12} placeholder="%, min" style={{ width: 80 }} onChange={(e) => setV({ ...v, unit: e.target.value })} /></label>
        <label>Baseline<input type="number" step="any" value={v.start} style={{ width: 100 }} onChange={(e) => setV({ ...v, start: e.target.value })} /></label>
        <label>Target<input type="number" step="any" value={v.target} style={{ width: 100 }} onChange={(e) => setV({ ...v, target: e.target.value })} /></label>
      </div>
      {err && <p className="error">{err}</p>}
      <div className="row right">
        <span className="muted small grow">Saved as a draft. Your manager agrees it (and can change the target) in Team reviews.</span>
        <button className="primary" disabled={!ok || busy} onClick={save}>{busy ? "Saving…" : "Propose goal"}</button>
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- Jira evidence

export function JiraEvidence({ jira, focus, addOther, onChanged }: { jira: Jira; focus?: string; addOther?: boolean; onChanged: () => void }) {
  const goals = useLoad<Goal[]>("/goals");
  const [selected, setSelected] = useState<string | null>(focus ?? null);
  const [form, setForm] = useState<{ goal: number; role: string; note: string }>({ goal: 0, role: "implementer", note: "" });
  const [other, setOther] = useState<{ open: boolean; goal: number; type: string; text: string }>({ open: !!addOther, goal: 0, type: "mentoring", text: "" });
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => { if (!jira.data && !jira.busy) jira.refresh(); }, []);
  useEffect(() => { if (focus) setSelected(focus); }, [focus]);
  useEffect(() => { if (addOther) setOther((o) => ({ ...o, open: true })); }, [addOther]);

  const issues = jira.data?.issues ?? [];
  const issue = issues.find((i) => i.key === selected) ?? null;
  const g = goals.data ?? [];

  // Prefill the form whenever a different issue is picked.
  useEffect(() => {
    if (!issue || issue.linked_goal_id) return;
    // A sensible starting role from how you worked on the issue; you can change it.
    const how = issue.involvement ?? [];
    const role = how.includes("assignee") || how.includes("past_assignee") || how.includes("logged_work") ? "implementer"
      : how.includes("reporter") ? "owner" : how.includes("changed_status") ? "coordinator" : "reviewer";
    setForm({ goal: issue.suggested_goal_id ?? g[0]?.id ?? 0, role, note: "" });
  }, [selected, goals.data]);
  useEffect(() => { if (!other.goal && g[0]) setOther((o) => ({ ...o, goal: g[0].id })); }, [goals.data]);

  const done = async (text: string) => {
    setMessage({ ok: true, text });
    await jira.refresh();
    goals.reload();
    onChanged();
  };
  const fail = (e: unknown) => setMessage({ ok: false, text: (e as Error).message });

  const link = async () => {
    if (!issue) return;
    setBusy(true);
    try {
      await api.post(`/goals/${form.goal}/jira-links`, { issue_key: issue.key, contribution_role: form.role, contribution_note: form.note });
      await done(`Linked ${issue.key} to goal ${goalNo(g, form.goal)}.`);
    } catch (e) { fail(e); }
    setBusy(false);
  };
  const unlink = async () => {
    if (!issue?.link_id) return;
    setBusy(true);
    try { await api.del(`/goal-jira-links/${issue.link_id}`); await done(`Removed the link for ${issue.key}.`); } catch (e) { fail(e); }
    setBusy(false);
  };
  const addEvidence = async () => {
    setBusy(true);
    try {
      await api.post(`/goals/${other.goal}/evidence`, { evidence_type: other.type, description: other.text });
      setOther({ ...other, open: false, text: "" });
      await done(`Added a ${label(other.type).toLowerCase()} contribution to goal ${goalNo(g, other.goal)}.`);
    } catch (e) { fail(e); }
    setBusy(false);
  };

  const flagged = issues.filter((i) => i.flagged);
  const linkCell = (i: Issue) => {
    if (i.flagged) return <button disabled>Link</button>;
    if (i.linked_goal_id) return <span className="chip ok">Linked</span>;
    if (i.key === selected) return <span className="chip amberchip">Linking…</span>;
    return <button onClick={(e) => { e.stopPropagation(); setSelected(i.key); setMessage(null); }}>Link</button>;
  };
  const goalCell = (i: Issue) => {
    if (i.flagged) return <span className="chip bad">Flagged</span>;
    if (i.linked_goal_id) return <>Goal {goalNo(g, i.linked_goal_id)}</>;
    const n = goalNo(g, i.suggested_goal_id);
    return n ? <span className="chip violet" title="Suggested by keyword match. You choose the goal.">Goal {n}</span> : <span className="muted">—</span>;
  };

  return (
    <>
      <PageHead title="Link Jira work to goals"
        sub={<>Mock Jira adapter · synthetic project CONN · read-only · last refreshed {stamp(jira.data?.refreshed_at)}</>}
        right={<button onClick={() => jira.refresh()} disabled={jira.busy}>{jira.busy ? "Refreshing…" : "↻ Refresh Jira evidence"}</button>} />
      <div className="querybar">
        <span className="muted">Query</span><code className="jql">{jira.data?.jql ?? "…"}</code>
        {jira.data?.query_note && <span className="small querynote">{jira.data.query_note}</span>}
        <span className="muted small right">Any issue you worked on, even if it now sits with another team · allowlisted fields only · issues you cannot see in Jira never appear</span>
      </div>
      {jira.error && <p className="error">{jira.error}</p>}
      {jira.data && !jira.data.available && <p className="warnbox">{jira.data.reason}</p>}

      <div className="grid jira">
        <section className="card">
          <h2>Candidate issues <small>You confirm every link; nothing is attached automatically</small></h2>
          <table className="issues">
            <thead><tr><th>Key</th><th>Issue</th><th>Status</th><th>Resolved</th><th>Suggested goal</th><th>Link</th></tr></thead>
            <tbody>
              {issues.map((i) => (
                <tr key={i.key} className={`clickable ${i.key === selected ? "sel" : ""}`} onClick={() => { setSelected(i.key); setMessage(null); }}>
                  <td><code>{i.key}</code></td>
                  <td><b>{i.summary}</b><div className="muted small">{i.issue_type} · {i.relation}</div></td>
                  <td>{statusChip(i.status)}</td>
                  <td className="nowrap">{day(i.resolved)}</td>
                  <td>{goalCell(i)}</td>
                  <td>{linkCell(i)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {flagged.map((i) => (
            <p key={i.key} className="warnbox"><b>{i.key} flagged.</b> Its description contains instruction-like text. It is treated as data and never sent to the model as an instruction.</p>
          ))}
        </section>

        <div>
          <section className="card">
            {!issue && <><h2>Link an issue</h2><p className="muted">Pick an issue on the left to link it to one of your goals.</p></>}
            {issue && <h2>{issue.linked_goal_id ? "Linked" : "Link"} {issue.key} <small>Jira snapshot · fetched {stamp(jira.data?.refreshed_at)}</small></h2>}
            {issue?.flagged && <p className="warnbox">{issue.flagged} It cannot be linked.</p>}
            {issue && issue.linked_goal_id && (
              <>
                <p><b>{issue.summary}</b></p>
                <dl className="facts">
                  <dt>Goal</dt><dd>{goalNo(g, issue.linked_goal_id)} · {g.find((x) => x.id === issue.linked_goal_id)?.title}</dd>
                  <dt>Your role</dt><dd>{label(issue.contribution_role ?? "")}</dd>
                  <dt>What changed</dt><dd>{issue.contribution_note || <span className="muted">No note</span>}</dd>
                </dl>
                <button onClick={unlink} disabled={busy}>Remove link</button>
              </>
            )}
            {issue && !issue.flagged && !issue.linked_goal_id && (
              <div className="form">
                <p className="small"><b>{issue.summary}</b><br /><span className="muted">{issue.issue_type} · {issue.status} · {issue.relation}</span></p>
                <label>Goal
                  <select value={form.goal} onChange={(e) => setForm({ ...form, goal: Number(e.target.value) })}>
                    {g.map((x, n) => <option key={x.id} value={x.id}>{n + 1} · {x.title}{x.id === issue.suggested_goal_id ? " (suggested)" : ""}</option>)}
                  </select>
                </label>
                <label>Your role</label>
                <div className="chips">
                  {ROLES.map((r) => <button key={r} className={`rolechip ${form.role === r ? "on" : ""}`} onClick={() => setForm({ ...form, role: r })}>{label(r)}</button>)}
                </div>
                <label>What changed (in your words)
                  <textarea value={form.note} maxLength={2000} placeholder="For example: added back-off for 429s; 4 new tests cover it."
                    onChange={(e) => setForm({ ...form, note: e.target.value })} />
                </label>
                <p className="muted small">Done in Jira does not prove impact. Describe what changed and who else contributed.</p>
                <div className="row">
                  <button className="primary" onClick={link} disabled={busy || !form.goal}>Link evidence</button>
                  <button onClick={() => setSelected(null)}>Cancel</button>
                </div>
              </div>
            )}
            {message && <p className={message.ok ? "okbox" : "error"}>{message.text}</p>}
          </section>

          <section className="card">
            <h2>Other evidence</h2>
            <p className="muted small">Mentoring, design work, talks and anything Jira does not show.</p>
            {!other.open && <button onClick={() => setOther({ ...other, open: true })}>+ Add a non-Jira contribution</button>}
            {other.open && (
              <div className="form">
                <label>Goal
                  <select value={other.goal} onChange={(e) => setOther({ ...other, goal: Number(e.target.value) })}>
                    {g.map((x, n) => <option key={x.id} value={x.id}>{n + 1} · {x.title}</option>)}
                  </select>
                </label>
                <label>Type
                  <select value={other.type} onChange={(e) => setOther({ ...other, type: e.target.value })}>
                    {EVIDENCE_TYPES.map((t) => <option key={t} value={t}>{label(t)}</option>)}
                  </select>
                </label>
                <label>What you did
                  <textarea value={other.text} maxLength={2000} onChange={(e) => setOther({ ...other, text: e.target.value })} />
                </label>
                <div className="row">
                  <button className="primary" onClick={addEvidence} disabled={busy || !other.text.trim()}>Add contribution</button>
                  <button onClick={() => setOther({ ...other, open: false })}>Cancel</button>
                </div>
              </div>
            )}
          </section>

          <section className="card notes">
            <p>✓ BeOnTrack reads Jira; it never creates, edits or comments on issues</p>
            <p>✓ Assignee is not proof of sole contribution</p>
            <p>✓ No score from ticket counts or story points</p>
          </section>
        </div>
      </div>
    </>
  );
}

// ---------------------------------------------------------------- Self-appraisal

type WorkItem = { link_id: number; goal_id: number; goal: string; category: string; key: string; summary: string; issue_type: string | null;
  status: string | null; resolved: string | null; contribution_role: string; contribution_note: string; description: string | null;
  source: "ai" | "rules" | "employee" | null; flagged: boolean };
type WorkItems = { locked: boolean; items: WorkItem[]; described?: number; note?: string | null };
const SOURCE_LABEL: Record<string, [string, string]> = { ai: ["AI draft", "ai"], rules: ["Fixed rules", "rules"], employee: ["Your words", "mine"] };

/** Step 1: a 1-2 line description of each linked Jira issue, drafted by the AI and edited by the employee. */
function DescribeWork({ onChanged }: { onChanged: () => void }) {
  const work = useLoad<WorkItems>("/appraisals/work-items");
  const [data, setData] = useState<WorkItems | null>(null);
  const [editing, setEditing] = useState<{ id: number; text: string } | null>(null);
  const [busy, setBusy] = useState<number | "all" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  useEffect(() => { if (work.data) setData(work.data); }, [work.data]);
  const items = data?.items ?? [];
  const locked = !!data?.locked;
  const usable = items.filter((i) => !i.flagged);
  const done = usable.filter((i) => i.description).length;
  const describe = async (ids?: number[]) => {
    setBusy(ids ? ids[0] : "all"); setError(null);
    try { const r = await api.post<WorkItems>("/appraisals/work-items/describe", ids ? { link_ids: ids } : {}); setData(r); setNote(r.note ?? null); onChanged(); }
    catch (e) { setError((e as Error).message); }
    setBusy(null);
  };
  const save = async () => {
    if (!editing) return;
    setBusy(editing.id); setError(null);
    try {
      const it = await api.put<WorkItem>(`/appraisals/work-items/${editing.id}`, { description: editing.text });
      setData((d) => d && { ...d, items: d.items.map((x) => (x.link_id === it.link_id ? it : x)) });
      setEditing(null); onChanged();
    } catch (e) { setError((e as Error).message); }
    setBusy(null);
  };
  const groups: [string, WorkItem[]][] = [];
  items.forEach((i) => { const g = groups.find(([t]) => t === i.goal); if (g) g[1].push(i); else groups.push([i.goal, [i]]); });
  return (
    <section className="card">
      <div className="row">
        <h2>1 · Describe your work <small className="muted">{work.data ? `${done} of ${usable.length} Jira issues described` : ""}</small></h2>
        {!locked && usable.length > done && <button className="ai right" onClick={() => describe()} disabled={busy !== null}>
          {busy === "all" ? "Writing…" : `✦ Describe ${usable.length - done} with AI`}</button>}
      </div>
      <p className="muted small">One or two lines per Jira issue, in your words. The AI drafts them from the issue's summary, status and your contribution role and note (never the Jira description text); edit anything before you draft the appraisal.</p>
      {work.error && <p className="error">{work.error}</p>}
      {error && <p className="error">{error}</p>}
      {note && <p className="muted small">{note}</p>}
      {work.data && items.length === 0 && <p className="muted">No Jira issues are linked to your agreed goals yet. Link your work on Jira evidence first.</p>}
      {groups.map(([goal, list]) => (
        <div key={goal} className="wd-goal">
          <h3>{goal}</h3>
          {list.map((i) => {
            const isEditing = editing?.id === i.link_id;
            const src = i.source ? SOURCE_LABEL[i.source] : null;
            return (
              <div key={i.link_id} className={`wd-item ${i.flagged ? "flagged" : ""}`}>
                <div className="wd-head">
                  <code>{i.key}</code><b className="grow">{i.summary}</b>
                  <span className="muted small">{i.issue_type} · {i.status} · {i.contribution_role}</span>
                </div>
                {i.flagged && <p className="muted small">⚠ Kept out of the AI: this issue's Jira text looks like an instruction. It is not used in the appraisal draft.</p>}
                {isEditing ? (
                  <div className="wd-edit">
                    <textarea value={editing.text} maxLength={300} rows={2} autoFocus onChange={(e) => setEditing({ id: i.link_id, text: e.target.value })} />
                    <div className="row"><span className="muted small">{editing.text.length}/300 · 1–2 lines</span>
                      <button className="right" onClick={() => setEditing(null)}>Cancel</button>
                      <button className="primary" onClick={save} disabled={busy === i.link_id}>{busy === i.link_id ? "Saving…" : "Save"}</button></div>
                  </div>
                ) : !i.flagged && (
                  <div className="wd-desc">
                    {i.description ? <p>{i.description}</p> : <p className="muted">No description yet.</p>}
                    <div className="row">
                      {src && <span className={`wd-src ${src[1]}`}>{src[0]}</span>}
                      {!locked && <>
                        <button className="linkbtn small right" onClick={() => setEditing({ id: i.link_id, text: i.description ?? "" })}>✎ {i.description ? "Edit" : "Write"}</button>
                        <button className="linkbtn small" onClick={() => describe([i.link_id])} disabled={busy !== null}>{busy === i.link_id ? "Writing…" : i.description ? "✦ Rewrite" : "✦ Draft with AI"}</button>
                      </>}
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      ))}
      {locked && <p className="muted small">Your self-appraisal is submitted, so these descriptions are locked.</p>}
    </section>
  );
}

export function SelfAppraisal({ optional }: { optional?: boolean }) {
  const mine = useLoad<{ appraisal: Appraisal | null }>("/appraisals/mine");
  const goals = useLoad<Goal[]>("/goals");
  const noGoals = !!goals.data && !goals.data.some(isAgreed);
  const [ap, setAp] = useState<Appraisal | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [stale, setStale] = useState(false);  // descriptions changed since the last draft
  useEffect(() => { if (mine.data) setAp(mine.data.appraisal); }, [mine.data]);
  const draft = async () => {
    setBusy(true);
    setError(null);
    try { setAp(await api.post<Appraisal>("/appraisals/draft")); setStale(false); } catch (e) { setError((e as Error).message); }
    setBusy(false);
  };
  const submit = async () => {
    if (!ap) return;
    try { setAp(await api.post<Appraisal>(`/appraisals/${ap.id}/submit`)); } catch (e) { setError((e as Error).message); }
  };
  return (
    <>
      <PageHead title="Self-appraisal" sub={ap ? <>{ap.cycle.replace("-", " ")} · {label(ap.status)} · version {ap.version}</> : "Not started yet"} />
      {noGoals && !ap && (
        <section className="card"><p className="muted">{optional
          ? "A self-appraisal is optional for your role, and you have no goals this cycle. If you add a goal on My goals, you can draft one from your evidence here."
          : "You have no agreed goals yet, so there is nothing to appraise. Agree your goals with your manager first."}</p></section>
      )}
      {!(noGoals && !ap) && <DescribeWork onChanged={() => setStale(true)} />}
      {!(noGoals && !ap) && <section className="card">
        <div className="row"><h2>2 · Draft your appraisal</h2>
          <button className="ai right" onClick={draft} disabled={busy || ap?.status === "submitted"}>{busy ? "Drafting…" : ap ? "✦ Redraft from my evidence" : "✦ Draft from my evidence"}</button></div>
        <p className="muted small">The draft uses your goals, linked Jira issues with your descriptions, and your other contributions. Every claim shows its source.</p>
        {stale && ap && ap.status !== "submitted" && <p className="wd-stale">You changed descriptions since this draft. Redraft to use them.</p>}
        {error && <p className="error">{error}</p>}
        {ap?.goals.map((g) => (
          <div key={g.goal_id} className="goalblock">
            <h3>{g.title} <span className="chip info">{label(g.outcome)}</span> <small className="muted">{g.weight} pts</small></h3>
            {g.claims.length === 0 && <p className="muted">No claims yet.</p>}
            {g.claims.map((c, i) => (
              <div key={i} className="claim">
                {c.text}
                <div className="small">
                  {c.evidence_refs.map((r) => <code key={r}>{r}</code>)}
                  <span className={`src ${c.source_type}`}>{label(c.source_type)}</span>
                  {c.label === "unverified" && <span className="chip warn">Unverified</span>}
                </div>
              </div>
            ))}
          </div>
        ))}
        {ap && ap.status !== "submitted" && <button className="primary" onClick={submit}>Submit self-appraisal</button>}
        <p className="muted small">Outcome labels come from fixed rules, not the AI. You own this text; submitting locks a version.</p>
      </section>}
    </>
  );
}

// ---------------------------------------------------------------- History

export function History() {
  const acts = useLoad<Activity[]>("/users/me/activity");
  const byDay: [string, (Activity & { times: number })[]][] = [];
  acts.data?.filter((a) => a.action !== "auth.demo_login").forEach((a) => {
    const d = a.at.slice(0, 10);
    const last = byDay[byDay.length - 1];
    const prev = last?.[0] === d ? last[1][last[1].length - 1] : undefined;
    if (prev && prev.action === "jira.refresh" && a.action === "jira.refresh") { prev.times += 1; return; }  // collapse repeated refreshes
    if (last && last[0] === d) last[1].push({ ...a, times: 1 }); else byDay.push([d, [{ ...a, times: 1 }]]);
  });
  return (
    <>
      <PageHead title="History" sub="Your own activity in BeOnTrack, from the audit log. Only you and authorised admins can see it." />
      <section className="card">
        {acts.error && <p className="error">{acts.error}</p>}
        {byDay.length === 0 && acts.data && <p className="muted">No activity yet.</p>}
        {byDay.map(([d, items]) => (
          <div key={d} className="histday">
            <h3>{longDay(d)}</h3>
            {items.map((a, i) => (
              <div key={i} className="histrow">
                <span className="muted small time">{stamp(a.at).split(" ").pop()}</span>
                <span className="grow">{a.text}{a.times > 1 && <span className="muted"> · {a.times} times</span>}{a.goal && <span className="muted"> · {a.goal}</span>}</span>
              </div>
            ))}
          </div>
        ))}
      </section>
    </>
  );
}
