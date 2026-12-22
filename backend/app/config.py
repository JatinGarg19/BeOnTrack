"""Settings read from environment variables. Secrets never have defaults in code."""
import os
from dataclasses import dataclass
from datetime import date

# Used when OLLAMA_MODEL is unset or blank, so MODEL_PROVIDER=ollama alone switches to the local model.
DEFAULT_OLLAMA_MODEL = "llama3.1:8b"


def _bool(name: str, default: bool) -> bool:
    v = os.environ.get(name)
    return default if v is None else v.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    database_url: str
    session_secret: str
    demo_mode: bool
    today: date
    model_provider: str  # claude | ollama | fake
    claude_model: str
    claude_effort: str
    ollama_url: str
    ollama_model: str
    jira_mode: str  # mock | cloud
    mock_jira_file: str
    cookie_secure: bool
    auto_link: bool  # link Jira issues to goals automatically on refresh (the employee can edit or remove each link)
    appraisal_agent: bool  # draft the self-appraisal with the tool-calling agent (falls back to the single-call draft)


def _load_dotenv() -> None:
    """Local development convenience: read the repo-root .env without overriding real environment variables."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".env")
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                if value.strip():
                    os.environ.setdefault(key.strip(), value.strip())


def load_settings() -> Settings:
    if os.environ.get("BEONTRACK_SKIP_DOTENV") != "1":
        _load_dotenv()
    secret = os.environ.get("SESSION_SECRET", "")
    if len(secret) < 32:
        raise RuntimeError("SESSION_SECRET must be set to a random value of at least 32 characters (see .env.example).")
    here = os.path.dirname(os.path.abspath(__file__))
    return Settings(
        database_url=os.environ.get("DATABASE_URL", "").strip(),  # Postgres; checked when the database is first opened (db.engine)
        session_secret=secret,
        demo_mode=_bool("DEMO_MODE", False),
        today=date.fromisoformat(os.environ.get("BEONTRACK_TODAY", "2026-12-21")),
        model_provider=(os.environ.get("MODEL_PROVIDER") or "claude").strip().lower(),
        claude_model=os.environ.get("CLAUDE_MODEL", "claude-opus-5-5"),
        claude_effort=os.environ.get("CLAUDE_EFFORT", "medium"),
        ollama_url=os.environ.get("OLLAMA_URL", "http://localhost:11434"),
        ollama_model=os.environ.get("OLLAMA_MODEL") or DEFAULT_OLLAMA_MODEL,
        jira_mode=os.environ.get("JIRA_MODE", "mock").lower(),
        mock_jira_file=os.environ.get("MOCK_JIRA_FILE", os.path.join(here, "..", "data", "mock_jira", "conn_issues.json")),
        cookie_secure=_bool("COOKIE_SECURE", False),
        auto_link=_bool("AUTO_LINK", True),
        appraisal_agent=_bool("APPRAISAL_AGENT", True),
    )


_settings: Settings | None = None


def settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = load_settings()
    return _settings


def reset_settings() -> None:
    """Used by tests after changing environment variables."""
    global _settings
    _settings = None
