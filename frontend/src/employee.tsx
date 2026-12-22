// Employee screens: Home, My goals, Jira evidence, Self-appraisal and History (mockups v2.1).
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api, type Activity, type AgentTrace, type Appraisal, type Coach, type Cycle, type Goal, type GoalEvidence, type GoalType, type Issue, type JiraResult, type Me, type ProgressHistory } from "./api";
import { Legend, Ring, SERIES, TRACK, fmtValue, tint, useCountUp, weightedProgress } from "./charts";
import { PageHead, day, daysBetween, fullDay, label, longDay, stamp, statusChip, useLoad } from "./ui";

export type Nav = (tab: string, opts?: { issue?: string; goal?: number; type?: string; appraisal?: number }) => void;
export type Jira = { data: JiraResult | null; busy: boolean; error: string | null; refresh: (jql?: string) => Promise<void>; reset: () => void };

/** What you did on an issue; several can be picked. */
const ROLES: [string, string][] = [["development", "Development"], ["qa_validation", "QA validation"], ["implementation", "Implementation"], ["db_changes", "DB changes"],
  ["design_impl", "Design implementation"], ["pr_review", "PR review"], ["pr_merge", "PR merge"], ["others", "Others"]];
const roleLabel = (keys: string[] | undefined | null, fallback?: string | null) => (keys?.length ? keys : fallback ? [fallback] : []).map((k) => ROLES.find((r) => r[0] === k)?.[1] ?? label(k)).join(", ");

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

/** The effort a person put into an issue: only High, Medium or Low (never hours or a score). Worked out by the effort skill. */
export function EffortLevel({ level, basis }: { level?: string | null; basis?: string | null }) {
  if (!level) return <span className="muted">—</span>;
  const text = level === "high" ? "High" : level === "medium" ? "Medium" : "Low";
  return <span className={`effortlvl ${level}`} title={`Effort taken: ${text}${basis ? `. Worked out from ${basis}.` : ""}`}>{text}</span>;
}

/** The manager's decision on a linked Jira issue. */
export function ApprovalChip({ status, comment }: { status?: string | null; comment?: string | null }) {
  const s = status ?? "not_sent";
  const [text, cls] = s === "approved" ? ["Approved", "ok"] : s === "changes_requested" ? ["Request changes", "bad"] : s === "rejected" ? ["Rejected", "bad"] : s === "pending" ? ["Pending", "amberchip"] : ["Not sent", "grey"];
  return <span className={`chip ${cls}`} title={comment || undefined}>{text}</span>;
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
    </section>
  );

  return (
    <>
      <PageHead
        title={`${greeting}, ${me.name.split(" ")[0]}`}
        sub={cycle && <>{longDay(cycle.today)} · {cycle.label} self-appraisal window {windowText(cycle)}</>}
        right={cycle && <span className="pill">{cycle.type === "ANNUAL" ? cycle.label : `${cycle.label} · FY ${cycle.code.slice(-4)}`}</span>}
      />
      <ReopenedNotice onChanged={() => { goals.reload(); jira.refresh(); }} />
      <GoalBand goals={g} loaded={!!goals.data} go={go} optional={!!me.goals_optional} />
      <StatTiles goals={g} jira={jira.data?.issues ?? null} today={cycle?.today ?? null} ap={ap ?? null} loaded={!!goals.data && !!mine.data}
        optional={!!me.goals_optional && !g.some(isAgreed)}
        windowClose={cycle?.window_close} onOpen={go} />

      {/* Stay on track | this week's work with a vertical cycle timeline, so both columns end at about the same height */}
      <div className="grid homeb">
        <CoachCard go={go} today={cycle?.today} />
        <div className="sidecol"><div className="sideinner">{weekCard}{cycle && <Timeline cycle={cycle} vertical goals={g} ap={ap ?? null} />}</div></div>
      </div>
    </>
  );
}

const REMINDER_ICON: Record<string, string> = { link: "⛓", appraisal: "✎", at_risk: "!", stale: "◷", clarification: "?", progress: "▰" };

/** "open until 8 January 2027", "opens 4 January 2027" or "closed on 9 October 2026", from the cycle's window and today. */
export function windowText(c: Cycle): string {
  if (c.today > c.window_close) return `closed on ${fullDay(c.window_close)}`;
  if (c.today < c.window_open) return `opens ${fullDay(c.window_open)}`;
  return `open until ${fullDay(c.window_close)}`;
}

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
      <h2>➚ Stay on track <span className="pill sm">{s.closed ? "Cycle closed" : `${s.days_left} days left`}</span></h2>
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
            <button onClick={() => go(r.action.tab, { issue: r.action.issue })}>{r.action.label}</button>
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
export const TYPE_ORDER = ["Customer Success", "Organization Goals", "Personal Goals", "Future Goals"];
/** Goal type label -> CSS key for its tag. */
export const TYPE_KEY: Record<string, string> = {
  "Customer Success": "customer_success", "Organization Goals": "company", "Personal Goals": "own", "Future Goals": "future",
};
/** Each goal type always wears the same colour: bars, rings, tables and My goals. */
const COLOR_ORDER = [...TYPE_ORDER, "Individual Goals", "Future Focus", "Organisational Goals"];  // goal types on a person's own sheet get their own colours too
export const typeColor = (label: string) => SERIES[COLOR_ORDER.indexOf(label)] ?? SERIES[6];
export const isAgreed = (g: Goal) => g.status !== "draft" && g.status !== "pending_approval" && g.status !== "rejected";

export type TypeSummary = { label: string; key: string; weight: number; pct: number | null; jira: number; jiraDone: number; goals: Goal[] };

/** Agreed goals rolled up by type: total weight, weighted progress, and evidence counts. */
/** One goal's progress: its measured target when it has one, else the share of its linked Jira issues that are done (live, as Jira changes), else 0 (an empty bar). */
export const goalPct = (g: Goal): number => (g.metric ? g.metric.pct : g.linked_jira > 0 ? Math.round((100 * (g.linked_jira_done ?? 0)) / g.linked_jira) : 0);
/** Progress of agreed goals, weighted by weightage; null when there are none. */
export function liveProgress(goals: Goal[]): number | null {
  const a = goals.filter(isAgreed);
  const w = a.reduce((n, g) => n + g.weight, 0);
  return a.length ? Math.round(w ? a.reduce((n, g) => n + g.weight * goalPct(g), 0) / w : a.reduce((n, g) => n + goalPct(g), 0) / a.length) : null;
}
/** The goal types a person has agreed goals under (their own sheet's types), in the order they appear; the company types when there are none. */
const typeLabelsOf = (goals: Goal[]): string[] => {
  const seen: string[] = [];
  goals.filter(isAgreed).forEach((g) => { if (!seen.includes(g.category)) seen.push(g.category); });
  return seen.length ? seen : TYPE_ORDER;
};
export function summariseTypes(goals: Goal[], labels: string[] = typeLabelsOf(goals)): TypeSummary[] {
  return labels.map((label) => {
    const mine = goals.filter((g) => g.category === label && isAgreed(g));
    return { label, key: TYPE_KEY[label] ?? label, goals: mine, weight: mine.reduce((n, g) => n + g.weight, 0), pct: liveProgress(mine),
             jira: mine.reduce((n, g) => n + g.linked_jira, 0), jiraDone: mine.reduce((n, g) => n + (g.linked_jira_done ?? 0), 0) };
  });
}

/**
 * Goal progress by type: one line per goal type (name, actual weightage, bar, %). The bar's length is the type's
 * weight (the heaviest type spans the full width) and its fill is progress to target. A click opens that type on My goals.
 */
