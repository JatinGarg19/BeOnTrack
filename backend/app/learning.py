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
from .models import Goal, LearningCards, LearningPlan, LearningPractice, LearningQuiz
from .security import Caller, own_goal

PLAN_PASSAGES, ANSWER_PASSAGES, QUIZ_PASSAGES = 6, 4, 5


def _passages(query: str, k: int) -> list[dict]:
    return [{"id": c.id, "title": c.doc_title, "section": c.section, "text": c.text} for c, _ in library.search(query, k)]


def retrieve(query: str, k: int, provider: Provider | None = None) -> tuple[list[dict], dict]:
    """Library search for the app. When the plain search finds fewer than 2 sections, the AI rewrites the question into search
    keywords (synonyms included) and a second search runs; results are merged, best match first. Returns the passages to send
    to the model and a record of the retrieval for the Sources panel."""
    hits = {c.id: (c, score) for c, score in library.search(query, k)}
    added: list[str] = []
    if provider is not None and len(hits) < 2:
        try:
            added = guide.expand_query(provider, query)
        except guide.GuideFailed:
            added = []
        if added:
            for c, score in library.search(" ".join(added), k):
                if c.id not in hits or score > hits[c.id][1]:
                    hits[c.id] = (c, score)
    ranked = sorted(hits.values(), key=lambda x: -x[1])[:k]
    passages = [{"id": c.id, "title": c.doc_title, "section": c.section, "text": c.text} for c, _ in ranked]
    info = {"query": query[:300], "added_terms": added,
            "retrieved": [{"id": c.id, "doc": c.doc, "doc_title": c.doc_title, "section": c.section, "score": round(score, 2)} for c, score in ranked]}
    return passages, info


def _with_used(info: dict, cited: set[str]) -> dict:
    """Marks which retrieved sections the AI actually cited."""
    return {**info, "retrieved": [{**r, "used": r["id"] in cited} for r in info["retrieved"]], "used": len(cited & {r["id"] for r in info["retrieved"]})}


def _topic(db: Session, caller: Caller, goal_id: int | None, topic: str | None) -> tuple[str, str, int | None]:
    """(topic text, search query, goal id) for a tool called on one of the caller's goals or on a free-text topic."""
    if goal_id is not None:
        g = own_goal(db, caller, goal_id)
        return g.title, _goal_query(g), g.id
    t = check_input(topic or "")
    return t, t, None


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
    passages, info = retrieve(_goal_query(g), PLAN_PASSAGES, provider)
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
    cited = {x for st in p.steps for x in st["sources"]}
    return {**_plan_out(p), "note": result["note"], "passages_found": len(passages), "retrieval": _with_used(info, cited)}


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
    passages, info = retrieve(question, ANSWER_PASSAGES, provider)
    try:
        result = guide.answer(provider, question, passages)
    except guide.GuideFailed as e:
        raise HTTPException(503, f"The learning guide is unavailable: {e} Try again later.")
    audit.record(db, caller.id, "learning.ask", "user", caller.id, provider=provider.name, in_library=result["in_library"],
                 passages=len(passages))  # the question itself is not logged
    db.commit()
    return {"parts": [{**pt, "sources": [source_info(x) for x in pt["sources"]]} for pt in result["parts"]],
            "in_library": result["in_library"], "passages_found": len(passages),
            "retrieval": _with_used(info, {x for pt in result["parts"] for x in pt["sources"]})}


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
    info = {"query": query[:300], "added_terms": [], "retrieved": [{"id": p["id"], "doc": p["id"].split("#")[0], "doc_title": p["title"],
                                                                     "section": p["section"], "score": None} for p in passages]}
    return {"id": q.id, "topic": q.topic, "questions": [{"question": x["question"], "options": x["options"]} for x in qs],  # no answers
            "retrieval": _with_used(info, {x["source"] for x in qs})}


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


# ---------------- study notes, flashcards, practice, weak areas ----------------

NOTES_PASSAGES, CARD_PASSAGES, PRACTICE_PASSAGES = 6, 6, 5
MAX_ATTEMPT = 6000


def _fail(e: Exception):
    raise HTTPException(503, f"The learning guide is unavailable: {e} Try again later.")


