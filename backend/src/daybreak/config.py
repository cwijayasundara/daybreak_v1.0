import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BACKEND_ROOT = Path(__file__).resolve().parents[2]
# Project-level .env first (OPENAI_API_KEY lives there), then backend/.env overrides.
# Tool servers are started with DAYBREAK_DOTENV=off: they get only the settings handed to them, not every secret.
if os.environ.get("DAYBREAK_DOTENV") != "off":
    load_dotenv(BACKEND_ROOT.parent / ".env")
    load_dotenv(BACKEND_ROOT / ".env", override=True)

LOOPBACK = {"127.0.0.1", "localhost", "::1"}


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    main_model: str
    judge_model: str
    ollama_num_ctx: int
    ollama_think: bool
    skills_dir: Path
    catalogue_dir: Path
    web_dist: Path
    database_url: str | None = None
    registry_schema: str | None = None
    s3_bucket: str | None = None
    s3_endpoint_url: str | None = None
    s3_prefix: str = ""
    s3_access_key: str | None = None
    s3_secret_key: str | None = None
    s3_region: str | None = None
    browser_check: str = "required"
    slots: int = 11
    lantern_model: str = "openai:gpt-6-luna"
    lanterns: str = "on"            # on: this server runs the Lantern scheduler; off: API only
    lantern_tick: float = 15.0      # seconds between scheduler checks
    lantern_timeout: float = 300.0  # longest a single Lantern run may take
    secret_key: str | None = None   # encrypts stored secrets (webhook signing secrets); keep it in the root .env
    secret_key_fallbacks: tuple[str, ...] = ()   # decrypt-only keys during a rotation (see secret_keys.py)
    public_url: str = "http://127.0.0.1:8010"    # links in emails and Slack messages
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_from: str = "daybreak@example.com"
    smtp_security: str = "starttls"              # starttls | ssl | none
    smtp_user: str | None = None
    smtp_password: str | None = None
    slack_bot_token: str | None = None
    slack_api_url: str = "https://slack.com/api"
    slack_signing_secret: str | None = None      # verifies Slack button clicks (approve from Slack)
    slack_team_id: str | None = None             # if set, clicks from any other Slack workspace are refused
    slack_users: tuple[tuple[str, str], ...] = ()    # Daybreak user -> Slack member ID (the directory)
    delivery_content: str = "full"               # full: message text in email/Slack; link: a pointer only
    dev_login: bool = True          # sign in as any demo user without a password (local development only)


def _dev_login() -> bool:
    """Password-free sign-in: on when the server listens on this machine only, unless DAYBREAK_DEV_LOGIN says."""
    choice = os.environ.get("DAYBREAK_DEV_LOGIN")
    return choice == "on" if choice else os.environ.get("DAYBREAK_HOST", "127.0.0.1") in LOOPBACK


def load_settings() -> Settings:
    return Settings(
        data_dir=Path(os.environ.get("DAYBREAK_DATA_DIR", BACKEND_ROOT / ".daybreak-data")).resolve(),
        main_model=os.environ.get("DAYBREAK_MAIN_MODEL", "openai:gpt-6-luna"),
        judge_model=os.environ.get("DAYBREAK_JUDGE_MODEL", "openai:gpt-6.1-terra"),
        ollama_num_ctx=int(os.environ.get("DAYBREAK_OLLAMA_NUM_CTX", "65536")),
        ollama_think=os.environ.get("DAYBREAK_OLLAMA_THINK", "0") == "1",
        skills_dir=BACKEND_ROOT / "skills",
        catalogue_dir=BACKEND_ROOT / "catalogue",
        web_dist=BACKEND_ROOT.parent / "web" / "dist",
        # Postgres for the LangGraph checkpointer and store; unset falls back to SQLite files in data_dir.
        database_url=os.environ.get("DAYBREAK_DATABASE_URL") or None,
        # Optional Postgres schema for the platform registry (tests use a throwaway one per test).
        registry_schema=os.environ.get("DAYBREAK_REGISTRY_SCHEMA") or None,
        # App files in S3-compatible object storage; unset falls back to data_dir/objects.
        # Credentials: DAYBREAK_S3_ACCESS_KEY_ID / DAYBREAK_S3_SECRET_ACCESS_KEY, else the standard AWS credential chain.
        s3_bucket=os.environ.get("DAYBREAK_S3_BUCKET") or None,
        s3_endpoint_url=os.environ.get("DAYBREAK_S3_ENDPOINT_URL") or None,
        s3_prefix=os.environ.get("DAYBREAK_S3_PREFIX", ""),
        s3_access_key=os.environ.get("DAYBREAK_S3_ACCESS_KEY_ID") or None,
        s3_secret_key=os.environ.get("DAYBREAK_S3_SECRET_ACCESS_KEY") or None,
        s3_region=os.environ.get("DAYBREAK_S3_REGION") or None,
        # required: the gate fails if the browser cannot run; optional: it warns; off: skip it
        browser_check=os.environ.get("DAYBREAK_BROWSER_CHECK", "required"),
        # Lanterns (persistent agents): model, whether this server runs the scheduler, tick and per-run timeout
        lantern_model=os.environ.get("DAYBREAK_LANTERN_MODEL")
        or os.environ.get("DAYBREAK_MAIN_MODEL", "openai:gpt-6-luna"),
        lanterns=os.environ.get("DAYBREAK_LANTERNS", "on"),
        lantern_tick=float(os.environ.get("DAYBREAK_LANTERN_TICK", "15")),
        lantern_timeout=float(os.environ.get("DAYBREAK_LANTERN_TIMEOUT", "300")),
        secret_key=os.environ.get("DAYBREAK_SECRET_KEY") or None,
        secret_key_fallbacks=tuple(k.strip() for k in os.environ.get("DAYBREAK_SECRET_KEY_FALLBACKS", "").split(",")
                                   if k.strip()),
        # Email and Slack delivery of Lantern messages (opt-in per person). Secrets go in the root .env.
        public_url=os.environ.get("DAYBREAK_PUBLIC_URL", "http://127.0.0.1:8010"),
        smtp_host=os.environ.get("DAYBREAK_SMTP_HOST") or None,
        smtp_port=int(os.environ.get("DAYBREAK_SMTP_PORT", "587")),
        smtp_from=os.environ.get("DAYBREAK_SMTP_FROM", "daybreak@example.com"),
        smtp_security=os.environ.get("DAYBREAK_SMTP_SECURITY", "starttls"),
        smtp_user=os.environ.get("DAYBREAK_SMTP_USER") or None,
        smtp_password=os.environ.get("DAYBREAK_SMTP_PASSWORD") or None,
        slack_bot_token=os.environ.get("DAYBREAK_SLACK_BOT_TOKEN") or None,
        slack_api_url=os.environ.get("DAYBREAK_SLACK_API_URL", "https://slack.com/api"),
        slack_signing_secret=os.environ.get("DAYBREAK_SLACK_SIGNING_SECRET") or None,
        slack_team_id=os.environ.get("DAYBREAK_SLACK_TEAM_ID") or None,
        slack_users=tuple(tuple(p.split("=", 1)) for p in os.environ.get("DAYBREAK_SLACK_USERS", "").split(",")
                          if "=" in p),
        delivery_content=os.environ.get("DAYBREAK_DELIVERY_CONTENT", "full"),
        dev_login=_dev_login(),
    )
