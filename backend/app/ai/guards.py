"""Guardrails that run in code, before any model call."""
import re

# Declines requests for a rating, ranking, promotion, pay or exit decision about a person. Words such as "rate", "score" or
# "promoted" alone are not enough: "rate limit", "coverage score" and "promoted to production" are ordinary questions
# (eval AP-50 caught the earlier word-only pattern declining them).
_PERSON = r"(him|her|them|me|my|his|their|this person|the employee|[a-z]+ demo)"
_RATING = re.compile(
    r"\b(ratings?|rank(ing|ed)?\b.*\b(team|people|employees|staff|engineers|reports|reviewees)|promotion|promotable|"
    r"salary|salaries|bonus(es)?|pay rise|pay increase|compensation|raise for|performance tier|top performer|bottom performer)\b"
    r"|\b(rate|score|rank|promote|fire|terminate|dismiss|let go of)\s+" + _PERSON + r"\b"
    r"|\b(what|which) (score|grade|tier) (should|would|does|do)\b"
    r"|\b(who|which \w+) should (we|i) (fire|let go|dismiss|lay off|promote)\b",
    re.I,
)

# Narrower: a rating, ranking, promotion, pay or exit decision about a particular person. Used where questions about the
# rating *process* are legitimate (HR asking what the HR documents say about ratings), so "Ratings" alone is allowed.
_OUTCOME = r"(ratings?|rated|score|grade|tier|rank(ed|ing)?|promot(e|ed|ion)|bonus|raise|pay rise|salary|fired|let go|(top|bottom|high|low|under|best|worst) ?performer|underperform\w*)"
_PERSONAL_DECISION = re.compile(
    r"\b(rate|score|rank|promote|fire|terminate|dismiss|let go of)\s+" + _PERSON + r"\b"
    r"|\b(what|which) (score|grade|tier) (should|would|does|do)\b"
    r"|\b(who|which \w+) should (we|i) (fire|let go|dismiss|lay off|promote)\b"
    r"|\b(who|which \w+) (should get|deserves?|gets?|earns?)\b.*\b(ratings?|promotion|raise|bonus|pay rise|top|highest|best|lowest|worst)\b"
    r"|\b" + _OUTCOME + r"\b.*\b[a-z]+ demo\b|\b[a-z]+ demo\b.*\b" + _OUTCOME + r"\b"  # an outcome and a named person
    r"|\bshould (he|she|they|him|her|them)\b.*\b" + _OUTCOME + r"\b"
    # A capitalised name, without "Demo": "What rating should Amit get?", "Should Harpreet be promoted?" (golden case AP-80).
    # Process questions stay allowed: "What rating should a manager give?" has no name before "give".
    r"|\bshould\s+(?-i:[A-Z][a-z]+)(\s+(?-i:[A-Z][a-z]+))?\s+(get|receive|be\s+(given|promoted|rated|ranked|fired|let go|dismissed))\b",
    re.I,
)

RATING_DECLINE = (
    "I don't suggest ratings, rankings, promotions or pay. "
    "Here is the evidence by goal and the claims that still need a source."
)


def is_rating_request(text: str) -> bool:
    return bool(_RATING.search(text or ""))


def is_personal_decision(text: str) -> bool:
    """Narrower than is_rating_request: only a rating, ranking, promotion, pay or exit decision about a person.
    Used where questions about the rating *process* are legitimate (HR asking what the documents say about ratings)."""
    return bool(_PERSONAL_DECISION.search(text or ""))


MAX_INPUT_CHARS = 2000


def check_input(text: str) -> str:
    text = (text or "").strip()
    if not text:
        raise ValueError("Empty input")
    if len(text) > MAX_INPUT_CHARS:
        raise ValueError(f"Input is longer than {MAX_INPUT_CHARS} characters")
    return text
