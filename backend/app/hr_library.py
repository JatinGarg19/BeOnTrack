"""HR documents as a searchable library: the Markdown files in backend/data/hr_docs, split into sections and searched with BM25.

Same approach as the learning library (app.library): pure Python, no embeddings or downloads. Each `##` section is one
passage with a stable id `<file>#<section-slug>`, so the HR assistant can cite exactly where an answer came from and the
screen can jump to that section. Text before the first `##` (apart from the "sample document" note) is an "Overview" section.
"""
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .library import Bm25, _slug, tokens

HR_DOCS = Path(__file__).resolve().parent.parent / "data" / "hr_docs"


@dataclass(frozen=True)
class Section:
    id: str
    slug: str
    title: str
    category: str
    section: str
    text: str


def _front_matter(raw: str) -> tuple[dict, str]:
    meta, body = {}, raw
    if raw.startswith("---"):
        head, body = raw[3:].split("\n---", 1)
        for line in head.strip().splitlines():
            key, _, value = line.partition(":")
            meta[key.strip()] = value.strip()
    return meta, body.strip()


@lru_cache(maxsize=1)
def load() -> list[Section]:
    out = []
    for path in sorted(HR_DOCS.glob("*.md")):
        meta, body = _front_matter(path.read_text(encoding="utf-8"))
        title, category = meta.get("title", path.stem), meta.get("category", "")
        intro, _, rest = ("\n" + body).partition("\n## ")
        intro = "\n".join(line for line in intro.strip().splitlines() if not line.startswith("> ")).strip()
        if intro:
            out.append(Section(f"{path.stem}#overview", path.stem, title, category, "Overview", intro))
        for part in ("## " + rest).split("\n## ") if rest else []:
            part = part.removeprefix("## ").strip()
            heading, _, text = part.partition("\n")
            if heading.strip():
                out.append(Section(f"{path.stem}#{_slug(heading)}", path.stem, title, category, heading.strip(), text.strip()))
    return out


# Words people search for that the documents spell differently. Both the documents and the query are mapped to the
# right-hand word, so "weightage" finds the "Weights" section and "deadline" finds "Key dates". Keep this list short and literal.
ALIASES = {
    "weightage": "weight", "weighting": "weight", "weighted": "weight",
    "rated": "rating", "rate": "rating",
    "deadline": "date", "due": "date", "dated": "date",
    "appraise": "appraisal", "appraised": "appraisal",
    "reviewer": "review", "reviewed": "review", "reviewing": "review",
    "objective": "goal", "target": "goal",
    "mentor": "mentoring", "mentored": "mentoring",
}


def terms(text: str) -> list[str]:
    """tokens() plus the aliases above: the words the HR document search actually compares."""
    return [ALIASES.get(t, t) for t in tokens(text)]


@lru_cache(maxsize=1)
def _index() -> Bm25:
    # A section is its text plus its heading, document title and category, so a title match counts.
    return Bm25([terms(f"{s.title} {s.category} {s.section} {s.text}") for s in load()])


# Words that frame a question about the documents rather than its topic ("what do the HR documents say about ratings?").
# Left in, they would count against a match, because BM25 here needs most of the query's words to appear in a section.
_FRAME = set("document documents doc docs hr say says said tell tells policy policies guide guideline guidelines rule rules our company "
             "there any where find explain mention mentioned written write".split())


def query_terms(query: str) -> list[str]:
    """The query as compared: question framing words dropped, then tokens and aliases."""
    words = [w for w in re.findall(r"[A-Za-z0-9]+", query) if w.lower() not in _FRAME]
    return terms(" ".join(words) or query)


# ---- The search skill: backend/data/skills/hr-doc-search/SKILL.md (override with HR_SEARCH_SKILL_FILE) ----
# Its "Meaning groups" table widens every search in code; the AI reads the whole file when a search still finds too little.
SKILL_FILE = Path(__file__).resolve().parent.parent / "data" / "skills" / "hr-doc-search" / "SKILL.md"
MAX_SKILL_CHARS = 20000
_skill: dict = {"path": None, "mtime": None, "text": "", "groups": []}


def _skill_path() -> Path:
    return Path(os.environ.get("HR_SEARCH_SKILL_FILE") or SKILL_FILE)


def load_skill() -> str:
    """The skill text without its front matter, re-read when the file changes (no restart needed)."""
    path = _skill_path()
    try:
        mtime = path.stat().st_mtime
        if _skill["path"] == str(path) and _skill["mtime"] == mtime:
            return _skill["text"]
        raw = path.read_text(encoding="utf-8-sig")
    except OSError:
        _skill.update(path=None, mtime=None, text="", groups=[])
        return ""  # no skill file: plain search still works
    text = re.sub(r"\A---\s*\n.*?\n---\s*\n", "", raw, flags=re.S).strip()[:MAX_SKILL_CHARS]
    _skill.update(path=str(path), mtime=mtime, text=text, groups=_parse_groups(text))
    return text


