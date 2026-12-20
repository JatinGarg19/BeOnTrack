"""beontrack-postgres: an MCP server for the local BeOnTrack Postgres database (and nothing else).

Reads: list_tables, describe_table, query. Each runs in a read-only transaction with a 5 s timeout and a row cap.
Writes take two steps. preview_write runs one INSERT, UPDATE or DELETE inside a transaction, reports the rows it
would change and rolls back. commit_write applies it only with that preview's token, only within 10 minutes, and
only if it still changes the same number of rows. Every commit is appended to backend/logs/pg_mcp_writes.jsonl.

Defence in depth: the connecting role (beontrack_mcp) has no DDL rights and defaults to read-only transactions,
and this server refuses any host other than localhost and any database other than "beontrack".
Credentials come from BEONTRACK_MCP_DATABASE_URL (environment or the repo-root .env), never from this file.
"""
import datetime as dt
import decimal
import json
import os
import re
import secrets
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
from psycopg import sql
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT / ".env"
WRITE_LOG = ROOT / "backend" / "logs" / "pg_mcp_writes.jsonl"
DB_NAME = "beontrack"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
DEFAULT_ROWS, MAX_ROWS = 100, 500
MAX_CELL_CHARS = 300          # long values (photo data URLs, AI drafts) are shortened in results
MAX_WRITE_ROWS = 1000
PREVIEW_TTL_S = 600
READ_START = {"SELECT", "WITH", "TABLE", "VALUES", "EXPLAIN", "SHOW"}
WRITE_START = {"INSERT", "UPDATE", "DELETE"}

_pending: dict[str, dict] = {}

mcp = MCPServer(
    "beontrack-postgres",
    instructions=(
        "Local BeOnTrack Postgres database (synthetic demo data). Use list_tables and describe_table to learn the "
        "schema, then query for SELECTs. To change data, call preview_write, show the user the exact statement and "
        "rows_affected, and call commit_write only after the user says yes in chat. Schema changes are not possible."
    ),
)


# ---------------------------------------------------------------- connection and checks

def _database_url() -> str:
    url = os.environ.get("BEONTRACK_MCP_DATABASE_URL", "")
    if not url and ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            if line.startswith("BEONTRACK_MCP_DATABASE_URL="):
                url = line.split("=", 1)[1].strip()
    if not url:
        raise ValueError("BEONTRACK_MCP_DATABASE_URL is not set. Run scripts\\setup_local_postgres.ps1 first.")
    url = url.replace("postgresql+psycopg://", "postgresql://", 1)
    parts = urlsplit(url)
    if parts.hostname not in LOCAL_HOSTS or parts.path.lstrip("/") != DB_NAME:
        raise ValueError("This server only connects to the 'beontrack' database on localhost.")
    return url


def _connect(write: bool = False) -> psycopg.Connection:
    conn = psycopg.connect(_database_url(), connect_timeout=5, application_name="beontrack-postgres-mcp",
                           options="-c statement_timeout=5000 -c lock_timeout=2000 -c idle_in_transaction_session_timeout=15000")
    conn.read_only = not write
    with conn.cursor() as cur:
        cur.execute("SELECT current_database()")
        if cur.fetchone()[0] != DB_NAME:
            conn.close()
            raise ValueError("Connected to the wrong database; refusing to continue.")
    return conn


def _single_statement(text: str) -> tuple[str, str]:
    """Returns (statement without a trailing semicolon, its code part upper-cased with strings and comments blanked).
    Rejects more than one statement and dollar-quoted bodies."""
    s, code, i, n = text.strip(), [], 0, len(text.strip())
    if not s:
        raise ValueError("Empty statement.")
    while i < n:
        c = s[i]
        if c in "'\"":
            j = i + 1
            while j < n and not (s[j] == c and (j + 1 >= n or s[j + 1] != c)):
                j += 2 if s[j] == c else 1
            if j >= n:
                raise ValueError("Unterminated quoted string.")
            # string contents become \x01 (not whitespace, not a word character) so a trailing string is kept
            code.append("\x01" * (j - i + 1)) if c == "'" else code.append(s[i:j + 1])
            i = j + 1
        elif s.startswith("--", i):
            j = s.find("\n", i)
            j = n if j < 0 else j
            code.append(" " * (j - i))
            i = j
        elif s.startswith("/*", i):
            j = s.find("*/", i + 2)
            if j < 0:
                raise ValueError("Unterminated comment.")
            code.append(" " * (j + 2 - i))
            i = j + 2
        elif c == "$":
            raise ValueError("Dollar-quoted text and $ parameters are not supported here.")
        else:
            code.append(c)
            i += 1
    flat = "".join(code)
    body = flat.rstrip().rstrip(";").rstrip()
    if ";" in body:
        raise ValueError("Send one statement at a time.")
    return s[:len(body)], body.upper()  # the code part keeps every character position, so lengths line up