def make_notes(db: Session, caller: Caller, goal_id: int | None, topic: str | None, provider: Provider) -> dict:
    topic, query, gid = _topic(db, caller, goal_id, topic)
    passages, info = retrieve(query, NOTES_PASSAGES, provider)
    try:
        n = guide.notes(provider, topic, passages)
    except guide.GuideFailed as e:
        _fail(e)
    cited = {x for sec in ("key_points", "worked_example", "common_mistakes") for it in n[sec] for x in it["sources"]}
    audit.record(db, caller.id, "learning.notes", "goal" if gid else "user", gid or caller.id, provider=provider.name, cited=len(cited))
    db.commit()
    out = {k: [{**it, "sources": [source_info(x) for x in it["sources"]]} for it in n[k]] for k in ("key_points", "worked_example", "common_mistakes")}
    return {"topic": topic, **out, "check_questions": n["check_questions"], "retrieval": _with_used(info, cited)}


def _cards_out(c: LearningCards) -> dict:
    return {"id": c.id, "topic": c.topic, "goal_id": c.goal_id, "created_at": c.created_at.isoformat(),
            "cards": [{**x, "source": source_info(x["source"])} for x in c.cards],
            "counts": {k: sum(x["status"] == k for x in c.cards) for k in ("new", "knew", "review")}}


def make_cards(db: Session, caller: Caller, goal_id: int | None, topic: str | None, provider: Provider) -> dict:
    topic, query, gid = _topic(db, caller, goal_id, topic)
    passages, info = retrieve(query, CARD_PASSAGES, provider)
    if len(passages) < 2:
        raise HTTPException(422, "The library has too little material on this topic for flashcards. Try study notes or ask the guide.")
    try:
        cards = guide.flashcards(provider, topic, passages)
    except guide.GuideFailed as e:
        _fail(e)
    c = LearningCards(owner_id=caller.id, goal_id=gid, topic=topic[:200], cards=cards)
    db.add(c)
    db.flush()
    audit.record(db, caller.id, "learning.cards", "learning_cards", c.id, provider=provider.name, cards=len(cards))
    db.commit()
    return {**_cards_out(c), "retrieval": _with_used(info, {x["source"] for x in cards})}


def latest_cards(db: Session, caller: Caller, goal_id: int) -> dict | None:
    own_goal(db, caller, goal_id)
    c = db.scalar(select(LearningCards).where(LearningCards.owner_id == caller.id, LearningCards.goal_id == goal_id).order_by(LearningCards.id.desc()))
    return _cards_out(c) if c else None


def mark_card(db: Session, caller: Caller, cards_id: int, index: int, status: str) -> dict:
    c = db.get(LearningCards, cards_id)
    if not c or c.owner_id != caller.id:
        raise HTTPException(404, "Not found")
    if status not in ("knew", "review", "new") or not 0 <= index < len(c.cards):
        raise HTTPException(422, "status must be knew, review or new, for a card in the set")
    cards = [dict(x) for x in c.cards]
    cards[index]["status"] = status
    c.cards = cards
    db.commit()
    return _cards_out(c)


def _practice_out(p: LearningPractice) -> dict:
    fb = p.feedback
    if fb:
        fb = {**fb, **{k: [{**it, "sources": [source_info(x) for x in it["sources"]]} for it in fb[k]] for k in ("strengths", "improvements")}}
    return {"id": p.id, "topic": p.topic, "goal_id": p.goal_id, "task": {**p.task, "sources": [source_info(x) for x in p.task["sources"]]},
            "attempt": p.attempt, "feedback": fb, "created_at": p.created_at.isoformat()}


def make_practice(db: Session, caller: Caller, goal_id: int | None, topic: str | None, provider: Provider) -> dict:
    topic, query, gid = _topic(db, caller, goal_id, topic)
    passages, info = retrieve(query, PRACTICE_PASSAGES, provider)
    try:
        task = guide.practice(provider, topic, passages)
    except guide.GuideFailed as e:
        _fail(e)
    p = LearningPractice(owner_id=caller.id, goal_id=gid, topic=topic[:200], task=task)
    db.add(p)
    db.flush()
    audit.record(db, caller.id, "learning.practice", "learning_practice", p.id, provider=provider.name)
    db.commit()
    return {**_practice_out(p), "retrieval": _with_used(info, set(task["sources"]))}