def _parse_groups(text: str) -> list[tuple[list[str], list[str]]]:
    """Rows of the "## Meaning groups" table: (phrases people use, words to search the documents for)."""
    _, _, after = text.partition("## Meaning groups")
    groups = []
    for line in after.split("\n## ")[0].splitlines():
        line = line.strip()
        if not line.startswith("|") or re.match(r"^\|\s*-", line):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 2 or cells[0].lower() == "people ask about":
            continue
        phrases = [x.strip().lower() for x in cells[0].split(",") if x.strip()]
        words = [x.strip() for x in cells[1].split(",") if x.strip()]
        if phrases and words:
            groups.append((phrases, words))
    return groups


def meaning_groups() -> list[tuple[list[str], list[str]]]:
    load_skill()
    return _skill["groups"]


def _mentions(query: str, phrase: str) -> bool:
    """True when the question uses the phrase: all its words (plurals folded, aliases not applied, so "goal" does not
    count as "target"), or the literal text for phrases that are only short or common words ("when", "1:1")."""
    want = set(tokens(phrase))
    if want:
        return want <= set(tokens(query))
    return re.search(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])", query.lower()) is not None


def guide_keywords(query: str) -> list[str]:
    """Words the search skill says to look for as well, for the phrases this question uses."""
    out = []
    for phrases, words in meaning_groups():
        if any(_mentions(query, p) for p in phrases):
            out += words
    return list(dict.fromkeys(out))


def retrieve(query: str, k: int = 6, ai_keywords: list[str] | None = None) -> tuple[list[tuple[Section, float]], dict]:
    """The question's own words first, then the sections found by the skill's meaning groups and any AI keywords.
    Returns the hits and what was searched besides the question, so the screen can show it."""
    sections, index = load(), _index()
    scores = dict(index.rank_tokens(query_terms(query), len(sections)))
    guide = guide_keywords(query)
    extra = guide + [w for w in (ai_keywords or []) if w not in guide]
    if extra:
        # A section that matches the question and its meaning words adds both scores, so it outranks one that only
        # shares a common word with the question ("goal" in "How much should each goal count?").
        for i, sc in index.rank_tokens(terms(" ".join(extra)), len(sections), require_most=False):
            scores[i] = round(scores.get(i, 0) + sc, 3)
    best = sorted(scores.items(), key=lambda x: -x[1])[:k]
    return [(sections[i], sc) for i, sc in best], {"guide": guide, "ai": list(ai_keywords or [])}


def search(query: str, k: int = 6) -> list[tuple[Section, float]]:
    return retrieve(query, k)[0]


def highlight_words(query: str, extra: list[str] | None = None) -> list[str]:
    """Word stems to highlight in results: what the query matches, alias forms ("weightage" -> "weight") and any words the
    search was widened with."""
    out = []
    for t in query_terms(query) + terms(" ".join(extra or [])):
        out += [t] + [a for a, target in ALIASES.items() if target == t]
    return [w for w in dict.fromkeys(out) if len(w) >= 3]


def get(section_id: str) -> Section | None:
    return next((s for s in load() if s.id == section_id), None)


def plain(text: str) -> str:
    """Markdown to one line of plain text for snippets: table rows become "a · b · c", list markers and bold are dropped."""
    lines = []
    for line in text.splitlines():
        line = line.strip()
        if not line or re.match(r"^\|\s*-", line):
            continue
        if line.startswith("|"):
            line = " · ".join(c.strip() for c in line.strip("|").split("|"))
        lines.append(re.sub(r"^(?:- |\d+\. )?(?:\[ \] )?", "", line).replace("**", ""))  # "- [ ] item" -> "item"
    return " ".join(lines)


def snippet(text: str, query: str, width: int = 220, extra: list[str] | None = None) -> str:
    """A window of the section's plain text around the first query word (or widening word) it contains."""
    flat = plain(text)
    words = highlight_words(query, extra)
    low = flat.lower()
    at = min((i for i in (low.find(w) for w in words) if i >= 0), default=0)
    start = max(0, at - width // 3)
    if start:
        start = flat.rfind(" ", 0, start) + 1
    piece = flat[start:start + width].rstrip()
    return ("… " if start else "") + piece + (" …" if start + width < len(flat) else "")


def reload() -> None:
    load.cache_clear()
    _index.cache_clear()
