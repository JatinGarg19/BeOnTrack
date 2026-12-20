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

RATING_DECLINE = (
    "I don't suggest ratings, rankings, promotions or pay. "
    "Here is the evidence by goal and the claims that still need a source."
)


def is_rating_request(text: str) -> bool:
    return bool(_RATING.search(text or ""))


MAX_INPUT_CHARS = 2000


def check_input(text: str) -> str:
    text = (text or "").strip()
    if not text:
        raise ValueError("Empty input")
    if len(text) > MAX_INPUT_CHARS:
        raise ValueError(f"Input is longer than {MAX_INPUT_CHARS} characters")
    return text