def _first_word(code: str) -> str:
    m = re.match(r"\s*\(*\s*([A-Z]+)", code)
    return m.group(1) if m else ""


def _cell(v):
    if v is None or isinstance(v, (bool, int, float)):
        return v
    if isinstance(v, decimal.Decimal):
        return str(v)
    if isinstance(v, (dt.date, dt.datetime, dt.time)):
        return v.isoformat()
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, (bytes, bytearray, memoryview)):
        return f"<{len(bytes(v))} bytes>"
    if isinstance(v, (dict, list)):
        s = json.dumps(v, default=str, ensure_ascii=False)
        return v if len(s) <= MAX_CELL_CHARS else s[:MAX_CELL_CHARS] + f"… ({len(s)} chars)"
    s = str(v)
    return s if len(s) <= MAX_CELL_CHARS else s[:MAX_CELL_CHARS] + f"… ({len(s)} chars)"


def _rows(cur, limit: int) -> tuple[list[str], list[list], bool]:
    cols = [d.name for d in cur.description] if cur.description else []
    got = cur.fetchmany(limit + 1) if cols else []
    return cols, [[_cell(v) for v in r] for r in got[:limit]], len(got) > limit


def _table_exists(cur, table: str) -> bool:
    cur.execute("SELECT 1 FROM information_schema.tables WHERE table_schema = 'public' AND table_name = %s", (table,))
    return cur.fetchone() is not None


def _fail(e: Exception):
    """Turns our refusals (ValueError) and Postgres errors into ToolError, the only kind whose message the SDK
    passes back to Claude; anything else stays an unexpected error."""
    if isinstance(e, ToolError):
        raise e
    if isinstance(e, psycopg.Error):
        diag = getattr(e, "diag", None)
        detail = f" ({diag.message_detail})" if diag and diag.message_detail else ""
        raise ToolError(f"Postgres: {str(e).strip().splitlines()[0]}{detail}") from None
    if isinstance(e, ValueError):
        raise ToolError(str(e)) from None
    raise e


# ---------------------------------------------------------------- read tools

@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def list_tables() -> dict:
    """Lists the BeOnTrack tables in the public schema with their exact row counts and column names."""
    try:
        with _connect() as conn, conn.cursor() as cur:
            cur.execute("""SELECT table_name, string_agg(column_name, ', ' ORDER BY ordinal_position)
                           FROM information_schema.columns WHERE table_schema = 'public'
                           GROUP BY table_name ORDER BY table_name""")
            tables = cur.fetchall()
            out = []
            for name, cols in tables:
                cur.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(name)))
                out.append({"table": name, "rows": cur.fetchone()[0], "columns": cols})
            return {"database": DB_NAME, "tables": out}
    except Exception as e:  # noqa: BLE001
        _fail(e)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def describe_table(table: str) -> dict:
    """Shows one table's columns (type, nullable, default), primary key, foreign keys and indexes."""
    try:
        with _connect() as conn, conn.cursor() as cur:
            if not _table_exists(cur, table):
                raise ValueError(f"No table named '{table}' in the public schema. Call list_tables to see them.")
            cur.execute("""SELECT column_name, data_type, is_nullable = 'YES', column_default
                           FROM information_schema.columns WHERE table_schema = 'public' AND table_name = %s
                           ORDER BY ordinal_position""", (table,))
            columns = [{"name": n, "type": t, "nullable": nl, "default": d} for n, t, nl, d in cur.fetchall()]
            cur.execute("""SELECT con.contype, pg_get_constraintdef(con.oid) FROM pg_constraint con
                           JOIN pg_class rel ON rel.oid = con.conrelid JOIN pg_namespace ns ON ns.oid = rel.relnamespace
                           WHERE ns.nspname = 'public' AND rel.relname = %s AND con.contype IN ('p', 'f', 'u')
                           ORDER BY con.contype, con.conname""", (table,))
            cons = cur.fetchall()
            cur.execute("SELECT indexdef FROM pg_indexes WHERE schemaname = 'public' AND tablename = %s ORDER BY indexname", (table,))
            return {"table": table, "columns": columns,
                    "primary_key": [d for t, d in cons if t == "p"],
                    "unique": [d for t, d in cons if t == "u"],
                    "foreign_keys": [d for t, d in cons if t == "f"],
                    "indexes": [r[0] for r in cur.fetchall()]}
    except Exception as e:  # noqa: BLE001
        _fail(e)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def query(sql_text: str, max_rows: int = DEFAULT_ROWS) -> dict:
    """Runs one read-only statement (SELECT, WITH, TABLE, VALUES, EXPLAIN or SHOW) and returns up to max_rows rows
    (at most 500). Runs in a read-only transaction with a 5 second timeout; long values are shortened."""
    try:
        stmt, code = _single_statement(sql_text)
        if _first_word(code) not in READ_START:
            raise ValueError("query runs read-only statements only. For INSERT, UPDATE or DELETE use preview_write.")
        limit = max(1, min(int(max_rows), MAX_ROWS))
        started = time.perf_counter()
        with _connect() as conn, conn.cursor() as cur:
            cur.execute(stmt)
            cols, rows, more = _rows(cur, limit)
            conn.rollback()
        return {"columns": cols, "rows": rows, "returned": len(rows), "truncated": more,
                "ms": round((time.perf_counter() - started) * 1000)}
    except Exception as e:  # noqa: BLE001
        _fail(e)


