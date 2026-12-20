// Learning guide: plans, questions and quizzes for the user's own goals, answered from the learning library with citations.
import { useState } from "react";
import { api } from "./api";
import { TYPE_KEY } from "./employee";
import { PageHead, useLoad } from "./ui";

type Source = { id: string; doc: string | null; doc_title: string; section: string };
type Step = { week: number; title: string; activity: string; sources: Source[]; basis: "library" | "general"; done: boolean; evidence_id: number | null };
type Plan = { id: number; goal_id: number; topic: string; provider: string; created_at: string; steps: Step[]; library_steps: number; general_steps: number; note?: string };
type LGoal = { goal_id: number; title: string; category: string; status: string; agreed: boolean; library_matches: Source[]; plan: Plan | null };
type Doc = { slug: string; title: string; topics: string[]; level: string; sections: number };
type Overview = { goals: LGoal[]; library: Doc[] };
type Answer = { parts: { text: string; sources: Source[]; basis: "library" | "general" | "declined" }[]; in_library: boolean; passages_found: number };
type Quiz = { id: number; topic: string; questions: { question: string; options: string[] }[] };
type QuizResult = { id: number; score: number; of: number; results: { question: string; options: string[]; chosen: number; correct_index: number; correct: boolean; explanation: string; source: Source }[] };
type FullDoc = { slug: string; title: string; topics: string[]; sections: { id: string; section: string; text: string }[] };

function Sources({ sources, onOpen }: { sources: Source[]; onOpen: (s: Source) => void }) {
  if (!sources.length) return null;
  return <span className="lg-srcs">{sources.map((s) => (
    <button key={s.id} className="lg-src" title={`${s.doc_title}: ${s.section}`} onClick={() => onOpen(s)}>▤ {s.doc_title} · {s.section}</button>))}</span>;
}

function Basis({ basis }: { basis: string }) {
  if (basis === "library") return <span className="lg-basis lib">From the library</span>;
  if (basis === "declined") return <span className="lg-basis dec">Declined</span>;
  return <span className="lg-basis gen" title="Not from the library: check it before relying on it">General knowledge · not from the library</span>;
}

/** Opens one library document, scrolled to the cited section. */
function DocDrawer({ slug, focus, onClose }: { slug: string; focus?: string; onClose: () => void }) {
  const d = useLoad<FullDoc>(`/learning/library/${slug}`, [slug]);
  return (
    <div className="modalback" onClick={onClose}>
      <div className="modal lg-doc" onClick={(e) => e.stopPropagation()}>
        <div className="row"><h2>{d.data?.title ?? "…"}</h2><button className="linkbtn right" onClick={onClose}>Close</button></div>
        <p className="muted small">Learning library · starter material written for the demo, not product documentation</p>
        {d.data?.sections.map((s) => (
          <section key={s.id} className={`lg-sec ${s.id === focus ? "on" : ""}`} ref={(el) => { if (el && s.id === focus) el.scrollIntoView({ block: "center" }); }}>
            <h3>{s.section}</h3><p>{s.text}</p>
          </section>
        ))}
      </div>
    </div>
  );
}

