"""Offline checks for the statement guard in server.py (no database needed): python tools\\pg_mcp\\test_checks.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import server as s  # noqa: E402

ok = [
    ("select * from users;", "SELECT"),
    ("  -- note\n SELECT 'a;b' AS x  ", "SELECT"),
    ("with t as (select 1) select * from t", "WITH"),
    ("(select 1)", "SELECT"),
]
for text, word in ok:
    stmt, code = s._single_statement(text)
    assert s._first_word(code) == word, (text, code)
assert s._single_statement("select 'it''s; fine'")[0] == "select 'it''s; fine'"
assert s._check_write("update users set title = 'x' where id = 3;") == "update users set title = 'x' where id = 3"

bad_reads = ["select 1; drop table users", "select $$x$$", "select 'open", "/* open select 1", ""]
for text in bad_reads:
    try:
        s._single_statement(text)
    except ValueError:
        continue
    raise AssertionError(f"should refuse: {text!r}")

bad_writes = ["drop table users", "truncate users", "alter table users add x int", "update users set title = 'x'",
              "delete from users", "delete from users -- where id = 1", "update users set note = 'where' ",
              "select 1", "insert into a values (1); delete from b where 1=1", "create table x (id int)"]
for text in bad_writes:
    try:
        s._check_write(text)
    except ValueError:
        continue
    raise AssertionError(f"should refuse write: {text!r}")

for host_url in ["postgresql://u:p@db.example.com:5432/beontrack", "postgresql://u:p@localhost:5432/postgres"]:
    import os
    os.environ["BEONTRACK_MCP_DATABASE_URL"] = host_url
    try:
        s._database_url()
    except ValueError:
        continue
    raise AssertionError(f"should refuse URL: {host_url}")
print("statement guard: all checks passed")
