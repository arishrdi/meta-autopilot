"""Konfigurasi aplikasi, dibaca dari environment / file .env."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _bool(name: str, default: bool) -> bool:
    val = os.getenv(name)
    if val is None or val == "":
        return default
    return val.strip().lower() in ("1", "true", "yes", "ya", "on")


def _int(name: str, default: int) -> int:
    val = os.getenv(name)
    return int(val) if val else default


@dataclass
class Settings:
    admin_user: str = field(default_factory=lambda: os.getenv("ADMIN_USER", "admin"))
    admin_password: str = field(default_factory=lambda: os.getenv("ADMIN_PASSWORD", ""))
    dry_run: bool = field(default_factory=lambda: _bool("DRY_RUN", True))

    meta_app_secret: str = field(default_factory=lambda: os.getenv("META_APP_SECRET", ""))
    webhook_verify_token: str = field(default_factory=lambda: os.getenv("META_WEBHOOK_VERIFY_TOKEN", ""))
    graph_version: str = field(default_factory=lambda: os.getenv("GRAPH_API_VERSION", "v23.0"))

    fb_page_id: str = field(default_factory=lambda: os.getenv("FB_PAGE_ID", ""))
    fb_token: str = field(default_factory=lambda: os.getenv("FB_PAGE_ACCESS_TOKEN", ""))

    ig_user_id: str = field(default_factory=lambda: os.getenv("IG_USER_ID", ""))
    ig_token: str = field(default_factory=lambda: os.getenv("IG_ACCESS_TOKEN", "") or os.getenv("FB_PAGE_ACCESS_TOKEN", ""))

    threads_user_id: str = field(default_factory=lambda: os.getenv("THREADS_USER_ID", ""))
    threads_token: str = field(default_factory=lambda: os.getenv("THREADS_ACCESS_TOKEN", ""))

    timezone: str = field(default_factory=lambda: os.getenv("TIMEZONE", "Asia/Jakarta"))
    ai_provider: str = field(default_factory=lambda: os.getenv("AI_PROVIDER", "claude").strip().lower())
    ai_fallback_provider: str = field(default_factory=lambda: os.getenv("AI_FALLBACK_PROVIDER", "").strip().lower())
    claude_model: str = field(default_factory=lambda: os.getenv("CLAUDE_MODEL", "claude-opus-5-5"))
    gemini_model: str = field(default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-3.8-flash"))

    auto_reply_enabled: bool = field(default_factory=lambda: _bool("AUTO_REPLY_ENABLED", True))
    poll_interval_minutes: int = field(default_factory=lambda: _int("POLL_INTERVAL_MINUTES", 5))
    max_replies_per_hour: int = field(default_factory=lambda: _int("MAX_REPLIES_PER_HOUR", 30))
    poll_recent_posts: int = field(default_factory=lambda: _int("POLL_RECENT_POSTS", 10))
    ignore_older_than_hours: int = field(default_factory=lambda: _int("IGNORE_COMMENTS_OLDER_THAN_HOURS", 48))

    db_path: Path = field(default_factory=lambda: Path(os.getenv("DB_PATH", str(BASE_DIR / "data" / "autopilot.db"))))
    @property
    def config_dir(self) -> Path:
        """Folder profil bisnis & aturan balasan.

        Urutan: CONFIG_DIR (jika diisi) -> data/config (di server, tidak ikut git) -> config/ (contoh di repo).
        """
        if os.getenv("CONFIG_DIR"):
            return Path(os.environ["CONFIG_DIR"])
        local = BASE_DIR / "data" / "config"
        return local if local.is_dir() else BASE_DIR / "config"

    @property
    def profile_path(self) -> Path:
        return self.config_dir / "business_profile.md"

    @property
    def rules_path(self) -> Path:
        return self.config_dir / "reply_rules.json"

    def enabled_platforms(self) -> list[str]:
        out = []
        if self.fb_page_id and self.fb_token:
            out.append("facebook")
        if self.ig_user_id and self.ig_token:
            out.append("instagram")
        if self.threads_user_id and self.threads_token:
            out.append("threads")
        return out

    def business_profile(self) -> str:
        try:
            return self.profile_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return ""

    def reply_rules(self) -> dict:
        try:
            return json.loads(self.rules_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"rules": [], "ignore_keywords": []}


settings = Settings()