def latest_practice(db: Session, caller: Caller, goal_id: int) -> dict | None:
    own_goal(db, caller, goal_id)
    p = db.scalar(select(LearningPractice).where(LearningPractice.owner_id == caller.id, LearningPractice.goal_id == goal_id)
                  .order_by(LearningPractice.id.desc()))
    return _practice_out(p) if p else None


def review_attempt(db: Session, caller: Caller, practice_id: int, attempt: str, provider: Provider) -> dict:
    p = db.get(LearningPractice, practice_id)
    if not p or p.owner_id != caller.id:
        raise HTTPException(404, "Not found")
    attempt = (attempt or "").strip()
    if not attempt:
        raise HTTPException(422, "Paste your attempt first")
    if len(attempt) > MAX_ATTEMPT:
        raise HTTPException(422, f"Keep the attempt under {MAX_ATTEMPT} characters")
    if guide.looks_secret(attempt):
        raise HTTPException(422, "Your attempt looks like it contains a password or key. Remove it (use an environment variable) and try again.")
    ids = list(p.task.get("sources") or [])
    passages = [{"id": c.id, "title": c.doc_title, "section": c.section, "text": c.text} for c in (library.get(x) for x in ids) if c]
    if len(passages) < 2:
        passages, _ = retrieve(p.topic + " " + p.task["task"], PRACTICE_PASSAGES, None)
    try:
        fb = guide.feedback(provider, p.task, attempt, passages)
    except guide.GuideFailed as e:
        _fail(e)
    p.attempt, p.feedback = attempt, fb
    audit.record(db, caller.id, "learning.practice_feedback", "learning_practice", p.id, provider=provider.name)  # attempt text not logged
    db.commit()
    return _practice_out(p)


def weak_areas(db: Session, caller: Caller, goal_id: int, provider: Provider) -> dict:
    """Library sections the learner missed in quizzes or marked "review again", worst first, with 1 to 3 next steps."""
    own_goal(db, caller, goal_id)
    stats: dict[str, dict] = {}

    def bump(src: str, missed: bool, where: str):
        s = stats.setdefault(src, {"id": src, "seen": 0, "missed": 0, "from": set()})
        s["seen"] += 1
        s["missed"] += int(missed)
        if missed:
            s["from"].add(where)

    for q in db.scalars(select(LearningQuiz).where(LearningQuiz.owner_id == caller.id, LearningQuiz.goal_id == goal_id,
                                                   LearningQuiz.answers.is_not(None))):
        for x, a in zip(q.questions, q.answers or []):
            bump(x["source"], a != x["answer_index"], "quiz")
    for c in db.scalars(select(LearningCards).where(LearningCards.owner_id == caller.id, LearningCards.goal_id == goal_id)):
        for x in c.cards:
            if x["status"] in ("knew", "review"):
                bump(x["source"], x["status"] == "review", "flashcards")
    weak = sorted((s for s in stats.values() if s["missed"]), key=lambda s: (-s["missed"] / s["seen"], -s["missed"]))[:5]
    sections = [{**source_info(s["id"]), "seen": s["seen"], "missed": s["missed"], "from": sorted(s["from"])} for s in weak]
    if not stats:
        return {"sections": [], "next_steps": [], "source": "rules", "checked": 0,
                "note": "Take a quiz or mark some flashcards first; weak areas come from your results."}
    if not sections:
        return {"sections": [], "next_steps": [], "source": "rules", "checked": len(stats),
                "note": "No weak areas: you got everything right so far. Try a practice task next."}
    passages = [{"id": c.id, "title": c.doc_title, "section": c.section, "text": c.text} for c in (library.get(s["id"]) for s in sections) if c]
    view = [{"id": s["id"], "section": s["section"], "doc": s["doc_title"], "missed": s["missed"], "seen": s["seen"]} for s in sections]
    try:
        steps, source = guide.next_steps(provider, view, passages), "ai"
    except guide.GuideFailed:
        steps = [{"text": f"Re-read '{s['section']}' in {s['doc_title']}, then retake the quiz.", "sources": [s["id"]], "basis": "library"}
                 for s in sections[:3]]
        source = "rules"
    return {"sections": sections, "checked": len(stats), "source": source, "note": None,
            "next_steps": [{**st, "sources": [source_info(x) for x in st["sources"]]} for st in steps]}
