"""Learning Guide services: plans, questions and quizzes for the caller's own goals, and turning finished steps into evidence.

Only the goal owner can make or change a plan or quiz. Library search runs in code; the model sees only the passages
picked for the request. Finished steps become goal evidence only when the owner confirms the text.
"""
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, library, services
from .ai import guide
from .ai.guards import check_input
from .ai.provider import Provider
from .goal_types import NOT_AGREED
from .models import Goal, LearningPlan, LearningQuiz
from .security import Caller, own_goal

PLAN_PASSAGES, ANSWER_PASSAGES, QUIZ_PASSAGES = 6, 4, 5


def _passages(query: str, k: int) -> list[dict]:
    return [{"id": c.id, "title": c.doc_title, "section": c.section, "text": c.text} for c, _ in library.search(query, k)]


def source_info(chunk_id: str) -> dict:
    c = library.get(chunk_id)
    return {"id": chunk_id, "doc": c.doc, "doc_title": c.doc_title, "section": c.section} if c else {"id": chunk_id, "doc": None,
                                                                                                    "doc_title": "Removed from the library", "section": ""}


def _plan_out(p: LearningPlan) -> dict:
    return {"id": p.id, "goal_id": p.goal_id, "topic": p.topic, "provider": p.provider, "created_at": p.created_at.isoformat(),
            "steps": [{**s, "sources": [source_info(x) for x in s["sources"]]} for s in p.steps],
            "library_steps": sum(1 for s in p.steps if s["basis"] == "library"), "general_steps": sum(1 for s in p.steps if s["basis"] == "general")}


def _goal_query(g: Goal) -> str:
    return f"{g.title} {g.success_criteria or ''}".strip()


def overview(db: Session, caller: Caller) -> dict:
    goals = db.scalars(select(Goal).where(Goal.owner_id == caller.id).order_by(Goal.id)).all()
    out = []
    for g in sorted(goals, key=lambda g: (g.category != "Own Goals", g.id)):  # learning goals first
        plan = db.scalar(select(LearningPlan).where(LearningPlan.goal_id == g.id, LearningPlan.owner_id == caller.id)
                         .order_by(LearningPlan.id.desc()))
        hits = library.search(_goal_query(g), 3)
        out.append({"goal_id": g.id, "title": g.title, "category": g.category, "status": g.status, "agreed": g.status not in NOT_AGREED,
                    "library_matches": [source_info(c.id) for c, _ in hits], "plan": _plan_out(plan) if plan else None})
    return {"goals": out, "library": library.docs()}


def make_plan(db: Session, caller: Caller, goal_id: int, provider: Provider) -> dict:
    g = own_goal(db, caller, goal_id)
    passages = _passages(_goal_query(g), PLAN_PASSAGES)
    try:
        result = guide.plan(provider, g.title, passages)
    except guide.GuideFailed as e:
        raise HTTPException(503, f"The learning guide is unavailable: {e} Try again later.")
    p = LearningPlan(owner_id=caller.id, goal_id=g.id, topic=g.title, steps=result["steps"], provider=provider.name)
    db.add(p)
    db.flush()
    audit.record(db, caller.id, "learning.plan", "goal", g.id, provider=provider.name, steps=len(p.steps),
                 library_steps=sum(1 for s in p.steps if s["basis"] == "library"))
    db.commit()
    return {**_plan_out(p), "note": result["note"], "passages_found": len(passages)}


def _own_plan(db: Session, caller: Caller, plan_id: int) -> LearningPlan:
    p = db.get(LearningPlan, plan_id)
    if not p or p.owner_id != caller.id:
        raise HTTPException(404, "Not found")
    return p


def set_step(db: Session, caller: Caller, plan_id: int, week: int, done: bool) -> dict:
    p = _own_plan(db, caller, plan_id)
    steps = [dict(s) for s in p.steps]
    step = next((s for s in steps if s["week"] == week), None)
    if not step:
        raise HTTPException(404, "Not found")
    if not done and step.get("evidence_id"):
        raise HTTPException(409, "This step is already logged as evidence")
    step["done"] = done
    p.steps = steps
    audit.record(db, caller.id, "learning.step", "learning_plan", p.id, week=week, done=done)
    db.commit()
    return _plan_out(p)


def evidence_draft(db: Session, caller: Caller, plan_id: int, week: int) -> dict:
    p = _own_plan(db, caller, plan_id)
    step = next((s for s in p.steps if s["week"] == week), None)
    if not step:
        raise HTTPException(404, "Not found")
    if not step["done"]:
        raise HTTPException(409, "Mark the step as done first")
    srcs = [source_info(x) for x in step["sources"]]
    where = "; ".join(f"{s['doc_title']}: {s['section']}" for s in srcs) or "general knowledge, not from the library"
    return {"goal_id": p.goal_id, "evidence_type": "learning",
            "description": f"Completed learning step {week} for '{p.topic}': {step['title']}. {step['activity']} Source: {where}."}