function PlanCard({ plan, onChange, onOpen }: { plan: Plan; onChange: (p: Plan) => void; onOpen: (s: Source) => void }) {
  const [draft, setDraft] = useState<{ week: number; text: string } | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const toggle = async (s: Step) => {
    try { onChange(await api.put<Plan>(`/learning/plans/${plan.id}/steps/${s.week}`, { done: !s.done })); setMsg(null); }
    catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  };
  const openDraft = async (s: Step) => {
    try { const d = await api.get<{ description: string }>(`/learning/plans/${plan.id}/steps/${s.week}/evidence-draft`); setDraft({ week: s.week, text: d.description }); }
    catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  };
  const confirm = async () => {
    if (!draft) return;
    try {
      onChange(await api.post<Plan>(`/learning/plans/${plan.id}/steps/${draft.week}/evidence`, { description: draft.text }));
      setMsg({ ok: true, text: "Logged as evidence on your goal. It now shows on My goals and in your self-appraisal draft." }); setDraft(null);
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  };
  return (
    <div className="lg-plan">
      <p className="muted small">{plan.library_steps} step{plan.library_steps === 1 ? "" : "s"} from the library · {plan.general_steps} from general knowledge
        {plan.note ? ` · ${plan.note}` : ""}</p>
      <ol className="lg-steps">
        {plan.steps.map((s) => (
          <li key={s.week} className={s.done ? "done" : ""}>
            <label className="lg-check"><input type="checkbox" checked={s.done} onChange={() => toggle(s)} disabled={!!s.evidence_id} /></label>
            <div>
              <div className="row"><b>Week {s.week}: {s.title}</b><Basis basis={s.basis} /></div>
              <p>{s.activity}</p>
              <Sources sources={s.sources} onOpen={onOpen} />
              {s.done && (s.evidence_id
                ? <span className="okchip">✓ Logged as evidence</span>
                : <button className="linkbtn small" onClick={() => openDraft(s)}>Log as evidence…</button>)}
              {draft?.week === s.week && (
                <div className="confirmbox">
                  <p className="small"><b>Evidence to add to your goal</b>: edit it if you like. Nothing is saved until you confirm.</p>
                  <textarea className="lg-full" value={draft.text} onChange={(e) => setDraft({ ...draft, text: e.target.value })} rows={3} />
                  <div className="row"><button className="primary" onClick={confirm}>Confirm and add</button><button onClick={() => setDraft(null)}>Cancel</button></div>
                </div>
              )}
            </div>
          </li>
        ))}
      </ol>
      {msg && <p className={msg.ok ? "okbox" : "error"}>{msg.text}</p>}
    </div>
  );
}

function QuizCard({ goal, onOpen }: { goal: LGoal; onOpen: (s: Source) => void }) {
  const [quiz, setQuiz] = useState<Quiz | null>(null);
  const [picks, setPicks] = useState<number[]>([]);
  const [result, setResult] = useState<QuizResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const start = async () => {
    setBusy(true); setErr(null); setResult(null);
    try { const q = await api.post<Quiz>("/learning/quiz", { goal_id: goal.goal_id }); setQuiz(q); setPicks(q.questions.map(() => -1)); }
    catch (e) { setErr((e as Error).message); }
    setBusy(false);
  };
  const submit = async () => {
    if (!quiz) return;
    try { setResult(await api.post<QuizResult>(`/learning/quiz/${quiz.id}/answers`, { answers: picks })); } catch (e) { setErr((e as Error).message); }
  };
  return (
    <div className="lg-quiz">
      <div className="row"><b>Quick quiz</b><span className="muted small">Questions come from the library; answers are checked by the app, not the AI.</span>
        <button className="right" onClick={start} disabled={busy}>{busy ? "Writing…" : quiz ? "New quiz" : "✦ Quiz me"}</button></div>
      {err && <p className="error">{err}</p>}
      {quiz && !result && (
        <>
          {quiz.questions.map((q, i) => (
            <fieldset key={i} className="lg-q"><legend>{i + 1}. {q.question}</legend>
              {q.options.map((o, j) => (
                <label key={j} className="lg-opt"><input type="radio" name={`q${quiz.id}-${i}`} checked={picks[i] === j}
                  onChange={() => setPicks(picks.map((p, k) => (k === i ? j : p)))} />{o}</label>))}
            </fieldset>
          ))}
          <button className="primary" disabled={picks.includes(-1)} onClick={submit}>Check my answers</button>
        </>
      )}
      {result && (
        <>
          <p className="lg-score"><b>{result.score} of {result.of}</b> correct</p>
          {result.results.map((r, i) => (
            <div key={i} className={`lg-res ${r.correct ? "ok" : "bad"}`}>
              <b>{r.correct ? "✓" : "✗"} {r.question}</b>
              {!r.correct && <p className="small">Your answer: {r.options[r.chosen]} · Correct: {r.options[r.correct_index]}</p>}
              <p className="small">{r.explanation}</p>
              <Sources sources={[r.source]} onOpen={onOpen} />
            </div>
          ))}
        </>
      )}
    </div>
  );
}

export function LearningGuide() {
  const data = useLoad<Overview>("/learning");
  const [pick, setPick] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [asking, setAsking] = useState(false);
  const [open, setOpen] = useState<Source | null>(null);
  const [newGoal, setNewGoal] = useState("");
  const propose = async () => {
    if (!newGoal.trim()) return;
    setErr(null);
    try {
      const g = await api.post<{ id: number }>("/goals", { title: newGoal.trim(), category: "Own Goals", weight: 0 });
      setNewGoal(""); data.reload(); setPick(g.id);
    } catch (e) { setErr((e as Error).message); }
  };
  if (data.error) return <p className="error">{data.error}</p>;
  if (!data.data) return null;
  const goals = data.data.goals;
  const goal = goals.find((g) => g.goal_id === pick) ?? goals[0];
  const setPlan = (p: Plan) => data.setData({ ...data.data!, goals: goals.map((g) => (g.goal_id === p.goal_id ? { ...g, plan: p } : g)) });
  const makePlan = async () => {
    if (!goal) return;
    setBusy(true); setErr(null);
    try { setPlan(await api.post<Plan>(`/learning/goals/${goal.goal_id}/plan`)); } catch (e) { setErr((e as Error).message); }
    setBusy(false);
  };
  const ask = async () => {
    if (!question.trim()) return;
    setAsking(true); setAnswer(null);
    try { setAnswer(await api.post<Answer>("/learning/ask", { question })); } catch (e) { setErr((e as Error).message); }
    setAsking(false);
  };
  return (
    <>
      <PageHead title="Learning guide" sub="Plans, answers and quizzes for your own learning goals, from the learning library. Every answer shows its source." />
      <div className="grid two">
        <div>
          <section className="card">
            <h2>Your goals</h2>
            <div className="row lg-new">
              <input value={newGoal} onChange={(e) => setNewGoal(e.target.value)} maxLength={200}
                placeholder="Propose a learning goal, e.g. Learn to write automation scripts in Python" onKeyDown={(e) => e.key === "Enter" && propose()} />
              <button onClick={propose} disabled={!newGoal.trim()}>Propose</button>
            </div>
            <p className="muted small">A proposed goal is a draft Own Goal until your manager agrees it; you can plan and learn straight away.</p>
            <div className="lg-goals">
              {goals.map((g) => (
                <button key={g.goal_id} className={`lg-goal ${goal?.goal_id === g.goal_id ? "on" : ""}`} onClick={() => setPick(g.goal_id)}>
                  <span className={`typechip ${TYPE_KEY[g.category] ?? ""}`}>{g.category}</span>
                  <b>{g.title}</b>
                  <span className="muted small">{g.plan ? `Plan: ${g.plan.steps.filter((s) => s.done).length}/${g.plan.steps.length} steps done`
                    : g.library_matches.length ? `${g.library_matches.length} library matches` : "No library match yet"}{g.agreed ? "" : " · draft goal"}</span>
                </button>
              ))}
              {!goals.length && <p className="muted">Add a goal on My goals (for example an Own Goal such as "Learn to write automation scripts") to get a plan.</p>}
            </div>
          </section>
          {goal && (
            <section className="card">
              <div className="row"><h2>{goal.title}</h2>
                <button className="primary right" onClick={makePlan} disabled={busy}>{busy ? "Planning…" : goal.plan ? "✦ New plan" : "✦ Make a learning plan"}</button></div>
              {err && <p className="error">{err}</p>}
              {goal.plan ? <PlanCard plan={goal.plan} onChange={setPlan} onOpen={setOpen} />
                : <p className="muted">{goal.library_matches.length ? `The library has material for this goal: ${goal.library_matches.map((m) => m.section).join(", ")}.`
                  : "The library has nothing on this goal yet. A plan will use general knowledge and say so."}</p>}
              <QuizCard key={goal.goal_id} goal={goal} onOpen={setOpen} />
            </section>
          )}
        </div>
        <div>
          <section className="card lg-ask">
            <h2>✦ Ask the guide</h2>
            <p className="muted small">Ask about a technical topic. Answers come from the library first; anything else is marked general knowledge.</p>
            <textarea value={question} onChange={(e) => setQuestion(e.target.value)} rows={3}
              placeholder="For example: How should an automation script handle errors?" />
            <button className="primary" onClick={ask} disabled={asking || !question.trim()}>{asking ? "Thinking…" : "Ask"}</button>
            {answer && (
              <div className="aibox">
                {!answer.in_library && <p className="small lg-warn">The library has no source for this. Check general-knowledge parts before relying on them, or ask your team for approved material.</p>}
                {answer.parts.map((p, i) => (
                  <div key={i} className="lg-part"><p>{p.text}</p><div className="row"><Basis basis={p.basis} /><Sources sources={p.sources} onOpen={setOpen} /></div></div>
                ))}
              </div>
            )}
          </section>
          <section className="card">
            <h2>Learning library</h2>
            <p className="muted small">Starter material written for the demo, not Alert Enterprise product documentation. Your team adds approved material in backend/data/learning.</p>
            <ul className="lg-lib">
              {data.data.library.map((d) => (
                <li key={d.slug}><button className="linkbtn" onClick={() => setOpen({ id: "", doc: d.slug, doc_title: d.title, section: "" })}>{d.title}</button>
                  <span className="muted small"> · {d.sections} sections · {d.level}</span></li>
              ))}
            </ul>
          </section>
        </div>
      </div>
      {open?.doc && <DocDrawer slug={open.doc} focus={open.id} onClose={() => setOpen(null)} />}
    </>
  );
}
