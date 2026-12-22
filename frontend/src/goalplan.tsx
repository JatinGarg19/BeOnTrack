// "My goals": goal types with goals, descriptions and weightage. HR imports the sheet (Organisation → person); the AI reviews it for
// your role and department; everything can be changed by hand. Weightage is a multiple of 5 and all weightages together add up to at most 80.
// Saving the sheet updates the goals that Jira evidence, the self-appraisal and the manager's approvals use, so every screen stays in step.
import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { PageHead, useLoad } from "./ui";

type GState = "not_submitted" | "with_manager" | "sent_back" | "rejected" | "agreed" | "changed";
type PGoal = { id?: number; goal_id?: number | null; name: string; description: string; weightage: number; state?: GState; manager_reason?: string | null; recommended_weight?: number | null; change?: { from: number | null; to: number; reason: string | null } | null };
type PType = { id?: number; name: string; goals: PGoal[] };
type RoleInfo = { role: string; source: "hr" | "department"; roles: string[]; title: string | null; department: string | null; team: string | null };
type Submit = { pending: number; rejected: number; with_manager: number; agreed: number; changed?: number; manager: string | null; can_submit: boolean };
type Plan = { submit: Submit; id: number; title: string; source: string; role: string | null; updated_at: string; types: (PType & { weightage: number })[]; total: number; limit: number };
type PlanRes = { locked?: boolean; plan: Plan | null; role: RoleInfo; default_types: string[] };
type Change = { kind: "add" | "change"; type: string; goal: string; field: string; from: number | null; to: number | string };
type Rec = { role: string; department: string | null; provider: string; live: boolean; changed: boolean; message: string; changes: Change[]; types: PType[] };

const STEPS = Array.from({ length: 16 }, (_, i) => (i + 1) * 5);  // 5, 10 ... 80 (a goal never has 0)
const STATE: Record<GState, [string, string]> = { not_submitted: ["Not submitted", "info"], with_manager: ["With manager", "info"], sent_back: ["Sent back", "bad"], rejected: ["Rejected", "bad"], agreed: ["Agreed", "ok"], changed: ["Changed by manager", "warn"] };
/** The editable content of the sheet as one string, to tell a real change from typing and undoing it (spaces at the ends do not count). */
const sig = (ts: PType[]) => JSON.stringify(ts.map((t) => [t.name.trim(), t.goals.map((g) => [g.name.trim(), g.description.split("\n").map((l) => l.trim()).filter(Boolean).join("\n"), Number(g.weightage) || 0])]));
const typeSum = (t: PType) => t.goals.reduce((m, g) => m + (Number(g.weightage) || 0), 0);
const sum = (types: PType[]) => types.reduce((n, t) => n + typeSum(t), 0);

