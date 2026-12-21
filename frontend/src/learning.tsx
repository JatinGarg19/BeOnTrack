// Learning guide: plans, questions and quizzes for the user's own goals, answered from the learning library with citations.
import { useEffect, useState } from "react";
import { api } from "./api";
import { TYPE_KEY } from "./employee";
import { PageHead, useLoad } from "./ui";

type Source = { id: string; doc: string | null; doc_title: string; section: string };
type Retrieval = { query: string; added_terms: string[]; used: number;
  retrieved: { id: string; doc: string; doc_title: string; section: string; score: number | null; used: boolean }[] };
type Item = { text: string; sources: Source[]; basis: "library" | "general" };
type Notes = { topic: string; key_points: Item[]; worked_example: Item[]; common_mistakes: Item[]; check_questions: string[]; retrieval: Retrieval };
type Card = { front: string; back: string; source: Source; status: "new" | "knew" | "review" };
type CardSet = { id: number; topic: string; cards: Card[]; counts: Record<Card["status"], number>; retrieval?: Retrieval };
type Practice = { id: number; topic: string; task: { task: string; instructions: string[]; success_criteria: string[]; sources: Source[] };
  attempt: string | null; feedback: { criteria: { criterion: string; met: "yes" | "partly" | "no"; note: string }[]; strengths: Item[]; improvements: Item[] } | null;
  retrieval?: Retrieval };
type Weak = { sections: (Source & { seen: number; missed: number; from: string[] })[]; next_steps: Item[]; source: "ai" | "rules"; checked: number; note: string | null };
type Step = { week: number; title: string; activity: string; sources: Source[]; basis: "library" | "general"; done: boolean; evidence_id: number | null };
type Plan = { id: number; goal_id: number; topic: string; provider: string; created_at: string; steps: Step[]; library_steps: number; general_steps: number; note?: string;
  retrieval?: Retrieval };
type LGoal = { goal_id: number; title: string; category: string; status: string; agreed: boolean; library_matches: Source[]; plan: Plan | null };
type Doc = { slug: string; title: string; topics: string[]; level: string; sections: number };
type Overview = { goals: LGoal[]; library: Doc[] };
type Answer = { parts: { text: string; sources: Source[]; basis: "library" | "general" | "declined" }[]; in_library: boolean; passages_found: number;
  retrieval?: Retrieval };
type Quiz = { id: number; topic: string; questions: { question: string; options: string[] }[]; retrieval?: Retrieval };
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

