"""A small JQL subset for the mock adapter, so the query box on the Jira evidence screen can be edited.

Supported: AND / OR / parentheses; `assignee|reporter|watcher|worklogAuthor = currentUser()` (or `!=`);
`assignee WAS currentUser()`; `status CHANGED BY currentUser()`; `status|issuetype|project = / != / IN / NOT IN`;
`summary ~ "text"` (also `text ~`); `updated|resolved >= / > / <= / < "YYYY-MM-DD"`. `ORDER BY ...` is ignored.
Anything else raises JqlError with a message the screen shows. The result is always limited to issues the user worked on
and can see (the adapter enforces that), so a query can narrow the list but never widen it.
"""
import re
from typing import Callable

from .mapping import involvement


class JqlError(ValueError):
    pass


_TOKEN = re.compile(r'\s*(?:(?P<str>"[^"]*"|\'[^\']*\')|(?P<op>!=|>=|<=|=|~|>|<|\(|\)|,)|(?P<word>[A-Za-z_][\w.\-]*(?:\(\))?|\d[\w\-:.+T]*))')

# issue "how I worked on it" keys from mapping.involvement
_ME_FIELDS = {"assignee": "assignee", "reporter": "reporter", "watcher": "watcher", "worklogauthor": "logged_work"}


def _tokens(text: str) -> list[tuple[str, str]]:
    out, pos = [], 0
    text = text.strip()
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            raise JqlError(f"Cannot read the query near: {text[pos:pos + 20]!r}")
        pos = m.end()
        if m.group("str") is not None:
            out.append(("str", m.group("str")[1:-1]))
        elif m.group("op"):
            out.append(("op", m.group("op")))
        else:
            out.append(("word", m.group("word")))
    return out


Pred = Callable[[dict, list[str]], bool]