function GoalBand({ goals, loaded, go, optional }: { goals: Goal[]; loaded: boolean; go: Nav; optional?: boolean }) {
  const overall = liveProgress(goals);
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
        {types.map((t) => (<div key={t.key} className="goaltype">
          <button className="goalrow" onClick={() => go("goals", { type: t.key })}
            title={t.goals.length ? t.goals.map((g) => `• ${g.metric?.label ?? g.title}: ${g.metric ? `${g.metric.pct}%` : "no target"} (${g.weight} weightage)`).join("\n") : "No agreed goals of this type yet"}
            aria-label={`${t.label}. ${t.weight} weightage. ${t.pct == null ? "No measured progress yet" : `${t.pct}% of target`}. Open in My goals`}>
            <span className="gtype"><i style={{ background: typeColor(t.label) }} />{t.label}</span>
            <span className="gweight">{t.weight}<small> weightage</small></span>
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
          {t.goals.map((g) => { const p = goalPct(g); return (
            <div key={g.id} className="goalrow goalsub" title={`${g.title}\n${g.metric ? `${g.metric.pct}% of target` : g.linked_jira ? `${g.linked_jira_done ?? 0} of ${g.linked_jira} linked Jira issues done` : "No target and no Jira linked yet"}`}>
              <span className="gsubname">{g.title}</span>
              <span className="gweight">{g.weight}<small> weightage</small></span>
              <span className="gbar"><span className="gtrack gfull">{p > 0 && <i style={{ width: shown ? `${Math.max(p, 2)}%` : 0, background: typeColor(t.label) }} />}</span></span>
              <span className="gpct">{p}%</span>
              <span />
            </div>); })}
        </div>))}
      </div>
    </section>
  );
}