/** What the search found for this answer, how well each section matched, and which ones the AI actually cited. */
function SourcesPanel({ r, onOpen }: { r?: Retrieval; onOpen: (s: Source) => void }) {
  const [open, setOpen] = useState(false);
  if (!r) return null;
  const top = Math.max(1, ...r.retrieved.map((x) => x.score ?? 0));
  return (
    <div className="lg-srcpanel">
      <button className="linkbtn small" onClick={() => setOpen(!open)}>{open ? "▾" : "▸"} Sources: {r.retrieved.length} found in the library, {r.used} used
        {r.added_terms.length > 0 && <> · AI search terms: {r.added_terms.join(", ")}</>}</button>
      {open && (
        <ul>
          {r.retrieved.length === 0 && <li className="muted small">Nothing in the library matched, so any content is general knowledge.</li>}
          {r.retrieved.map((x) => (
            <li key={x.id}>
              <button className="lg-src" onClick={() => onOpen({ id: x.id, doc: x.doc, doc_title: x.doc_title, section: x.section })}>▤ {x.doc_title} · {x.section}</button>
              {x.score != null && <span className="lg-score-bar" title={`Match score ${x.score}`}><i style={{ width: `${Math.round(100 * x.score / top)}%` }} /></span>}
              {x.used ? <span className="lg-used">cited</span> : <span className="muted small">not cited</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function ItemList({ items, onOpen }: { items: Item[]; onOpen: (s: Source) => void }) {
  return <ul className="lg-items">{items.map((it, i) => (
    <li key={i}><p>{it.text}</p><div className="row"><Basis basis={it.basis} /><Sources sources={it.sources} onOpen={onOpen} /></div></li>))}</ul>;
}

function useTool<T>(): [T | null, (t: T | null) => void, boolean, string | null, (f: () => Promise<T>) => Promise<void>] {
  const [data, setData] = useState<T | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const run = async (f: () => Promise<T>) => {
    setBusy(true); setErr(null);
    try { setData(await f()); } catch (e) { setErr((e as Error).message); }
    setBusy(false);
  };
  return [data, setData, busy, err, run];
}

function NotesTool({ goal, onOpen }: { goal: LGoal; onOpen: (s: Source) => void }) {
  const [n, , busy, err, run] = useTool<Notes>();
  return (
    <div>
      <div className="row"><span className="muted small">Short study notes on this goal: key points, a worked example and common mistakes, each with its source.</span>
        <button className="right" onClick={() => run(() => api.post<Notes>("/learning/notes", { goal_id: goal.goal_id }))} disabled={busy}>
          {busy ? "Writing…" : n ? "✦ Refresh notes" : "✦ Make study notes"}</button></div>
      {err && <p className="error">{err}</p>}
      {n && (
        <div className="lg-notes">
          <h3>Key points</h3><ItemList items={n.key_points} onOpen={onOpen} />
          {n.worked_example.length > 0 && <><h3>Worked example</h3><ItemList items={n.worked_example} onOpen={onOpen} /></>}
          {n.common_mistakes.length > 0 && <><h3>Common mistakes</h3><ItemList items={n.common_mistakes} onOpen={onOpen} /></>}
          {n.check_questions.length > 0 && <><h3>Check yourself</h3><ul>{n.check_questions.map((q) => <li key={q}>{q}</li>)}</ul></>}
          <SourcesPanel r={n.retrieval} onOpen={onOpen} />
        </div>
      )}
    </div>
  );
}

function CardsTool({ goal, onOpen }: { goal: LGoal; onOpen: (s: Source) => void }) {
  const [set, setSet, busy, err, run] = useTool<CardSet>();
  const [i, setI] = useState(0);
  const [flipped, setFlipped] = useState(false);
  useEffect(() => { api.get<{ set: CardSet | null }>(`/learning/goals/${goal.goal_id}/flashcards`).then((r) => setSet(r.set)).catch(() => undefined); }, [goal.goal_id]);
  const make = () => run(() => api.post<CardSet>("/learning/flashcards", { goal_id: goal.goal_id })).then(() => { setI(0); setFlipped(false); });
  const mark = async (status: "knew" | "review") => {
    if (!set) return;
    const r = await api.put<CardSet>(`/learning/flashcards/${set.id}/cards/${i}`, { status });
    setSet({ ...r, retrieval: set.retrieval }); setFlipped(false); setI((i + 1) % r.cards.length);
  };
  const card = set?.cards[i];
  return (
    <div>
      <div className="row"><span className="muted small">Flip each card, then mark it. Cards you mark "review again" show up in Weak areas.</span>
        <button className="right" onClick={make} disabled={busy}>{busy ? "Writing…" : set ? "✦ New cards" : "✦ Make flashcards"}</button></div>
      {err && <p className="error">{err}</p>}
      {set && card && (
        <>
          <div className="lg-counts"><span>Card {i + 1} of {set.cards.length}</span><span className="ok">{set.counts.knew} knew it</span>
            <span className="rev">{set.counts.review} review again</span><span>{set.counts.new} not marked</span></div>
          <div className={`lg-card ${flipped ? "flipped" : ""}`} onClick={() => setFlipped(!flipped)} role="button" tabIndex={0}
            onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && setFlipped(!flipped)}>
            {!flipped ? <><span className="muted small">Question</span><b>{card.front}</b><span className="muted small">Click to show the answer</span></>
              : <><span className="muted small">Answer</span><p>{card.back}</p><Sources sources={[card.source]} onOpen={onOpen} /></>}
          </div>
          <div className="row lg-cardbtns">
            <button onClick={() => { setFlipped(false); setI((i - 1 + set.cards.length) % set.cards.length); }}>← Previous</button>
            <button className="primary" onClick={() => mark("knew")} disabled={!flipped}>✓ Knew it</button>
            <button className="rev" onClick={() => mark("review")} disabled={!flipped}>↻ Review again</button>
            <button onClick={() => { setFlipped(false); setI((i + 1) % set.cards.length); }}>Next →</button>
          </div>
          <SourcesPanel r={set.retrieval} onOpen={onOpen} />
        </>
      )}
    </div>
  );
}

const MET = { yes: "Met", partly: "Partly", no: "Not yet" } as const;

function PracticeTool({ goal, onOpen }: { goal: LGoal; onOpen: (s: Source) => void }) {
  const [p, setP, busy, err, run] = useTool<Practice>();
  const [attempt, setAttempt] = useState("");
  useEffect(() => {
    api.get<{ practice: Practice | null }>(`/learning/goals/${goal.goal_id}/practice`).then((r) => { setP(r.practice); setAttempt(r.practice?.attempt ?? ""); }).catch(() => undefined);
  }, [goal.goal_id]);
  const make = () => run(() => api.post<Practice>("/learning/practice", { goal_id: goal.goal_id })).then(() => setAttempt(""));
  const review = () => p && run(() => api.post<Practice>(`/learning/practice/${p.id}/attempt`, { attempt }).then((r) => ({ ...r, retrieval: p.retrieval })));
  return (
    <div>
      <div className="row"><span className="muted small">A small hands-on task. Paste your attempt to get feedback based on the library.</span>
        <button className="right" onClick={make} disabled={busy}>{busy && !p ? "Writing…" : p ? "✦ New task" : "✦ Give me a practice task"}</button></div>
      {err && <p className="error">{err}</p>}
      {p && (
        <div className="lg-practice">
          <p className="lg-task"><b>{p.task.task}</b></p>
          <ol>{p.task.instructions.map((x) => <li key={x}>{x}</li>)}</ol>
          <p className="small"><b>A good result:</b></p>
          <ul>{p.task.success_criteria.map((x) => <li key={x} className="small">{x}</li>)}</ul>
          <Sources sources={p.task.sources} onOpen={onOpen} />
          <label className="small"><b>Your attempt</b> (code, steps or notes; up to 6,000 characters; never paste real passwords or keys)
            <textarea className="lg-full lg-attempt" value={attempt} onChange={(e) => setAttempt(e.target.value)} rows={7} maxLength={6000} /></label>
          <button className="primary" onClick={review} disabled={busy || !attempt.trim()}>{busy ? "Reviewing…" : "✦ Get feedback"}</button>
          {p.feedback && (
            <div className="aibox lg-feedback">
              <p className="muted small">Learning feedback only: no score, and it is not used in your appraisal.</p>
              <table><tbody>{p.feedback.criteria.map((c) => (
                <tr key={c.criterion}><td>{c.criterion}</td><td><span className={`lg-met ${c.met}`}>{MET[c.met]}</span></td><td className="small">{c.note}</td></tr>))}</tbody></table>
              {p.feedback.strengths.length > 0 && <><h3>What works</h3><ItemList items={p.feedback.strengths} onOpen={onOpen} /></>}
              {p.feedback.improvements.length > 0 && <><h3>To improve</h3><ItemList items={p.feedback.improvements} onOpen={onOpen} /></>}
            </div>
          )}
          <SourcesPanel r={p.retrieval} onOpen={onOpen} />
        </div>
      )}
    </div>
  );
}

function WeakTool({ goal, onOpen }: { goal: LGoal; onOpen: (s: Source) => void }) {
  const [w, , busy, err, run] = useTool<Weak>();
  const load = () => run(() => api.get<Weak>(`/learning/goals/${goal.goal_id}/weak-areas`));
  useEffect(() => { load(); }, [goal.goal_id]);
  return (
    <div>
      <div className="row"><span className="muted small">Sections you missed in quizzes or marked "review again" on flashcards, worst first.</span>
        <button className="right" onClick={load} disabled={busy}>{busy ? "Checking…" : "↻ Refresh"}</button></div>
      {err && <p className="error">{err}</p>}
      {w && w.note && <p className="muted">{w.note}</p>}
      {w && w.sections.length > 0 && (
        <>
          <table className="lg-weak"><thead><tr><th>Section</th><th>Missed</th><th>From</th></tr></thead><tbody>
            {w.sections.map((x) => (
              <tr key={x.id}><td><button className="lg-src" onClick={() => onOpen(x)}>▤ {x.doc_title} · {x.section}</button></td>
                <td>{x.missed} of {x.seen}</td><td className="small">{x.from.join(", ")}</td></tr>))}
          </tbody></table>
          <h3>✦ Next steps {w.source === "ai" ? <span className="rm-tag ai">AI</span> : <span className="rm-tag rules">Fixed rules</span>}</h3>
          <ItemList items={w.next_steps} onOpen={onOpen} />
        </>
      )}
    </div>
  );
}

const TOOLS = [["plan", "Plan"], ["notes", "Study notes"], ["cards", "Flashcards"], ["quiz", "Quiz"], ["practice", "Practice"], ["weak", "Weak areas"]] as const;
type Tool = (typeof TOOLS)[number][0];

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
      <SourcesPanel r={plan.retrieval} onOpen={onOpen} />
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
          <SourcesPanel r={quiz.retrieval} onOpen={onOpen} />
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
  const [tool, setTool] = useState<Tool>("plan");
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
      <PageHead title="Learning guide" sub="Plans, study notes, flashcards, quizzes and practice for your own learning goals, from the learning library. Every answer shows its sources." />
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
              <h2>{goal.title}</h2>
              <div className="seg lg-tools" role="tablist">
                {TOOLS.map(([id, name]) => <button key={id} role="tab" aria-selected={tool === id} className={tool === id ? "on" : ""} onClick={() => setTool(id)}>{name}</button>)}
              </div>
              {tool === "plan" && (
                <>
                  <div className="row"><span className="muted small">A week-by-week plan for this goal, built from the library.</span>
                    <button className="primary right" onClick={makePlan} disabled={busy}>{busy ? "Planning…" : goal.plan ? "✦ New plan" : "✦ Make a learning plan"}</button></div>
                  {err && <p className="error">{err}</p>}
                  {goal.plan ? <PlanCard plan={goal.plan} onChange={setPlan} onOpen={setOpen} />
                    : <p className="muted">{goal.library_matches.length ? `The library has material for this goal: ${goal.library_matches.map((m) => m.section).join(", ")}.`
                      : "The library has nothing on this goal yet. A plan will use general knowledge and say so."}</p>}
                </>
              )}
              {tool === "notes" && <NotesTool key={goal.goal_id} goal={goal} onOpen={setOpen} />}
              {tool === "cards" && <CardsTool key={goal.goal_id} goal={goal} onOpen={setOpen} />}
              {tool === "quiz" && <QuizCard key={goal.goal_id} goal={goal} onOpen={setOpen} />}
              {tool === "practice" && <PracticeTool key={goal.goal_id} goal={goal} onOpen={setOpen} />}
              {tool === "weak" && <WeakTool key={goal.goal_id} goal={goal} onOpen={setOpen} />}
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
                <SourcesPanel r={answer.retrieval} onOpen={setOpen} />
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
