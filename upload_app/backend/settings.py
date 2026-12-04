"""Paths and options. Everything can be overridden with environment variables (tests pass a Settings)."""

import os
from dataclasses import dataclass, field
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
ROOT = BACKEND_DIR.parent.parent          # project root: input_data\, scripts\, .env


def _origins() -> list[str]:
    raw = os.getenv("UPLOAD_CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000")
    return [o.strip() for o in raw.split(",") if o.strip()]


@dataclass
class Settings:
    # folder the pipeline reads (input_data\<source>.xlsx); archive\ lives inside it
    input_dir: Path = field(default_factory=lambda: Path(os.getenv("UPLOAD_INPUT_DIR", ROOT / "input_data")))
    # checked-but-not-yet-sent files wait here as <check_id>.<ext> (+ <check_id>.json)
    staging_dir: Path = field(default_factory=lambda: Path(os.getenv("UPLOAD_STAGING_DIR", BACKEND_DIR / "staging")))
    # None -> a random secret is generated at startup (sessions end when the backend restarts)
    jwt_secret: str | None = field(default_factory=lambda: os.getenv("UPLOAD_JWT_SECRET") or None)
    session_hours: int = 8
    cookie_name: str = "upload_session"
    max_upload_bytes: int = 25 * 1024 * 1024
    check_ttl_seconds: int = 3600
    # only needed for `npm run dev` (page on :3000, API on :8010); the built page is same-origin
    cors_origins: list[str] = field(default_factory=_origins)
    # the exported web page (`npm run build` in upload_app\frontend); served at /
    ui_dir: Path = field(default_factory=lambda: Path(os.getenv("UPLOAD_UI_DIR", BACKEND_DIR.parent / "frontend" / "out")))
    # "oracle" (UPLOAD_LOG table) or "memory" (no database, for trying the app without Oracle)
    log_store: str = field(default_factory=lambda: os.getenv("UPLOAD_LOG_STORE", "oracle").lower())
    # dbt artifacts (manifest.json + catalog.json from `dbt docs generate`) for the data catalog
    dbt_target_dir: Path = field(default_factory=lambda: Path(os.getenv("UPLOAD_DBT_TARGET_DIR", ROOT / "dbt_project" / "target")))
    # the business rules: one dbt test file per rule (written by the Rules page)
    rules_dir: Path = field(default_factory=lambda: Path(os.getenv(
        "UPLOAD_RULES_DIR", ROOT / "dbt_project" / "tests" / "business_rules")))

    # dbt bronze sources: sources.yml (by hand) + _auto_sources.yml (written by auto_sources.py).
    # None -> models\bronze next to the dbt target folder
    bronze_sources_dir: Path | None = field(default_factory=lambda: (
        Path(os.environ["UPLOAD_BRONZE_SOURCES_DIR"]) if os.getenv("UPLOAD_BRONZE_SOURCES_DIR") else None))

    def __post_init__(self):
        if self.bronze_sources_dir is None:
            self.bronze_sources_dir = Path(self.dbt_target_dir).parent / "models" / "bronze"

    @property
    def archive_dir(self) -> Path:
        return self.input_dir / "archive"