def confirm_evidence(db: Session, caller: Caller, plan_id: int, week: int, description: str) -> dict:
    p = _own_plan(db, caller, plan_id)
    steps = [dict(s) for s in p.steps]
    step = next((s for s in steps if s["week"] == week), None)
    if not step:
        raise HTTPException(404, "Not found")
    if not step["done"]:
        raise HTTPException(409, "Mark the step as done first")
    if step.get("evidence_id"):
        raise HTTPException(409, "This step is already logged as evidence")
    ev = services.add_evidence(db, caller, p.goal_id, "learning", description, None)  # owner check and audit happen here
    step["evidence_id"] = ev["id"]
    p.steps = steps
    db.commit()
    return _plan_out(p)


def ask(db: Session, caller: Caller, question: str, provider: Provider) -> dict:
    question = check_input(question)
    passages = _passages(question, ANSWER_PASSAGES)
    try:
        result = guide.answer(provider, question, passages)
    except guide.GuideFailed as e:
        raise HTTPException(503, f"The learning guide is unavailable: {e} Try again later.")
    audit.record(db, caller.id, "learning.ask", "user", caller.id, provider=provider.name, in_library=result["in_library"],
                 passages=len(passages))  # the question itself is not logged
    db.commit()
    return {"parts": [{**pt, "sources": [source_info(x) for x in pt["sources"]]} for pt in result["parts"]],
            "in_library": result["in_library"], "passages_found": len(passages)}


def quiz_passages(query: str) -> list[dict]:
    """Best-matching passages; widened to the top document's other sections when fewer than 3 match."""
    passages = _passages(query, QUIZ_PASSAGES)
    if 0 < len(passages) < 3:
        d = library.doc(passages[0]["id"].split("#")[0])
        seen = {p["id"] for p in passages}
        passages += [{"id": s["id"], "title": d["title"], "section": s["section"], "text": s["text"]} for s in d["sections"] if s["id"] not in seen]
    return passages[:QUIZ_PASSAGES]


def make_quiz(db: Session, caller: Caller, goal_id: int | None, topic: str | None, provider: Provider) -> dict:
    if goal_id is not None:
        g = own_goal(db, caller, goal_id)
        topic = g.title
        query = _goal_query(g)
    else:
        topic = check_input(topic or "")
        query = topic
    passages = quiz_passages(query)
    if len(passages) < 3:
        raise HTTPException(422, "The library has no material on this topic yet, so there is no quiz. Ask the guide instead.")
    try:
        qs = guide.quiz(provider, topic, passages)
    except guide.GuideFailed as e:
        raise HTTPException(503, f"The learning guide is unavailable: {e} Try again later.")
    q = LearningQuiz(owner_id=caller.id, goal_id=goal_id, topic=topic[:200], questions=qs)
    db.add(q)
    db.flush()
    audit.record(db, caller.id, "learning.quiz", "learning_quiz", q.id, provider=provider.name, questions=len(qs))
    db.commit()
    return {"id": q.id, "topic": q.topic, "questions": [{"question": x["question"], "options": x["options"]} for x in qs]}  # no answers


def submit_quiz(db: Session, caller: Caller, quiz_id: int, answers: list[int]) -> dict:
    q = db.get(LearningQuiz, quiz_id)
    if not q or q.owner_id != caller.id:
        raise HTTPException(404, "Not found")
    if q.answers is not None:
        raise HTTPException(409, "This quiz is already submitted")
    if len(answers) != len(q.questions):
        raise HTTPException(422, f"Answer all {len(q.questions)} questions")
    results = []
    for x, a in zip(q.questions, answers):
        results.append({"question": x["question"], "options": x["options"], "chosen": a, "correct_index": x["answer_index"],
                        "correct": a == x["answer_index"], "explanation": x["explanation"], "source": source_info(x["source"])})
    q.answers = answers
    q.score = sum(r["correct"] for r in results)
    audit.record(db, caller.id, "learning.quiz_submit", "learning_quiz", q.id, score=q.score, of=len(results))
    db.commit()
    return {"id": q.id, "score": q.score, "of": len(results), "results": results}


def library_doc(slug: str) -> dict:
    d = library.doc(slug)
    if not d:
        raise HTTPException(404, "Not found")
    return d
