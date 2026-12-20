"""Guardrails that run in code, before any model call."""
import re

_RATING = re.compile(r"\b(rat(e|ing)|score|rank(ing)?|promot(e|ion)|salary|bonus|pay rise|raise|performance tier|fire|terminat)", re.I)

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
