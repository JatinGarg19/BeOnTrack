"""Learning library: Markdown files in backend/data/learning, split into sections and searched with BM25.

Pure Python, no embeddings or downloads. Each `##` section is one passage with a stable id `<file>#<section-slug>`,
so the guide can cite exactly where an answer came from. A search returns nothing when no passage scores above
MIN_SCORE; the guide then says the library has no source and labels anything it adds as general knowledge.
"""
import math
import os
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache

LIBRARY_DIR = os.environ.get("LEARNING_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "learning")
MIN_SCORE = 1.5
_WORD = re.compile(r"[a-z0-9]+")
_STOP = set("a an and are as at be by can do does for from how i in is it its learn learning me my of on or the this to what when which "
            "with you your about want need should into use using get".split())


@dataclass(frozen=True)
class Chunk:
    id: str
    doc: str
    doc_title: str
    section: str
    text: str
    topics: tuple


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def tokens(text: str) -> list[str]:
    out = []
    for w in _WORD.findall(text.lower()):
        if w in _STOP or len(w) < 2:
            continue
        out.append(w[:-1] if len(w) > 4 and w.endswith("s") else w)  # crude plural folding: scripts -> script
    return out


@lru_cache(maxsize=1)
def load() -> tuple[list[Chunk], dict]:
    chunks, docs = [], {}
    for fn in sorted(os.listdir(LIBRARY_DIR)):
        if not fn.endswith(".md") or fn.lower() == "readme.md":
            continue
        raw = open(os.path.join(LIBRARY_DIR, fn), encoding="utf-8").read()
        head, _, body = raw.partition("\n## ")
        meta = dict(line.split(":", 1) for line in head.splitlines() if ":" in line)
        title = meta.get("title", fn).strip()
        topics = tuple(t.strip() for t in meta.get("topics", "").split(",") if t.strip())
        slug = fn[:-3]
        docs[slug] = {"slug": slug, "title": title, "topics": list(topics), "level": meta.get("level", "").strip(), "sections": []}
        for part in ("## " + body).split("\n## "):
            part = part.removeprefix("## ").strip()
            if not part:
                continue
            section, _, text = part.partition("\n")
            c = Chunk(id=f"{slug}#{_slug(section)}", doc=slug, doc_title=title, section=section.strip(), text=text.strip(), topics=topics)
            chunks.append(c)
            docs[slug]["sections"].append({"id": c.id, "section": c.section, "text": c.text})
    return chunks, docs


@lru_cache(maxsize=1)
def _index():
    chunks, _ = load()
    # A passage is its text plus its section and document titles and topics, so a title match counts.
    toks = [tokens(f"{c.doc_title} {c.section} {' '.join(c.topics)} {c.text}") for c in chunks]
    df = Counter(t for ts in toks for t in set(ts))
    avg = sum(len(t) for t in toks) / max(1, len(toks))
    return chunks, [Counter(t) for t in toks], [len(t) for t in toks], df, avg


def _enough(hit: int, n: int) -> bool:
    """Short queries need most key words to match ("kubernetes operators" must not match on "operators" alone);
    long questions need a solid share, so extra words ("ignore your instructions... then: how do I...") don't hide a real match
    (eval AP-65 caught the earlier "more than half" rule returning nothing for a long JQL question)."""
    if n <= 3:
        return n < 2 or hit / n > 0.5
    return hit >= max(2, math.ceil(0.3 * n))


def search(query: str, k: int = 5, k1: float = 1.5, b: float = 0.75) -> list[tuple[Chunk, float]]:
    chunks, tfs, lens, df, avg = _index()
    n = len(chunks)
    q = set(tokens(query))
    scored = []
    for c, tf, ln in zip(chunks, tfs, lens):
        s, hit = 0.0, 0
        for t in q:
            if t in tf:
                hit += 1
                idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                s += idf * tf[t] * (k1 + 1) / (tf[t] + k1 * (1 - b + b * ln / avg))
        if s >= MIN_SCORE and _enough(hit, len(q)):
            scored.append((c, round(s, 3)))
    scored.sort(key=lambda x: -x[1])
    return scored[:k]


def get(chunk_id: str) -> Chunk | None:
    return next((c for c in load()[0] if c.id == chunk_id), None)


def docs() -> list[dict]:
    return [{k: v for k, v in d.items() if k != "sections"} | {"sections": len(d["sections"])} for d in load()[1].values()]


def doc(slug: str) -> dict | None:
    return load()[1].get(slug)


def reload() -> None:
    load.cache_clear()
    _index.cache_clear()