# ---------------------------------------------------------------- guarded writes

def _check_write(sql_text: str) -> str:
    stmt, code = _single_statement(sql_text)
    word = _first_word(code)
    if word not in WRITE_START:
        raise ValueError("Only one INSERT, UPDATE or DELETE can be written. Schema changes (CREATE, ALTER, DROP, "
                         "TRUNCATE) are not allowed.")
    if word in {"UPDATE", "DELETE"} and not re.search(r"\bWHERE\b", code):
        raise ValueError(f"{word} needs a WHERE clause, so it cannot change a whole table by accident.")
    return stmt


def _run_write(stmt: str) -> tuple[int, list[str], list[list], psycopg.Connection]:
    """Runs the statement in an open read-write transaction; the caller commits or rolls back and closes."""
    conn = _connect(write=True)
    try:
        with conn.cursor() as cur:
            cur.execute(stmt)
            count = cur.rowcount
            cols, rows, _ = _rows(cur, 20)
        return count, cols, rows, conn
    except Exception:
        conn.rollback()
        conn.close()
        raise


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False))
def preview_write(sql_text: str) -> dict:
    """Step 1 of a data change. Runs one INSERT, UPDATE or DELETE inside a transaction, reports how many rows it
    would change (plus up to 20 RETURNING rows), then rolls back so nothing changes. UPDATE and DELETE need a WHERE.
    Show the user the statement and rows_affected, and ask before calling commit_write with the returned token."""
    try:
        stmt = _check_write(sql_text)
        count, cols, rows, conn = _run_write(stmt)
        conn.rollback()
        conn.close()
        if count > MAX_WRITE_ROWS:
            raise ValueError(f"This would change {count} rows; the limit is {MAX_WRITE_ROWS}. Narrow the WHERE clause.")
        now = time.time()
        for k in [k for k, p in _pending.items() if p["expires"] < now]:
            _pending.pop(k, None)
        token = secrets.token_urlsafe(9)
        _pending[token] = {"sql": stmt, "rows": count, "expires": now + PREVIEW_TTL_S}
        return {"token": token, "statement": stmt, "rows_affected": count,
                "returning": {"columns": cols, "rows": rows} if cols else None,
                "expires_in_seconds": PREVIEW_TTL_S, "committed": False,
                "next_step": "Nothing was changed. Ask the user to confirm this statement and row count before commit_write."}
    except Exception as e:  # noqa: BLE001
        _fail(e)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False))
def commit_write(token: str) -> dict:
    """Step 2 of a data change: applies the statement from preview_write. Call it only after the user has seen the
    preview and said yes. Refuses an unknown or expired token, or a statement that would now change a different
    number of rows than the preview showed."""
    p = _pending.pop(token, None)
    if not p:
        raise ToolError("Unknown or already used token. Run preview_write again.")
    if p["expires"] < time.time():
        raise ToolError("That preview expired (10 minutes). Run preview_write again.")
    try:
        count, cols, rows, conn = _run_write(p["sql"])
        if count != p["rows"]:
            conn.rollback()
            conn.close()
            raise ValueError(f"The data changed since the preview: this would now change {count} rows, not "
                             f"{p['rows']}. Nothing was written; run preview_write again.")
        conn.commit()
        conn.close()
        WRITE_LOG.parent.mkdir(parents=True, exist_ok=True)
        with WRITE_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"at": dt.datetime.now().isoformat(timespec="seconds"), "rows": count, "sql": p["sql"]}) + "\n")
        return {"committed": True, "rows_affected": count, "statement": p["sql"],
                "returning": {"columns": cols, "rows": rows} if cols else None}
    except Exception as e:  # noqa: BLE001
        _fail(e)


if __name__ == "__main__":
    mcp.run()