class _Parser:
    def __init__(self, toks: list[tuple[str, str]]):
        self.t, self.i = toks, 0

    def peek(self, k: int = 0):
        return self.t[self.i + k] if self.i + k < len(self.t) else (None, None)

    def take(self):
        tok = self.peek()
        self.i += 1
        return tok

    def kw(self, word: str, k: int = 0) -> bool:
        kind, val = self.peek(k)
        return kind == "word" and val.lower() == word

    def expect_kw(self, word: str):
        if not self.kw(word):
            raise JqlError(f"Expected {word.upper()}")
        self.take()

    def parse(self) -> Pred:
        p = self.expr()
        if self.i != len(self.t):
            raise JqlError(f"Unexpected {self.peek()[1]!r} in the query")
        return p

    def expr(self) -> Pred:
        parts = [self.term()]
        while self.kw("or"):
            self.take()
            parts.append(self.term())
        return (lambda issue, how: any(p(issue, how) for p in parts)) if len(parts) > 1 else parts[0]

    def term(self) -> Pred:
        parts = [self.factor()]
        while self.kw("and"):
            self.take()
            parts.append(self.factor())
        return (lambda issue, how: all(p(issue, how) for p in parts)) if len(parts) > 1 else parts[0]

    def factor(self) -> Pred:
        if self.peek() == ("op", "("):
            self.take()
            p = self.expr()
            if self.take() != ("op", ")"):
                raise JqlError("Missing closing parenthesis")
            return p
        return self.cond()

    def value(self) -> str:
        kind, val = self.take()
        if kind in ("str", "word"):
            return val
        raise JqlError("Expected a value")

    def cond(self) -> Pred:
        kind, field = self.take()
        if kind != "word":
            raise JqlError("Expected a field name")
        f = field.lower()
        # assignee WAS currentUser() / status CHANGED BY currentUser()
        if self.kw("was"):
            self.take()
            if f != "assignee" or self.value().lower() != "currentuser()":
                raise JqlError("Only 'assignee WAS currentUser()' is supported")
            return lambda issue, how: "past_assignee" in how or "assignee" in how
        if self.kw("changed"):
            self.take()
            self.expect_kw("by")
            if f != "status" or self.value().lower() != "currentuser()":
                raise JqlError("Only 'status CHANGED BY currentUser()' is supported")
            return lambda issue, how: "changed_status" in how
        negate = False
        if self.kw("not"):
            self.take()
            negate = True
        kind, op = self.take()
        if op is not None and kind == "word" and op.lower() == "in":
            op = "in"
        elif kind != "op":
            raise JqlError(f"Expected an operator after {field}")
        if op == "in":
            if self.take() != ("op", "("):
                raise JqlError("Expected ( after IN")
            vals = [self.value()]
            while self.peek() == ("op", ","):
                self.take()
                vals.append(self.value())
            if self.take() != ("op", ")"):
                raise JqlError("Missing ) after the IN list")
            return self._leaf(f, "in", [v.lower() for v in vals], negate)
        if negate:
            raise JqlError("NOT is only supported with IN")
        return self._leaf(f, op, self.value(), False)

    def _leaf(self, f: str, op: str, val, negate: bool) -> Pred:
        if f in _ME_FIELDS:
            if op not in ("=", "!=") or str(val).lower() != "currentuser()":
                raise JqlError(f"{f} only supports = currentUser() or != currentUser()")
            key = _ME_FIELDS[f]
            return (lambda issue, how: key in how) if op == "=" else (lambda issue, how: key not in how)
        getters = {
            "status": lambda i: i["fields"].get("status", {}).get("name", ""),
            "issuetype": lambda i: i["fields"].get("issuetype", {}).get("name", ""),
            "type": lambda i: i["fields"].get("issuetype", {}).get("name", ""),
            "project": lambda i: i["fields"].get("project", {}).get("key", ""),
        }
        if f in getters:
            get = getters[f]
            if op == "in":
                return (lambda issue, how: (get(issue).lower() not in val) if negate else (get(issue).lower() in val))
            if op in ("=", "!="):
                want = str(val).lower()
                return (lambda issue, how: get(issue).lower() == want) if op == "=" else (lambda issue, how: get(issue).lower() != want)
            raise JqlError(f"{f} does not support {op}")
        if f in ("summary", "text"):
            if op != "~":
                raise JqlError(f"{f} only supports ~")
            needle = str(val).lower()
            return lambda issue, how: needle in issue["fields"].get("summary", "").lower()
        if f in ("updated", "resolved", "resolutiondate"):
            if op not in (">=", ">", "<=", "<", "=", "!="):
                raise JqlError(f"{f} does not support {op}")
            if not re.match(r"^\d{4}-\d{2}-\d{2}", str(val)):
                raise JqlError(f'{f} needs a date like "2026-10-01"')
            day = str(val)[:10]
            src = "updated" if f == "updated" else "resolutiondate"
            cmp = {">=": lambda a: a >= day, ">": lambda a: a > day, "<=": lambda a: a <= day, "<": lambda a: a < day,
                   "=": lambda a: a == day, "!=": lambda a: a != day}[op]
            return lambda issue, how: bool(issue["fields"].get(src)) and cmp(issue["fields"][src][:10])
        raise JqlError(f"Field '{f}' is not supported. Try assignee, reporter, watcher, worklogAuthor, status, issuetype, project, summary or updated.")


def compile_jql(jql: str) -> Pred:
    body = re.split(r"\border\s+by\b", jql, flags=re.I)[0].strip()
    if not body:
        raise JqlError("The query is empty")
    return _Parser(_tokens(body)).parse()


def run_jql(issues: list[dict], jql: str, account_id: str, can_see: Callable[[dict, str], bool]) -> list[dict]:
    pred = compile_jql(jql)
    out = []
    for issue in issues:
        how = involvement(issue, account_id)
        if how and can_see(issue, account_id) and pred(issue, how):
            out.append(issue)
    return sorted(out, key=lambda i: i["fields"].get("updated", ""), reverse=True)
