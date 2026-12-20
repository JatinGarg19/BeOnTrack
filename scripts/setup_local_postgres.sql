-- Local BeOnTrack database and its two roles, on your existing Postgres server.
-- Run it through setup_local_postgres.ps1. Role passwords arrive as environment variables (read with \getenv),
-- never as command-line arguments. It changes no server configuration and no other database.
\set ON_ERROR_STOP on

\getenv app_pw BEONTRACK_APP_PW
\getenv mcp_pw BEONTRACK_MCP_PW
\if :{?app_pw}
\else
  DO $$ BEGIN RAISE EXCEPTION 'BEONTRACK_APP_PW is not set; run this through setup_local_postgres.ps1'; END $$;
\endif
\if :{?mcp_pw}
\else
  DO $$ BEGIN RAISE EXCEPTION 'BEONTRACK_MCP_PW is not set; run this through setup_local_postgres.ps1'; END $$;
\endif

-- Safety stop: never take over a role or database that is already there (on a shared server it may not be ours).
-- To re-run after a successful setup (for example to reset the passwords), use the script's -AllowExisting switch.
SELECT string_agg(item, ', ') AS existing,
       count(*) > 0 AS already_there
FROM (SELECT 'role ' || rolname AS item FROM pg_roles WHERE rolname IN ('beontrack', 'beontrack_mcp')
      UNION ALL
      SELECT 'database ' || datname FROM pg_database WHERE datname = 'beontrack') found \gset
\if :already_there
  \if :{?allow_existing}
    \echo 'Already present, reusing as asked: ' :existing
  \else
    \echo 'Stopped: already present on this server: ' :existing
    DO $$ BEGIN RAISE EXCEPTION 'beontrack role or database already exists; nothing was changed (use -AllowExisting only if they are from an earlier run of this script)'; END $$;
  \endif
\endif

-- App role: owns the database and its tables (the seed creates them).
SELECT 'CREATE ROLE beontrack LOGIN' WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'beontrack') \gexec
ALTER ROLE beontrack WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'app_pw';

-- MCP role: read and row-level writes only, no DDL; read-only unless a session asks for a write transaction.
SELECT 'CREATE ROLE beontrack_mcp LOGIN' WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'beontrack_mcp') \gexec
ALTER ROLE beontrack_mcp WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE CONNECTION LIMIT 3 PASSWORD :'mcp_pw';
ALTER ROLE beontrack_mcp SET default_transaction_read_only = on;
ALTER ROLE beontrack_mcp SET statement_timeout = '5s';

SELECT 'CREATE DATABASE beontrack OWNER beontrack ENCODING ''UTF8''' WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'beontrack') \gexec
REVOKE ALL ON DATABASE beontrack FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE beontrack TO beontrack;
GRANT CONNECT ON DATABASE beontrack TO beontrack_mcp;

\connect beontrack
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO beontrack_mcp;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO beontrack_mcp;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO beontrack_mcp;
-- Tables the app creates later (every seed --reset) get the same grants automatically.
ALTER DEFAULT PRIVILEGES FOR ROLE beontrack IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO beontrack_mcp;
ALTER DEFAULT PRIVILEGES FOR ROLE beontrack IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO beontrack_mcp;

SELECT 'BeOnTrack database and roles are ready' AS status;