export function GoalPlan() {
  const res = useLoad<PlanRes>("/goal-plan");
  const LIMIT = res.data?.plan?.limit ?? 80;
  const [types, setTypes] = useState<PType[]>([]);
  const [dirty, setDirty] = useState(false);
  const saved = useRef("");  // the sheet as last loaded from the server
  const [rec, setRec] = useState<Rec | null>(null);
  const [only, setOnly] = useState<"agreed" | "changed" | "with_manager" | "not_submitted" | "rejected" | null>(null);  // the count chip that is switched on; click it again to clear
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {  // a fresh copy from the server, unless there are unsaved edits
    if (!res.data || dirty) return;
    const fresh = (res.data.plan?.types ?? []).map((t) => ({ id: t.id, name: t.name, goals: t.goals.map((g) => ({ ...g })) }));
    saved.current = sig(fresh);
    setTypes(fresh);
  }, [res.data]);

  const total = sum(types);
  const over = total > LIMIT;
  const info = res.data?.role;
  const sub = res.data?.plan?.submit;
  const locked = !!res.data?.locked;  // the self-appraisal is submitted: this screen is read-only
  const chip = (key: NonNullable<typeof only>, cls: string, text: string, hint: string) => (
    <button type="button" className={`chip gp-chipbtn ${cls}${only === key ? " on" : ""}`} aria-pressed={only === key}
      title={only === key ? "Click again to show all goals" : hint} onClick={() => setOnly(only === key ? null : key)}>{text}</button>);
  const stateOf = (g: PGoal): GState => g.state ?? "not_submitted";
  const shownGoal = (g: PGoal) => !only || (only === "not_submitted" ? ["not_submitted", "sent_back"].includes(stateOf(g)) : stateOf(g) === only);
  const change = (fn: (t: PType[]) => PType[]) => {
    const next = fn(types.map((x) => ({ ...x, goals: x.goals.map((g) => ({ ...g })) })));
    setTypes(next);
    setDirty(sig(next) !== saved.current);  // Save and Discard appear only when something really differs from what is saved
  };
  const fail = (e: unknown) => setMsg({ ok: false, text: (e as Error).message });
  const payload = (ts: PType[]) => ts.map((t) => ({ name: t.name, goals: t.goals.map((g) => ({ goal_id: g.goal_id ?? null, name: g.name, description: g.description, weightage: Number(g.weightage) || 0 })) }));
  const loaded = (r: PlanRes) => {
    const fresh = (r.plan?.types ?? []).map((t) => ({ id: t.id, name: t.name, goals: t.goals.map((g) => ({ ...g })) }));
    saved.current = sig(fresh); setDirty(false); setRec(null); res.setData(r); setTypes(fresh);
  };

  /** The AI runs in the backend; this waits for it (it can take a few seconds) and shows what it would change. Nothing is saved yet. */
  const recommend = async () => {
    setBusy("rec"); setMsg(null); setRec(null);
    try { setRec(await api.post<Rec>("/goal-plan/recommend")); } catch (e) { fail(e); }
    setBusy(null);
  };
  const apply = async () => {
    if (!rec) return;
    setBusy("save"); setMsg(null);
    try {
      loaded(await api.put<PlanRes>("/goal-plan", { types: payload(rec.types), source: `AI recommendation for ${rec.role}` }));
      setMsg({ ok: true, text: "Applied and saved. Jira evidence and your self-appraisal now use the updated goals." });
    } catch (e) { fail(e); }
    setBusy(null);
  };
  const seen = async (goalId: number | null | undefined) => {
    if (!goalId) return;
    setMsg(null);
    try { await api.post(`/goals/${goalId}/change-seen`); res.reload(); } catch (e) { fail(e); }
  };
  const submit = async () => {
    setBusy("submit"); setMsg(null);
    try { loaded(await api.post<PlanRes>("/goal-plan/submit")); setMsg({ ok: true, text: `Submitted to ${res.data?.plan?.submit.manager ?? "your manager"}. They will see your goals under Team reviews to agree, change the weightage of, or reject.` }); } catch (e) { fail(e); }
    setBusy(null);
  };
  const save = async () => {
    setBusy("save"); setMsg(null);
    try { loaded(await api.put<PlanRes>("/goal-plan", { types: payload(types) })); setMsg({ ok: true, text: "Saved. Jira evidence and your self-appraisal now use these goals." }); } catch (e) { fail(e); }
    setBusy(null);
  };
  const discard = () => { setDirty(false); setRec(null); setMsg(null); res.reload(); };

  return (
    <>
      <PageHead title="My goals" right={<span className="row gp-counts">
        {sub && <>
          {chip("agreed", "ok", `Agreed: ${sub.agreed}`, "Show only the goals your manager has agreed")}
          {(sub.changed ?? 0) > 0 && chip("changed", "warn", `Changed by manager: ${sub.changed}`, "Show only the goals your manager changed after agreeing them")}
          {chip("with_manager", "info", `With manager: ${sub.with_manager}`, "Show only the goals waiting for your manager")}
          {sub.pending > 0 && chip("not_submitted", "grey", `Not submitted: ${sub.pending}`, "Show only the goals not submitted yet or sent back to you")}
          {sub.rejected > 0 && chip("rejected", "bad", `Rejected: ${sub.rejected}`, "Show only the goals your manager rejected")}
        </>}
        <span className={`chip ${over ? "bad" : "ok"}`}>Total weightage {total} of {LIMIT}</span></span>} />
      <section className="card gp-bar">
        {info && <span className="gp-roleview" title={info.source === "hr" ? "Set by HR" : "Taken from your department. HR can change it."}>
          <span className="muted small">Role</span> <b>{info.role}</b>
          <span className="muted small">{info.source === "hr" ? "set by HR" : `from your department${info.department ? ` (${info.department})` : ""}`}</span></span>}
        {!locked && <button className="ai" onClick={recommend} disabled={busy !== null || dirty} title={dirty ? "Save or discard your changes first" : "The AI reviews your goals and weightage for your role and department and tells you what, if anything, should change"}>
          {busy === "rec" ? "AI is reviewing…" : "✦ Recommend goals"}</button>}
        <span className="grow" />
        {locked && <span className="chip info" title="Your self-appraisal is submitted. HR can reopen it if something has to change.">Read-only: self-appraisal submitted</span>}
        {!locked && dirty && <button onClick={discard} disabled={busy !== null}>Discard changes</button>}
        {!dirty && sub && sub.pending === 0 && sub.with_manager > 0 && <span className="chip info" title="Your manager has these goals to agree">With {sub.manager ?? "your manager"}</span>}
        {!dirty && sub && sub.pending === 0 && sub.with_manager === 0 && (sub.changed ?? 0) === 0 && sub.agreed > 0 && <span className="chip ok">Agreed by your manager</span>}
        {!locked && <button className="primary" onClick={save} disabled={!dirty || over || busy !== null}>{busy === "save" ? "Saving…" : "Save"}</button>}
        {!locked && !dirty && sub?.can_submit && <button className="ai" onClick={submit} disabled={busy !== null} title="Sends the saved goals to your manager. Nothing goes to your manager until you do this.">{busy === "submit" ? "Submitting…" : "Submit to manager"}</button>}
      </section>
      <p className="muted small gp-note">Weightage goes in steps of 5 (at least 5 for every goal) and all goals together can add up to at most {LIMIT}. Save your changes, then press Submit to manager: nothing reaches your manager before that. Your role is set by HR (or taken from your department). Saving updates the goals used by Jira evidence, the self-appraisal and your manager's approvals.</p>
      {busy === "rec" && <p className="gp-think"><span className="gp-spin" /> The AI is reviewing your goals for {info?.role ?? "your role"}{info?.department ? ` in ${info.department}` : ""}. This can take a few seconds.</p>}
      {(res.error || msg) && <p className={msg && msg.ok ? "okbox" : "error"}>{msg?.text ?? res.error}</p>}
      {over && <p className="error">The total weightage across all goal types can be at most {LIMIT}. It adds up to {total}, so {total - LIMIT} has to come off before you can save.</p>}

      {rec && (
        <section className="card gp-rec">
          <div className="row"><h2>✦ {rec.changed ? "Recommended changes" : "No change required"} <small className="muted">for {rec.role}{rec.department ? ` · ${rec.department}` : ""}</small></h2>
            <span className="right row">
              {rec.changed && <button className="primary" onClick={apply} disabled={busy !== null}>{busy === "save" ? "Applying…" : "Apply changes"}</button>}
              <button onClick={() => setRec(null)} disabled={busy !== null}>{rec.changed ? "Dismiss" : "Close"}</button></span></div>
          <p>{rec.message}</p>
          <p className="muted small">{rec.live ? `Answered by the AI model (${rec.provider}).` : "No AI model is connected in this environment, so this answer comes from the offline stand-in, not from a live AI."} Nothing is saved until you apply.</p>
          {rec.changed && (
            <ul className="gp-changes">
              {rec.changes.map((c, i) => (
                <li key={i}><span className="muted small">{c.type}</span> <b>{c.goal}</b>{" "}
                  {c.kind === "add" ? <span className="chip info">new · weightage {c.to}</span>
                    : c.field === "weightage" ? <span className="chip info">weightage {c.from} → {c.to}</span>
                    : <span className="chip info">description added</span>}</li>
              ))}
            </ul>
          )}
        </section>
      )}

      {res.data && types.length === 0 && !rec && (
        <section className="card"><p className="muted">You have no goal sheet yet. Press <b>✦ Recommend goals</b> and the AI will propose a starting sheet for your role. HR can also give you the goals template.</p></section>
      )}

      {only && <p className="muted small gp-note">Showing only “{{ agreed: "Agreed", changed: "Changed by manager", with_manager: "With manager", not_submitted: "Not submitted", rejected: "Rejected" }[only]}” goals. Click the same count again to show all.</p>}
      {types.map((t, ti) => (only && !t.goals.some(shownGoal)) ? null : (
        <section key={ti} className="card gp-type">
          <div className="row gp-line">
            <input className="gp-typename" disabled={locked} value={t.name} maxLength={80} aria-label="Goal type name" onChange={(e) => change((x) => { x[ti].name = e.target.value; return x; })} />
            <span className="chip info">{typeSum(t)} weightage</span>
            <span className="grow" />
            {!locked && <button className="linkbtn small danger" onClick={() => { if (window.confirm(`Remove the goal type “${t.name}” and its goals from this sheet? Evidence linked to them moves to your closest remaining goal.`)) change((x) => x.filter((_, i) => i !== ti)); }}>Remove type</button>}
          </div>
          {t.goals.map((g, gi) => !shownGoal(g) ? null : (
            <div key={gi} className="gp-goal">
              <div className="row gp-line">
                <input className="grow gp-goalname" disabled={locked} value={g.name} maxLength={160} placeholder="Goal" aria-label="Goal" onChange={(e) => change((x) => { x[ti].goals[gi].name = e.target.value; return x; })} />
                {g.state && !dirty && <span className={`chip ${STATE[g.state][1]}`}>{STATE[g.state][0]}</span>}
                <label className="gp-w"><span>Weightage</span>
                  <select disabled={locked} value={Number(g.weightage) || 0} aria-label={`Weightage of ${g.name}`}
                    onChange={(e) => change((x) => { x[ti].goals[gi].weightage = Number(e.target.value); return x; })}>
                    {STEPS.filter((n) => n <= LIMIT || n === Number(g.weightage)).map((n) => <option key={n} value={n}>{n}</option>)}</select></label>
                {!locked && <button className="linkbtn small danger" onClick={() => change((x) => { x[ti].goals.splice(gi, 1); return x; })}>Remove</button>}
              </div>
              {!dirty && g.state === "sent_back" && <p className="gp-note small">Your manager sent this back{g.recommended_weight != null ? ` and recommends weightage ${g.recommended_weight}` : ""}{g.manager_reason ? `: “${g.manager_reason}”` : ""}. Change it if you agree, save, then submit again.</p>}
              {!dirty && g.state === "changed" && g.change && <p className="gp-note small gp-changed">Your manager changed the weightage from {g.change.from ?? "?"} to {g.change.to}{g.change.reason ? `: “${g.change.reason}”` : ""}. <button type="button" className="linkbtn small" onClick={() => seen(g.goal_id)}>Got it</button></p>}
              {!dirty && g.state === "rejected" && <p className="error small">Rejected by your manager{g.manager_reason ? `: “${g.manager_reason}”` : ""}. Change it or remove it, save, then submit again.</p>}
              <textarea disabled={locked} value={g.description} rows={Math.min(8, Math.max(4, g.description.split("\n").length + 1))} maxLength={2000} placeholder="What to achieve and how it can be shown"
                onChange={(e) => change((x) => { x[ti].goals[gi].description = e.target.value; return x; })} />
            </div>
          ))}
          {!locked && <button className="linkbtn small" onClick={() => change((x) => { x[ti].goals.push({ name: "", description: "", weightage: 5 }); return x; })}>+ Add goal</button>}
        </section>
      ))}
      {res.data && !locked && (
        <button className="gp-addtype" onClick={() => change((x) => [...x, { name: "", goals: [{ name: "", description: "", weightage: 5 }] }])}>+ Add goal type</button>
      )}
    </>
  );
}