function StatTiles({ goals, jira, today, ap, loaded, windowClose, onOpen, optional }: {
  goals: Goal[]; jira: Issue[] | null; today: string | null; ap: Appraisal | null; loaded: boolean; windowClose?: string; onOpen: Nav;
  optional?: boolean;  // goals and the self-appraisal are optional (executives with no goals)
}) {
  const jiraCount = goals.reduce((n, x) => n + x.linked_jira, 0);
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
        <div className="stattext"><span>Jira issues linked</span><b>{nJira}</b><small>{jiraDone} done · {jiraCount - jiraDone} in progress · {goals.reduce((n, x) => n + (x.linked_jira_approved ?? 0), 0)} approved by your manager</small></div>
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

/** How far the person is on each milestone: from their own goals, activity and appraisal, not from the calendar.
 *  Returns 0-100, or null for a milestone this screen does not know (then the calendar is used). */
function milestoneProgress(label: string, goals: Goal[], ap: Appraisal | null): number | null {
  const agreedGoals = goals.filter(isAgreed);
  switch (label.toLowerCase()) {
    case "goals agreed": return agreedGoals.length === 0 ? (goals.length > 0 ? 40 : 0) : goals.length > agreedGoals.length ? 70 : 100;
    case "check-in": return agreedGoals.some((x) => x.metric?.recorded || x.linked_jira > 0) ? 100 : 0;
    case "self-appraisal": return !ap ? 0 : ap.status === "submitted" ? 100 : 50;
    case "manager review": return ap && ["reviewed", "acknowledged"].includes(ap.status) ? 100 : 0;
    case "acknowledge": return ap?.status === "acknowledged" ? 100 : 0;
    default: return null;
  }
}

function Timeline({ cycle, vertical, goals, ap }: { cycle: Cycle; vertical?: boolean; goals: Goal[]; ap: Appraisal | null }) {
  return (
    <section className="card">
      <h2>Cycle timeline <small>Dates set by HR for {cycle.code.replace("-", " ")} · bars show your progress</small></h2>
      <div className={`timeline${vertical ? " vertical" : ""}`}>
        {cycle.milestones.map((m) => {
          const end = m.end ?? m.date;
          const late = daysBetween(end, cycle.today) > 0;      // the date has passed
          const started = daysBetween(m.date, cycle.today) >= 0;
          const mine = milestoneProgress(m.label, goals, ap);
          const pct = mine ?? (late ? 100 : started ? Math.max(8, Math.round((100 * daysBetween(m.date, cycle.today)) / Math.max(1, daysBetween(m.date, end)))) : 0);
          const done = pct >= 100;
          return (
            <div key={m.label} className="milestone">
              <div className="bar"><i className={done ? "done" : "now"} style={{ width: `${pct}%` }} /></div>
              <b>{m.label}</b>
              <span className="muted small">{m.by ? "by " : ""}{day(m.date)}{m.end ? ` – ${day(m.end)}` : ""}
                {mine != null && <> · {done ? "Done" : pct > 0 ? "In progress" : late ? "Overdue" : "Not started"}</>}</span>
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

/** A goal that needs the employee: the manager changed its weightage (not yet acknowledged), or sent a proposed goal back for resubmission. */
export const needsEmployee = (g: Goal) => !!g.manager_change || g.status === "rejected" || (g.awaiting === "employee" && (g.status === "draft" || g.status === "pending_approval"));

export function MyGoals({ go, focus, focusType, n, optional, onChanged }: { go: Nav; focus?: number; focusType?: string; n?: number; optional?: boolean; onChanged?: () => void }) {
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
  // Goals start closed; the arrow on a goal (or Expand all) opens it. Opening a goal from Home opens that goal (or every goal of that type).
  const [open, setOpen] = useState<Set<number>>(new Set());
  // Proposed goals the manager sent back: the employee reviews the recommended weightage and resubmits.
  const [resub, setResub] = useState<Record<number, string>>({});
  const resubmit = async (g: Goal) => {
    try {
      await api.post(`/goals/${g.id}/resubmit`, { weight: Number(resub[g.id] ?? g.recommended_weight ?? g.weight) });
      setMsg({ ok: true, text: `Resubmitted “${g.success_criteria || g.title}” to your manager with weightage ${resub[g.id] ?? g.recommended_weight ?? g.weight}.` });
      goals.reload(); onChanged?.();
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  };
  const seen = async (g: Goal) => {
    try { await api.post(`/goals/${g.id}/change-seen`); goals.reload(); onChanged?.(); } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  };
  // Deleting a goal needs your manager's approval; if your manager asks to delete one, you approve or decline it here.
  const [delAsk, setDelAsk] = useState<{ id: number; text: string } | null>(null);
  // Editing a goal: free before your manager has agreed it; an agreed goal changes only after your manager approves, so it needs a reason.
  const [editG, setEditG] = useState<{ id: number; title: string; criteria: string; weight: string; reason: string } | null>(null);
  const saveEdit = async (g: Goal) => {
    if (!editG) return;
    try {
      const body: Record<string, unknown> = {};
      if (editG.title.trim() !== g.title) body.title = editG.title.trim();
      if (editG.criteria.trim() !== (g.success_criteria ?? "")) body.success_criteria = editG.criteria.trim();
      if (Number(editG.weight) !== g.weight) body.weight = Number(editG.weight);
      if (agreed(g)) body.reason = editG.reason.trim();
      const r = await api.put<{ needs_approval: boolean }>(`/goals/${g.id}`, body);
      setMsg({ ok: true, text: r.needs_approval ? "Sent to your manager. The goal changes only if they approve it." : "Goal updated." });
      setEditG(null); goals.reload(); onChanged?.();
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  };
  const delCall = async (path: string, body: unknown, done: string) => {
    try { await api.post(path, body); setMsg({ ok: true, text: done }); setDelAsk(null); goals.reload(); onChanged?.(); }
    catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  };
  const toggle = (id: number) => setOpen((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  useEffect(() => {
    if (!goals.data || (!focus && !focusType)) return;
    const ids = goals.data.filter((g) => (focus ? g.id === focus : TYPE_KEY[g.category] === focusType)).map((g) => g.id);
    setOpen((s) => new Set([...s, ...ids]));
  }, [focus, focusType, n, !!goals.data]);
  const [adding, setAdding] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const all = goals.data ?? [];
  const total = all.filter(agreed).reduce((n, g) => n + g.weight, 0);
  const limit = all[0]?.weightage_limit ?? 80;                                   // the most all goal types may add up to
  const used = all.filter((g) => g.status !== "closed" && g.status !== "rejected").reduce((n, g) => n + g.weight, 0);  // proposed and agreed goals both count
  const overall = goals.data ? liveProgress(goals.data) : null;
  const removeDraft = async (g: Goal) => {
    try { await api.del(`/goals/${g.id}`); setMsg({ ok: true, text: `Draft goal removed: ${g.title}` }); goals.reload(); }
    catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  };
  const card = (g: Goal) => {
    const d = details[g.id];
    const draft = !agreed(g);
    const isOpen = open.has(g.id);
    return (
          <section key={g.id} id={`goal-${g.id}`} title={g.title} className={`card goalcard${flash === `goal-${g.id}` ? " flash" : ""}${draft ? " draft" : ""}${needsEmployee(g) ? " attention" : ""}${isOpen ? " open" : " closed"}`}>
            <div className="goalhead" role="button" tabIndex={0} aria-expanded={isOpen} onClick={() => toggle(g.id)}
              onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(g.id); } }}>
              <span className="goaltoggle" aria-hidden>{isOpen ? "▾" : "▸"}</span>
              <span className={`typechip ${TYPE_KEY[g.category] ?? ""}`}>{g.category}</span>
              {!isOpen && <span className="goalline grow">{g.success_criteria || g.title}</span>}
              {needsEmployee(g) && <span className="attnflag" title="Your manager changed this goal">{g.status === "rejected" ? "Rejected by your manager" : g.awaiting === "employee" && !g.manager_change ? "Needs your resubmission" : "Changed by your manager"}</span>}
              {g.delete_request?.by === "employee" && <span className="chip grey" title={g.delete_request.reason ?? undefined}>Deletion requested · waiting for your manager</span>}
              {g.manager_change && <span className="chip amberchip" title={g.manager_change.reason}>Manager changed weightage {g.manager_change.from} → {g.manager_change.to}</span>}
              <span className={`itemweight${isOpen ? " grow" : ""}`}><b>{g.weight}</b> weightage</span>
              {g.status === "rejected" ? <><span className="chip bad">Rejected by your manager</span><button className="linkbtn small danger" onClick={(e) => { e.stopPropagation(); removeDraft(g); }}>Delete</button></>
                : draft ? <>{g.awaiting === "employee"
                  ? <span className="chip amberchip">Your manager recommends {g.recommended_weight} weightage · review</span>
                  : <span className="chip grey">{g.manager_reason ? "Resubmitted · waiting for your manager" : "Proposed · waiting for your manager"}</span>}</>
                : <>{coverageChip(g.coverage)} {goalChip(g.status)}</>}
              {g.status !== "rejected" && (
                <span className="goalacts" onClick={(e) => e.stopPropagation()}>
                  {!g.change_request && <button className="linkbtn small" onClick={() => { setOpen((o) => new Set([...o, g.id])); setEditG({ id: g.id, title: g.title, criteria: g.success_criteria ?? "", weight: String(g.weight), reason: "" }); }}>Edit</button>}
                  {!g.delete_request && <button className="linkbtn small danger" title={draft ? "Delete this goal" : "Ask your manager to delete this goal"}
                    onClick={() => {
                      if (draft) { if (window.confirm("Delete this goal?")) removeDraft(g); }   // nobody has agreed it yet: deleted at once
                      else { setOpen((o) => new Set([...o, g.id])); setDelAsk({ id: g.id, text: "" }); }   // agreed: your manager has to approve
                    }}>Delete</button>}
                </span>
              )}
            </div>
            {isOpen && <>
            {g.manager_change && (
              <div className="recbox">
                <p><b>Your manager changed this goal's weightage</b> from {g.manager_change.from} to {g.manager_change.to}.</p>
                <p className="small">Reason: “{g.manager_change.reason}”</p>
                <div className="row"><button onClick={() => seen(g)}>Got it</button></div>
              </div>
            )}
            {g.status === "rejected" && (
              <div className="recbox">
                <p><b>Your manager rejected this goal.</b></p>
                {g.manager_reason && <p className="small">Reason: “{g.manager_reason}”</p>}
                <div className="row"><button className="danger solid" onClick={() => removeDraft(g)}>Delete goal</button>
                  <span className="muted small">Only you can delete it. You can then propose a new goal under the same type.</span></div>
              </div>
            )}
            {g.delete_request?.by === "employee" && (
              <p className="small"><b>You asked to delete this goal</b> (“{g.delete_request.reason}”). It is deleted only if your manager agrees.{" "}
                <button className="linkbtn small" onClick={() => delCall(`/goals/${g.id}/delete-withdraw`, {}, "Deletion request withdrawn.")}>Withdraw</button></p>
            )}
            {!g.delete_request && g.delete_declined && <p className="small muted">Deletion was declined: “{g.delete_declined}”</p>}
            {draft && g.status !== "rejected" && g.awaiting === "employee" && (
              <div className="recbox">
                <p><b>Your manager sent this goal back.</b> Recommended weightage: <b>{g.recommended_weight}</b> (you proposed {g.weight}).</p>
                {g.manager_reason && <p className="small">Reason: “{g.manager_reason}”</p>}
                <div className="row">
                  <label>Resubmit with weightage <input type="number" min={0} max={100} style={{ width: 90 }} value={resub[g.id] ?? String(g.recommended_weight ?? g.weight)}
                    onChange={(e) => setResub({ ...resub, [g.id]: e.target.value })} /></label>
                  <button className="primary" disabled={Number(resub[g.id] ?? g.recommended_weight ?? g.weight) > g.weight && Number(resub[g.id] ?? g.recommended_weight ?? g.weight) > limit - (used - g.weight)}
                    onClick={() => resubmit(g)}>Resubmit to manager</button>
                </div>
                {Number(resub[g.id] ?? g.recommended_weight ?? g.weight) > g.weight && Number(resub[g.id] ?? g.recommended_weight ?? g.weight) > limit - (used - g.weight) &&
                  <p className="small error">At most {limit} in total across all goal types: your other goals use {used - g.weight}, so at most {Math.max(limit - (used - g.weight), 0)} is left for this goal.</p>}
              </div>
            )}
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
                      <div className="muted small">{j.status}{j.resolved ? ` ${day(j.resolved)}` : ""} · work: {roleLabel(j.contribution_roles, j.contribution_role)}{j.effort ? ` · effort ${j.effort}` : ""} · <ApprovalChip status={j.approval_status} comment={j.manager_comment} /></div>
                      {(j.approval_status === "changes_requested" || j.approval_status === "rejected") && j.manager_comment && <div className="small error">Manager {j.approval_status === "rejected" ? "rejected this link" : "asks"}: {j.manager_comment}</div>}
                      {j.contribution_note && <div className="small">“{j.contribution_note}”</div>}</div>
                  </div>
                ))}
              </div>
            </div>
            {g.change_request && (
              <p className="small"><b>You asked to change this goal</b>{g.change_request.weight != null ? ` (weightage ${g.weight} → ${g.change_request.weight})` : ""}{g.change_request.title ? `, new title “${g.change_request.title}”` : ""}
                {g.change_request.success_criteria != null ? ", new description" : ""} (“{g.change_request.reason}”). It changes only if your manager approves.{" "}
                <button className="linkbtn small" onClick={async () => { try { await api.post(`/goals/${g.id}/change-withdraw`); goals.reload(); onChanged?.(); } catch (e) { setMsg({ ok: false, text: (e as Error).message }); } }}>Withdraw</button></p>
            )}
            {!g.change_request && g.change_declined && <p className="small muted">Your manager declined the change: “{g.change_declined}”</p>}
            {g.status !== "rejected" && !g.change_request && (editG?.id === g.id ? (
              <div className="confirmbox">
                <p className="small"><b>Edit this goal.</b> {agreed(g) ? "It is agreed, so the change goes to your manager and only takes effect if they approve it." : "Your manager has not agreed it yet, so the change is saved at once."}</p>
                <div className="progressform">
                  <label className="grow">Success<input value={editG.title} maxLength={200} onChange={(e) => setEditG({ ...editG, title: e.target.value })} /></label>
                  <label>Weightage<input type="number" min={0} max={limit} style={{ width: 90 }} value={editG.weight} onChange={(e) => setEditG({ ...editG, weight: e.target.value })} /></label>
                </div>
                <div className="progressform">
                  <label className="grow">Description<input value={editG.criteria} maxLength={500} onChange={(e) => setEditG({ ...editG, criteria: e.target.value })} /></label>
                </div>
                {agreed(g) && <div className="progressform"><label className="grow">Reason (required)<input value={editG.reason} maxLength={300} placeholder="Why is it changing?" onChange={(e) => setEditG({ ...editG, reason: e.target.value })} /></label></div>}
                {(() => { const w = Number(editG.weight), over = w > g.weight && w > limit - (used - g.weight);
                  return over ? <p className="small error">At most {limit} in total across all goal types: your other goals use {used - g.weight}, so at most {Math.max(limit - (used - g.weight), 0)} is left for this goal.</p> : null; })()}
                <div className="row right">
                  <button onClick={() => setEditG(null)}>Cancel</button>
                  <button className="primary" disabled={editG.title.trim().length < 5 || (agreed(g) && editG.reason.trim().length < 3)
                    || (editG.title.trim() === g.title && editG.criteria.trim() === (g.success_criteria ?? "") && Number(editG.weight) === g.weight)
                    || (Number(editG.weight) > g.weight && Number(editG.weight) > limit - (used - g.weight))}
                    onClick={() => saveEdit(g)}>{agreed(g) ? "Send to my manager" : "Save changes"}</button>
                </div>
              </div>
            ) : null)}
            {!g.delete_request && !draft && (delAsk?.id === g.id ? (
              <div className="row">
                <input className="grow" value={delAsk.text} maxLength={300} autoFocus placeholder="Why should this goal be deleted? (required)" onChange={(e) => setDelAsk({ id: g.id, text: e.target.value })} />
                <button className="primary" disabled={delAsk.text.trim().length < 3}
                  onClick={() => delCall(`/goals/${g.id}/delete-request`, { reason: delAsk.text.trim() }, "Asked your manager to delete this goal. It is deleted only if they agree.")}>Ask my manager to delete</button>
                <button onClick={() => setDelAsk(null)}>Cancel</button>
              </div>
            ) : null)}
            </>}
          </section>
    );
  };
  return (
    <>
      <PageHead title="My goals" sub={<>{optional ? "Goals are optional for your role · " : ""}Four goal types · <span className={used > limit ? "error" : ""}>{used} of {limit} weightage used</span>{overall != null ? ` · ${overall}% overall progress` : ""} · progress is not a rating</>}
        right={<>
          <button onClick={() => setOpen(open.size >= all.length && all.length > 0 ? new Set() : new Set(all.map((g) => g.id)))}>{open.size >= all.length && all.length > 0 ? "Collapse all" : "Expand all"}</button>
          <button onClick={() => go("jira")}>Link Jira work</button></>} />
      {goals.error && <p className="error">{goals.error}</p>}
      {msg && <p className={msg.ok ? "okbox" : "error"}>{msg.text}</p>}
      {goals.data && types.data?.map((t) => {
        const mine = all.filter((g) => g.category === t.label);
        const sum = summariseTypes(all, [t.label])[0];
        return (
          <div key={t.key} id={`type-${t.key}`} className={`typegroup${flash === `type-${t.key}` ? " flash" : ""}`}>
            <div className="typehead">
              <h2 className="typetitle"><i style={{ background: typeColor(t.label) }} />{t.label}</h2>
              <span className="typestat"><b>{sum.weight}</b> weightage</span>
              <span className="typestat">{sum.pct == null ? "No measured progress yet" : <>Progress <b>{sum.pct}%</b></>}</span>
              <span className="muted small grow">{t.hint}</span>
              <button className="small" onClick={() => { setAdding(adding === t.label ? null : t.label); setMsg(null); }}>{adding === t.label ? "Cancel" : "+ Add goal"}</button>
            </div>
            {adding === t.label && <AddGoalForm type={t} used={used} limit={limit} onDone={(text) => { setAdding(null); setMsg({ ok: true, text }); goals.reload(); }} />}
            {mine.length === 0 && adding !== t.label && <p className="muted small typeempty">No {t.label.toLowerCase()} yet.</p>}
            {mine.map(card)}
          </div>
        );
      })}
    </>
  );
}

const agreed = (g: Goal) => g.status !== "draft" && g.status !== "pending_approval" && g.status !== "rejected";

/** Propose a goal under one type. It is saved as a draft until the manager agrees it in Team reviews. */
function AddGoalForm({ type, used, limit, onDone }: { type: GoalType; used: number; limit: number; onDone: (text: string) => void }) {
  const [v, setV] = useState({ title: "", criteria: "", weight: "10" });
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const room = Math.max(limit - used, 0);
  const over = Number(v.weight) > room;  // the server refuses it too; this tells the person why before they press Propose
  const ok = v.title.trim().length >= 5 && !over;
  const save = async () => {
    setBusy(true); setErr(null);
    try {
      await api.post("/goals", {
        title: v.title, category: type.label, success_criteria: v.criteria, weight: Number(v.weight) || 0,
        metric: null,
      });
      onDone(`Goal proposed under ${type.label}. It counts toward your progress once your manager agrees it.`);
    } catch (e) { setErr((e as Error).message); }
    setBusy(false);
  };
  return (
    <section className="card addgoal">
      <div className="progressform">
        <label className="grow">Success<input value={v.title} maxLength={200} placeholder={type.key === "customer_success" ? "e.g. Resolve three customer escalations end to end"
          : type.key === "company" ? "e.g. Cut connector setup steps from 12 to 6" : type.key === "own" ? "e.g. Learn to use AI coding tools in my daily setup"
          : "e.g. Work on the HSC App connector settings feature"} onChange={(e) => setV({ ...v, title: e.target.value })} /></label>
        <label>Weightage<input type="number" min={0} max={room} value={v.weight} style={{ width: 90 }} onChange={(e) => setV({ ...v, weight: e.target.value })} />
          <span className={`small ${over ? "error" : "muted"}`}>{over ? `Over the limit: at most ${limit} in total across all goal types, ${used} is used, so ${room} is left.` : `${room} of ${limit} left`}</span></label>
      </div>
      <div className="progressform">
        <label className="grow">Description<input value={v.criteria} maxLength={500} placeholder="What does done look like?" onChange={(e) => setV({ ...v, criteria: e.target.value })} /></label>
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

export function JiraEvidence({ jira, focus, onChanged }: { jira: Jira; focus?: string; onChanged: () => void }) {
  const locked = !!jira.data?.appraisal_locked;  // the self-appraisal is submitted: linking, editing and sending for approval are switched off
  const goals = useLoad<Goal[]>("/goals");
  const goalTypes = useLoad<GoalType[]>("/goal-types");
  const [pickType, setPickType] = useState<string>("");  // the category chosen in the popup; it can be one with no goal yet
  const [selected, setSelected] = useState<string | null>(focus ?? null);
  const [form, setForm] = useState<{ goal: number; roles: string[]; note: string }>({ goal: 0, roles: ["development"], note: "" });
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  type Suggestion = { goal_id: number; goal_type: string; goal: string; confidence: string; reason: string };
  const [ai, setAi] = useState<{ busy: boolean; error?: string; source?: string; items?: Suggestion[] }>({ busy: false });
  useEffect(() => setAi({ busy: false }), [selected]);

  useEffect(() => { if (!jira.data && !jira.busy) jira.refresh(); }, []);
  useEffect(() => { if (focus) setSelected(focus); }, [focus]);
  useEffect(() => {
    if (!selected) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setSelected(null); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [selected]);

  const issues = jira.data?.issues ?? [];
  const issue = issues.find((i) => i.key === selected) ?? null;
  const g = goals.data ?? [];

  // Prefill the form whenever a different issue is picked.
  useEffect(() => {
    if (!issue) return;
    if (issue.linked_goal_id) {
      setForm({ goal: issue.linked_goal_id, roles: issue.contribution_roles?.length ? issue.contribution_roles : ["development"], note: issue.contribution_note ?? "" });
      setPickType(g.find((x) => x.id === issue.linked_goal_id)?.category ?? "");
      return;
    }
    // A sensible starting role from how you worked on the issue; you can change it.
    const how = issue.involvement ?? [];
    const roles = how.includes("assignee") || how.includes("past_assignee") || how.includes("logged_work") ? ["development"]
      : how.includes("reporter") ? ["others"] : how.includes("changed_status") ? ["others"] : ["pr_review"];
    const ofSuggestedType = issue.suggested_type ? (g.find((x) => x.category === issue.suggested_type && isAgreed(x)) ?? g.find((x) => x.category === issue.suggested_type)) : undefined;
    const goalId = issue.suggested_goal_id ?? ofSuggestedType?.id ?? (issue.suggested_type ? 0 : g[0]?.id ?? 0);  // no goal of the recommended category: none picked yet
    setForm({ goal: goalId, roles, note: "" });
    setPickType(issue.suggested_type ?? g.find((x) => x.id === goalId)?.category ?? "");
  }, [selected, !!goals.data]);

  const done = async (text: string) => {
    setMessage({ ok: true, text });
    await jira.refresh();
    goals.reload();
    onChanged();
  };
  const goalName = (id: number) => { const x = g.find((y) => y.id === id); return x ? `the ${x.category} goal "${x.success_criteria || x.title}"` : "the goal"; };
  const fail = (e: unknown) => setMessage({ ok: false, text: (e as Error).message });

  // Nothing goes to the manager until the employee ticks issues and presses Send for approval.
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const sendable = (i: Issue) => i.link_id != null && !i.flagged && (i.approval_status === "not_sent" || i.approval_status === "changes_requested");
  const allSendable = issues.filter(sendable);
  const chosen = allSendable.filter((i) => picked.has(i.key));
  const allPicked = allSendable.length > 0 && chosen.length === allSendable.length;
  const togglePick = (key: string) => setPicked((p) => { const n = new Set(p); if (n.has(key)) n.delete(key); else n.add(key); return n; });
  const sendForApproval = async () => {
    setBusy(true);
    try {
      const r = await api.post<{ sent: number; skipped: number }>("/goal-jira-links/submit", { link_ids: chosen.map((i) => i.link_id) });
      setMessage({ ok: true, text: `Sent ${r.sent} issue${r.sent === 1 ? "" : "s"} to your manager for approval.` });
      setPicked(new Set());
      await jira.refresh(); goals.reload(); onChanged();
    } catch (e) { fail(e); }
    setBusy(false);
  };

  const askAi = async (auto = false) => {
    if (!issue) return;
    setAi({ busy: true });
    try {
      const r = await api.post<{ source: string; suggestions: Suggestion[] }>(`/jira/issues/${issue.key}/suggest-goal`);
      setAi({ busy: false, source: r.source, items: r.suggestions });
      if (auto && r.suggestions[0]) setForm((f) => ({ ...f, goal: r.suggestions[0].goal_id }));  // start from the top suggestion; the employee can change it
    } catch (e) { setAi({ busy: false, error: (e as Error).message }); }
  };
  // An issue that still needs a goal gets suggestions as soon as it is opened.
  useEffect(() => { if (issue && !issue.linked_goal_id && !issue.flagged) askAi(true); }, [selected]);
  // New Jira work shows up (and is linked) without pressing Refresh: re-check every minute and when the tab regains focus.
  useEffect(() => {
    const tick = () => { if (!document.hidden && !jira.busy && !selected) jira.refresh(); };
    const id = window.setInterval(tick, 60000);
    window.addEventListener("focus", tick);
    return () => { window.clearInterval(id); window.removeEventListener("focus", tick); };
  }, [selected, jira.busy]);

  const link = async () => {
    if (!issue) return;
    setBusy(true);
    try {
      await api.post(`/goals/${form.goal}/jira-links`, { issue_key: issue.key, contribution_roles: form.roles, contribution_note: form.roles.includes("others") ? form.note : "" });
      await done(`Linked ${issue.key} to ${goalName(form.goal)}.`);
      setSelected(null);  // saved: close the popup; the confirmation shows on the page
    } catch (e) { fail(e); }
    setBusy(false);
  };
  const save = async () => {
    if (!issue?.link_id) return;
    setBusy(true);
    try {
      await api.patch(`/goal-jira-links/${issue.link_id}`, { goal_id: form.goal, contribution_roles: form.roles, contribution_note: form.roles.includes("others") ? form.note : "" });
      await done(`Saved your changes to ${issue.key}.`);
      setSelected(null);
    } catch (e) { fail(e); }
    setBusy(false);
  };
  const unlink = async () => {
    if (!issue?.link_id) return;
    setBusy(true);
    try { await api.del(`/goal-jira-links/${issue.link_id}`); await done(`Removed the link for ${issue.key}.`); setSelected(null); } catch (e) { fail(e); }
    setBusy(false);
  };

  const flagged = issues.filter((i) => i.flagged);
  // What the manager decided about this link: approved, pending, or asked for changes (with their comment on hover).
  const approvalCell = (i: Issue) => {
    if (i.flagged || !i.linked_goal_id) return <span className="muted">—</span>;
    return <ApprovalChip status={i.approval_status} comment={i.manager_comment} />;
  };
  const linkCell = (i: Issue) => {
    if (i.flagged) return <span className="chip bad">Flagged</span>;
    if (i.linked_goal_id) return <span className="chip ok" title={g.find((x) => x.id === i.linked_goal_id)?.success_criteria}>Linked · {i.linked_goal_type ?? g.find((x) => x.id === i.linked_goal_id)?.category}{i.auto_linked ? " · auto" : ""}</span>;
    if (i.suggested_type) {  // the skill file's pick for this issue's goal type, shown even before a goal of that type exists
      const have = g.some((x) => x.category === i.suggested_type && isAgreed(x));
      return <span className="chip violet" title={`${i.suggested_reason ?? ""} ${have ? "It links to your goal on the next refresh." : `Add a ${i.suggested_type} goal and your manager agrees it, and this issue links itself.`}`.trim()}>
        Suggested · {i.suggested_type}</span>;
    }
    return <span className="chip amberchip" title="Click to choose a goal">Needs a goal</span>;
  };

  return (
    <>
      <PageHead title="Link Jira work to goals"
        right={<button onClick={() => jira.refresh()} disabled={jira.busy}>{jira.busy ? "Refreshing…" : "↻ Refresh Jira evidence"}</button>} />
      <div className="querybar">
        <span className="muted">Query</span><code className="jql">{jira.data?.jql ?? "…"}</code>
        {jira.data?.query_note && <span className="small querynote">{jira.data.query_note}</span>}
      </div>
      {jira.error && <p className="error">{jira.error}</p>}
      {jira.data && !jira.data.available && <p className="warnbox">{jira.data.reason}</p>}
      {locked && <p className="wd-stale">Read-only: your self-appraisal is submitted, so Jira evidence can no longer be linked, changed or sent for approval. HR can reopen it if something has to change.</p>}

      <div className="jirastack">
        <section className="card">
          <h2>Issues <small>Linked automatically from the skill file. Click an issue to change its goal or role. Effort shows which issues took the most time.</small></h2>
          <div className="sendbar">
            <button className="primary" disabled={busy || locked || chosen.length === 0} onClick={sendForApproval}>Send for approval{chosen.length > 0 ? ` (${chosen.length})` : ""}</button>
            <span className="muted small">Tick the linked issues to send to your manager. Nothing is sent automatically, not even issues the app linked for you.</span>
          </div>
          <table className="issues">
            <thead><tr><th className="pickcol"><input type="checkbox" aria-label="Select all issues that can be sent" checked={allPicked} disabled={locked || allSendable.length === 0}
              onChange={() => setPicked(allPicked ? new Set() : new Set(allSendable.map((i) => i.key)))} /></th><th>Key</th><th>Issue</th><th>Jira status</th><th>Resolved</th><th>Effort taken</th><th>Status</th><th>Manager status</th></tr></thead>
            <tbody>
              {issues.map((i) => (
                <tr key={i.key} className={`clickable ${i.key === selected ? "sel" : ""}`} onClick={() => { setSelected(i.key); setMessage(null); }}>
                  <td className="pickcol" onClick={(e) => e.stopPropagation()}>
                    <input type="checkbox" aria-label={`Select ${i.key} for approval`} checked={picked.has(i.key)} disabled={locked || !sendable(i)}
                      title={sendable(i) ? "Select to send to your manager" : i.link_id == null ? "Link it to a goal first" : i.approval_status === "pending" ? "Already sent, waiting for your manager" : i.approval_status === "approved" ? "Already approved" : i.approval_status === "rejected" ? "Your manager rejected this link: change its goal or remove it" : undefined}
                      onChange={() => togglePick(i.key)} /></td>
                  <td><code>{i.key}</code></td>
                  <td><b>{i.summary}</b><div className="muted small">{i.issue_type} · {i.relation}</div></td>
                  <td>{statusChip(i.status)}</td>
                  <td className="nowrap">{day(i.resolved)}</td>
                  <td>{i.link_id != null ? <EffortLevel level={i.effort} basis={i.effort_basis} /> : <span className="muted">—</span>}</td>
                  <td>{linkCell(i)}</td>
                  <td>{approvalCell(i)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {flagged.map((i) => (
            <p key={i.key} className="warnbox"><b>{i.key} flagged.</b> Its description contains instruction-like text. It is treated as data and never sent to the model as an instruction.</p>
          ))}
        </section>

        <div>
          {!issue && message && <p className={message.ok ? "okbox" : "error"}>{message.text}</p>}
          {issue && createPortal(<div className="linkback" onClick={() => setSelected(null)}>
          <section className="card linkmodal" role="dialog" aria-modal="true" onClick={(e) => e.stopPropagation()}>
            <button className="linkbtn linkclose" aria-label="Close" onClick={() => setSelected(null)}>✕</button>
            <h2>{issue.linked_goal_id ? "Edit link" : "Link"} {issue.key} <small>Jira snapshot · fetched {stamp(jira.data?.refreshed_at)}</small></h2>
            {issue?.flagged && <p className="warnbox">{issue.flagged} It cannot be linked.</p>}
            {issue && !issue.flagged && (
              <div className="form">
                <p className="small"><b>{issue.summary}</b><br /><span className="muted">{issue.issue_type} · {issue.status} · {issue.relation}</span></p>
                {issue.auto_linked && <p className="aibanner">✦ Linked automatically: {issue.auto_reason}. Change anything below if it is not right, then save.</p>}
                <div className="aisuggest">
                  <button onClick={() => askAi()} disabled={ai.busy || locked}>{ai.busy ? "Thinking…" : "✦ AI suggestions"}</button>
                  <span className="muted small">Suggests a goal type and goal for this issue.</span>
                  {ai.error && <p className="error">{ai.error}</p>}
                  {issue.suggested_type && (
                    <div className="aitype">
                      <div><b>Suggested goal type: {issue.suggested_type}</b></div>
                      {issue.suggested_reason && <div className="muted small">{issue.suggested_reason}</div>}
                      {g.some((x) => x.category === issue.suggested_type)
                        ? <div className="muted small">It is preselected below; change it if it is not right.</div>
                        : <div className="small">You have no {issue.suggested_type} goal yet. Add one on My goals and, once your manager agrees it, this issue links itself on the next refresh.</div>}
                    </div>
                  )}
                  {ai.items && ai.items.length === 0 && !issue.suggested_type && <p className="muted small">No clear match. Pick the goal yourself.</p>}
                  {ai.items?.map((x) => (
                    <div key={x.goal_id} className={`aiitem${form.goal === x.goal_id ? " on" : ""}`}>
                      <div className="grow"><b>{x.goal_type}</b> <span className={`chip ${x.confidence === "high" ? "ok" : "grey"}`}>{x.confidence}</span>
                        <div className="small">{x.goal}</div><div className="muted small">{x.reason}</div></div>
                      <button className="small" onClick={() => setForm({ ...form, goal: x.goal_id })} disabled={form.goal === x.goal_id}>{form.goal === x.goal_id ? "Selected" : "Use this"}</button>
                    </div>
                  ))}
                  {ai.items && ai.items.length > 0 && <p className="muted small">{ai.source === "ai" ? "Suggested by AI" : "AI was not available, so these come from fixed keyword rules"} · a hint until you press Use this and save.</p>}
                </div>
                {(() => {
                  const typeList = goalTypes.data?.map((t) => t.label) ?? Array.from(new Set(g.map((x) => x.category)));
                  const curType = pickType || g.find((x) => x.id === form.goal)?.category || typeList[0] || "";
                  const inType = g.filter((x) => x.category === curType);
                  return (
                    <>
                      <label>Goal type
                        <select disabled={locked} value={curType} onChange={(e) => {
                          setPickType(e.target.value);
                          const list = g.filter((x) => x.category === e.target.value);
                          setForm({ ...form, goal: (list.find((x) => x.id === issue.suggested_goal_id) ?? list.find(isAgreed) ?? list[0])?.id ?? 0 });
                        }}>
                          {typeList.map((t) => <option key={t} value={t}>{t}{t === issue.suggested_type ? " (suggested)" : ""}</option>)}
                        </select>
                      </label>
                      <label>Goal
                        <select value={inType.some((x) => x.id === form.goal) ? form.goal : ""} disabled={locked || inType.length === 0}
                          onChange={(e) => setForm({ ...form, goal: Number(e.target.value) })}>
                          {inType.length === 0 && <option value="">No {curType} goal yet</option>}
                          {inType.map((x) => <option key={x.id} value={x.id}>{x.success_criteria || x.title} · {x.weight} weightage{x.id === issue.suggested_goal_id ? " (suggested)" : ""}</option>)}
                        </select>
                      </label>
                      {inType.length === 0 && <p className="small error">You have no {curType} goal yet. Add one on My goals and, once your manager agrees it, link this issue (or wait for it to link itself).</p>}
                    </>
                  );
                })()}
                {issue.link_id != null && issue.effort && (
                  <p className="effortbox">Effort taken: <b>{issue.effort === "high" ? "High" : issue.effort === "medium" ? "Medium" : "Low"}</b>{issue.effort_basis ? ` (worked out from ${issue.effort_basis})` : ""}. Read-only, and not a weightage.</p>
                )}
                <label>What did you do on this issue? <span className="muted small">Pick all that apply</span></label>
                <div className="chips">
                  {ROLES.map(([k, name]) => <button key={k} type="button" aria-pressed={form.roles.includes(k)} disabled={locked} className={`rolechip ${form.roles.includes(k) ? "on" : ""}`}
                    onClick={() => setForm({ ...form, roles: form.roles.includes(k) ? form.roles.filter((x) => x !== k) : [...form.roles, k] })}>{name}</button>)}
                </div>
                <label>What changed (in your words) <span className="muted small">{form.roles.includes("others") ? "" : "Available when “Others” is picked"}</span>
                  <textarea value={form.roles.includes("others") ? form.note : ""} maxLength={2000} disabled={locked || !form.roles.includes("others")}
                    placeholder={form.roles.includes("others") ? "Describe what you did on this issue, for example: coordinated the release with support." : "Pick “Others” above to describe other work in your own words."}
                    onChange={(e) => setForm({ ...form, note: e.target.value })} />
                </label>
                <p className="muted small">Done in Jira does not prove impact. Describe what changed and who else contributed.</p>
                <div className="row">
                  <button className="primary" onClick={issue.linked_goal_id ? save : link} disabled={busy || locked || !form.goal}>{issue.linked_goal_id ? "Save changes" : "Link evidence"}</button>
                  {issue.linked_goal_id && <button className="danger" onClick={unlink} disabled={busy || locked}>Remove link</button>}
                  <button onClick={() => setSelected(null)}>{issue.linked_goal_id ? "Close" : "Cancel"}</button>
                </div>
              </div>
            )}
            {message && <p className={message.ok ? "okbox" : "error"}>{message.text}</p>}
          </section></div>, document.body)}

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
  status: string | null; resolved: string | null; contribution_role: string; contribution_roles?: string[]; contribution_note: string; description: string | null;
  source: "ai" | "rules" | "employee" | null; flagged: boolean; effort?: string | null; effort_basis?: string | null; approval_status?: string; manager_comment?: string | null };
type WorkItems = { locked: boolean; items: WorkItem[]; described?: number; note?: string | null };
const SOURCE_LABEL: Record<string, [string, string]> = { ai: ["AI draft", "ai"], rules: ["Fixed rules", "rules"], employee: ["Your words", "mine"] };

/** One section, laid out like My goals: goal type, then goal, then each linked Jira issue with its description.
 *  The AI describes each issue (the first visit drafts everything automatically), the employee edits the text, the appraisal is drafted from it. */
export function SelfAppraisal({ optional }: { optional?: boolean }) {
  const mine = useLoad<{ appraisal: Appraisal | null }>("/appraisals/mine");
  const goals = useLoad<Goal[]>("/goals");
  const types = useLoad<GoalType[]>("/goal-types");
  const work = useLoad<WorkItems>("/appraisals/work-items");
  const noGoals = !!goals.data && !goals.data.some(isAgreed);
  const [ap, setAp] = useState<Appraisal | null>(null);
  const [data, setData] = useState<WorkItems | null>(null);
  const [editing, setEditing] = useState<{ id: number; text: string } | null>(null);
  const [busy, setBusy] = useState<number | "all" | "submit" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [stale, setStale] = useState(false);  // descriptions changed since the last draft
  const [shut, setShut] = useState<Set<string>>(new Set());  // tree nodes the employee closed ("t:<type>" or "g:<goal id>")
  const tried = useRef(false);
  useEffect(() => { if (mine.data) setAp(mine.data.appraisal); }, [mine.data]);
  useEffect(() => { if (work.data) setData(work.data); }, [work.data]);
  const items = data?.items ?? [];
  const locked = !!data?.locked || ap?.status === "submitted";
  const usable = items.filter((i) => !i.flagged);
  const done = usable.filter((i) => i.description).length;
  // Submit opens once the manager has decided on every goal (agreed or rejected) and every Jira link (approved or rejected).
  const waitingGoals = (goals.data ?? []).filter((g) => !isAgreed(g) && g.status !== "rejected").length;
  const waitingLinks = items.filter((i) => i.approval_status !== "approved").length;
  const waiting = waitingGoals + waitingLinks;
  const redraft = async () => { const a = await api.post<Appraisal>("/appraisals/draft"); setAp(a); setStale(false); return a; };
  const draftAll = async (fresh?: WorkItem[]) => {
    setBusy("all"); setError(null);
    try {
      if ((fresh ?? usable).some((i) => !i.description)) {  // the AI writes the missing descriptions first, then the appraisal is drafted from them
        const r = await api.post<WorkItems>("/appraisals/work-items/describe", {});
        setData(r); setNote(r.note ?? null);
      }
      await redraft();
    } catch (e) { setError((e as Error).message); }
    setBusy(null);
  };
  // The first time the employee opens a self-appraisal with linked work, the AI drafts it automatically; after that only the Redraft button runs it.
  useEffect(() => {
    if (tried.current || !mine.data || !work.data || !goals.data) return;
    tried.current = true;
    const usableNow = work.data.items.filter((i) => !i.flagged);
    if (!work.data.locked && mine.data.appraisal?.status !== "submitted" && usableNow.some((i) => !i.description)) draftAll(usableNow);  // draft by default whenever some work has no description yet
  }, [mine.data, work.data, goals.data]);
  const rewrite = async (id: number) => {
    setBusy(id); setError(null);
    try { const r = await api.post<WorkItems>("/appraisals/work-items/describe", { link_ids: [id] }); setData(r); setNote(r.note ?? null); setStale(true); }
    catch (e) { setError((e as Error).message); }
    setBusy(null);
  };
  const save = async () => {
    if (!editing) return;
    setBusy(editing.id); setError(null);
    try {
      const it = await api.put<WorkItem>(`/appraisals/work-items/${editing.id}`, { description: editing.text });
      setData((d) => d && { ...d, items: d.items.map((x) => (x.link_id === it.link_id ? { ...x, ...it } : x)) });
      setEditing(null); setStale(true);
    } catch (e) { setError((e as Error).message); }
    setBusy(null);
  };
  const submit = async () => {
    if (!ap) return;
    setBusy("submit"); setError(null);
    try {
      const current = stale ? await redraft() : ap;  // your latest edits are in what you submit
      setAp(await api.post<Appraisal>(`/appraisals/${current.id}/submit`));
    } catch (e) { setError((e as Error).message); }
    setBusy(null);
  };
  const flip = (k: string) => setShut((s) => { const n = new Set(s); if (n.has(k)) n.delete(k); else n.add(k); return n; });
  const hasWork = !(noGoals && !ap);
  const agreedGoals = (goals.data ?? []).filter(isAgreed);
  const byGoal = (id: number) => items.filter((i) => i.goal_id === id);

  const renderItem = (i: WorkItem) => {
    const isEditing = editing?.id === i.link_id;
    const src = i.source ? SOURCE_LABEL[i.source] : null;
    return (
      <div key={i.link_id} className={`wd-item ${i.flagged ? "flagged" : ""}`}>
        <div className="wd-head">
          <code>{i.key}</code><b className="grow">{i.summary}</b>
          <span className="muted small">{i.issue_type} · {i.status} · {roleLabel(i.contribution_roles, i.contribution_role)}</span>
          {!i.flagged && i.effort && <EffortLevel level={i.effort} basis={i.effort_basis} />}
          {!i.flagged && <ApprovalChip status={i.approval_status} comment={i.manager_comment} />}
        </div>
        {i.approval_status === "changes_requested" && i.manager_comment && <p className="small error">Manager: {i.manager_comment}</p>}
        {i.flagged && <p className="muted small">⚠ Kept out of the AI: this issue's Jira text looks like an instruction. It is not used in the appraisal draft.</p>}
        {isEditing ? (
          <div className="wd-edit">
            <textarea value={editing.text} maxLength={450} rows={3} autoFocus onChange={(e) => setEditing({ id: i.link_id, text: e.target.value })} />
            <div className="row"><span className="muted small">{editing.text.length}/450 · a few lines</span>
              <button className="right" onClick={() => setEditing(null)}>Cancel</button>
              <button className="primary" onClick={save} disabled={busy === i.link_id}>{busy === i.link_id ? "Saving…" : "Save"}</button></div>
          </div>
        ) : !i.flagged && (
          <div className="wd-desc">
            {i.description ? <p>{i.description}</p> : <p className="muted">No description yet. Press ✦ Draft with AI, or write your own.</p>}
            <div className="row">
              {src && <span className={`wd-src ${src[1]}`}>{src[0]}</span>}
              {!locked && <>
                <button className="linkbtn small right" onClick={() => setEditing({ id: i.link_id, text: i.description ?? "" })}>✎ {i.description ? "Edit" : "Write"}</button>
                <button className="linkbtn small" onClick={() => rewrite(i.link_id)} disabled={busy !== null}>{busy === i.link_id ? "Writing…" : i.description ? "✦ Rewrite" : "✦ Draft with AI"}</button>
              </>}
            </div>
          </div>
        )}
      </div>
    );
  };

  return (
    <>
      <PageHead title="Self-appraisal" sub={ap ? <>{ap.cycle.replace("-", " ")} · {label(ap.status)} · version {ap.version}</> : "Not started yet"} />
      {noGoals && !ap && (
        <section className="card"><p className="muted">{optional
          ? "A self-appraisal is optional for your role, and you have no goals this cycle. If you add a goal on My goals, you can draft one from your evidence here."
          : "You have no agreed goals yet, so there is nothing to appraise. Agree your goals with your manager first."}</p></section>
      )}
      {hasWork && <section className="card">
        <div className="row">
          <h2>Your self-appraisal <small className="muted">{work.data ? `${done} of ${usable.length} Jira issues described` : ""}</small></h2>
          <div className="ap-actions">
            <button className="ai" onClick={() => draftAll()} disabled={busy !== null || usable.length === 0 || locked}
              title={locked ? "Your self-appraisal is submitted, so it cannot be redrafted. HR can reopen it." : "The AI rewrites the descriptions and the appraisal from your latest linked work"}>
              {busy === "all" ? "Drafting…" : ap && done > 0 ? "✦ Redraft with AI" : "✦ Draft with AI"}</button>
            {!locked && ap && done > 0 && <button className="primary" onClick={submit} disabled={busy !== null || waiting > 0}
              title={waiting > 0 ? "Your manager has not decided on everything yet" : "Submit your self-appraisal"}>{busy === "submit" ? "Submitting…" : "Submit"}</button>}
          </div>
        </div>
        <p className="muted small">Laid out like My goals. The AI describes each linked Jira issue from its summary, status, your role and note, and the Jira comments (never the Jira description text); the first visit drafts it for you. Edit any line in your own words; the appraisal is drafted from them.</p>
        {!locked && ap && done > 0 && waiting > 0 && <p className="wd-stale">You can submit once your manager has approved or rejected everything: {[waitingGoals ? `${waitingGoals} goal${waitingGoals === 1 ? "" : "s"}` : "", waitingLinks ? `${waitingLinks} Jira approval${waitingLinks === 1 ? "" : "s"}` : ""].filter(Boolean).join(" and ")} still waiting.</p>}
        {locked && <p className="wd-stale">Your self-appraisal is submitted (version {ap?.version}), so Redraft and Submit are switched off. Ask HR to reopen it if you need to change it.</p>}
        {stale && ap && !locked && <p className="wd-stale">You changed descriptions since the last draft. Redraft, or just submit: your latest edits are included.</p>}
        {(work.error || error) && <p className="error">{work.error ?? error}</p>}
        {note && <p className="muted small">{note}</p>}
        {ap?.agent && <AgentSteps a={ap.agent} by={ap.drafted_by} />}
        {work.data && items.length === 0 && <p className="muted">No Jira issues are linked to your agreed goals yet. Link your work on Jira evidence first.</p>}
        {types.data?.map((t) => {
          const gs = agreedGoals.filter((g) => g.category === t.label);
          if (gs.length === 0) return null;
          const tItems = gs.flatMap((g) => byGoal(g.id));
          const tOpen = !shut.has(`t:${t.label}`);
          return (
            <div key={t.key} className="ap-type">
              <div className="ap-typehead" role="button" tabIndex={0} aria-expanded={tOpen} onClick={() => flip(`t:${t.label}`)}
                onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); flip(`t:${t.label}`); } }}>
                <span className="goaltoggle" aria-hidden>{tOpen ? "▾" : "▸"}</span>
                <h3 className="typetitle"><i style={{ background: typeColor(t.label) }} />{t.label}</h3>
                <span className="typestat"><b>{gs.reduce((n, g) => n + g.weight, 0)}</b> weightage</span>
                <span className="muted small grow">{tItems.filter((i) => !i.flagged && i.description).length} of {tItems.filter((i) => !i.flagged).length} issues described</span>
              </div>
              {tOpen && gs.map((g) => {
                const list = byGoal(g.id);
                const apg = ap?.goals.find((x) => x.goal_id === g.id);
                const gOpen = !shut.has(`g:${g.id}`);
                const okCount = list.filter((i) => i.approval_status === "approved").length;
                return (
                  <div key={g.id} className="ap-goal">
                    <div className="ap-goalhead" role="button" tabIndex={0} aria-expanded={gOpen} onClick={() => flip(`g:${g.id}`)}
                      onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); flip(`g:${g.id}`); } }}>
                      <span className="goaltoggle" aria-hidden>{gOpen ? "▾" : "▸"}</span>
                      <b className="grow">{g.success_criteria || g.title}</b>
                      {apg && <span className="chip info">{label(apg.outcome)}</span>}
                      <span className="muted small">{g.weight} weightage · {list.length} issue{list.length === 1 ? "" : "s"}{list.length ? ` · ${okCount} approved` : ""}</span>
                    </div>
                    {gOpen && <div className="ap-children">
                      {list.length === 0 ? <p className="muted small">No Jira issues linked to this goal yet.</p> : list.map(renderItem)}
                    </div>}
                  </div>
                );
              })}
            </div>
          );
        })}
        {locked && <p className="muted small">Your self-appraisal is submitted, so these descriptions are locked.</p>}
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

const TOOL_LABEL: Record<string, string> = {
  get_my_goals: "Read my goals", get_goal_evidence: "Read the Jira evidence of goal", get_my_appraisal: "Checked my current draft", finish: "Wrote the draft",
};

/** How the AI drafted the self-appraisal: the agent's plan and each tool call (no record text), or the fallback note. */
function AgentSteps({ a, by }: { a: AgentTrace; by?: string }) {
  const [open, setOpen] = useState(false);
  const calls = a.steps.filter((s) => s.tool && s.tool !== "finish").length;
  const errors = a.steps.filter((s) => !s.ok).length;
  return (
    <div className="agentbox">
      <button className="linkbtn small" onClick={() => setOpen(!open)} aria-expanded={open}>
        {open ? "▾" : "▸"} How the AI drafted this: {by === "agent"
          ? `agent, ${calls} tool call${calls === 1 ? "" : "s"}${errors ? `, ${errors} recovered from` : ""}, saved as a draft only`
          : "single step (the agent could not finish)"}
      </button>
      {open && (
        <div className="agentsteps">
          {a.plan.length > 0 && <><b className="small">Plan</b><ol className="small">{a.plan.map((p, i) => <li key={i}>{p}</li>)}</ol></>}
          <b className="small">Steps</b>
          <ol className="small">
            {a.steps.map((s) => (
              <li key={s.step} className={s.ok ? "" : "agenterr"}>
                {s.tool ? (TOOL_LABEL[s.tool] ?? s.tool) : "Invalid step"}{s.goal_id != null ? ` ${s.goal_id}` : ""}
                {s.ok ? (s.items != null ? ` · ${s.items} item${s.items === 1 ? "" : "s"}` : "") : ` · ${s.error}, the agent continued`}
              </li>
            ))}
          </ol>
          {a.result && a.result !== "draft" && <p className="muted small">{a.result}</p>}
          <p className="muted small">The agent only reads your own goals and linked work, and only saves a draft. You review and submit it.</p>
        </div>
      )}
    </div>
  );
}
