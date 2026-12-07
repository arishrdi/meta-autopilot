"""Logika auto-reply: dedupe -> filter spam -> aturan kata kunci -> AI -> batas rate -> kirim."""
from __future__ import annotations

import logging
import re
from functools import lru_cache

from . import ai, db
from .config import settings
from .meta import Comment, MetaAPIError, get_clients

log = logging.getLogger("replier")

_CAPTION_FIELD = {"facebook": "message", "instagram": "caption", "threads": "text"}


def _contains(text: str, keyword: str) -> bool:
    # cocok di awal kata, agar imbuhan seperti "harganya"/"alamatnya" tetap terdeteksi
    return re.search(rf"(?<!\w){re.escape(keyword.lower())}", text.lower()) is not None


def match_rule(text: str, rules: dict) -> str | None:
    for rule in rules.get("rules", []):
        if any(_contains(text, kw) for kw in rule.get("keywords", [])):
            return rule["reply"]
    return None


def is_ignored(text: str, rules: dict) -> bool:
    return any(_contains(text, kw) for kw in rules.get("ignore_keywords", []))


@lru_cache(maxsize=256)
def _post_caption(platform: str, post_id: str) -> str:
    client = get_clients().get(platform)
    if not client:
        return ""
    field = _CAPTION_FIELD[platform]
    try:
        return client._req("GET", post_id, fields=field).get(field, "") or ""
    except MetaAPIError:
        return ""


def process_comment(client, c: Comment) -> str:
    """Proses satu komentar. Return status akhir."""
    if not db.reserve_comment(c.platform, c.comment_id, c.post_id, c.author, c.text):
        return "duplicate"

    rules = settings.reply_rules()
    text = (c.text or "").strip()

    if not text or is_ignored(text, rules):
        db.update_comment(c.platform, c.comment_id, action="skip", status="skipped", note="kosong / kata terlarang")
        return "skipped"

    template = match_rule(text, rules)
    if template:
        reply, source, action, note = template.replace("{name}", c.author or "").replace("  ", " "), "rule", "reply", "cocok aturan kata kunci"
    else:
        decision = ai.decide_reply(c.platform, c.author, text, _post_caption(c.platform, c.post_id) if c.post_id else None)
        source = f"ai:{decision.provider}" if decision.provider else "ai"
        reply, action, note = decision.reply, decision.action, decision.reason

    if action == "skip":
        db.update_comment(c.platform, c.comment_id, action="skip", status="skipped", source=source, note=note)
        return "skipped"
    if action == "escalate":
        db.update_comment(c.platform, c.comment_id, action="escalate", status="escalated", source=source, note=note, reply=reply)
        return "escalated"

    if db.replies_last_hour(c.platform) >= settings.max_replies_per_hour:
        db.update_comment(c.platform, c.comment_id, action="reply", status="escalated", source=source,
                          reply=reply, note="batas balasan per jam tercapai - silakan kirim manual")
        return "escalated"

    return send_reply(client, c.platform, c.comment_id, reply, source, note)


def send_reply(client, platform: str, comment_id: str, reply: str, source: str, note: str = "") -> str:
    if settings.dry_run:
        db.update_comment(platform, comment_id, action="reply", status="dry_run", source=source, reply=reply,
                          note=(note + " | DRY_RUN: tidak dikirim").strip(" |"))
        log.info("[DRY_RUN] %s %s -> %s", platform, comment_id, reply)
        return "dry_run"
    try:
        client.reply(comment_id, reply)
    except MetaAPIError as e:
        db.update_comment(platform, comment_id, action="reply", status="failed", source=source, reply=reply, note=str(e))
        log.error("Gagal membalas %s: %s", comment_id, e)
        return "failed"
    db.update_comment(platform, comment_id, action="reply", status="replied", source=source, reply=reply, note=note)
    return "replied"


def poll_all() -> dict[str, dict[str, int]]:
    """Cek komentar baru di semua platform (mode polling)."""
    summary: dict[str, dict[str, int]] = {}
    if not settings.auto_reply_enabled:
        return summary
    for platform, client in get_clients().items():
        counts: dict[str, int] = {}
        try:
            comments = client.recent_comments()
        except MetaAPIError as e:
            log.error("Gagal mengambil komentar %s: %s", platform, e)
            summary[platform] = {"error": 1}
            continue
        for c in sorted(comments, key=lambda x: x.created_at or db.now_utc()):
            if db.comment_seen(c.platform, c.comment_id):
                continue
            status = process_comment(client, c)
            counts[status] = counts.get(status, 0) + 1
        summary[platform] = counts
    if summary:
        log.info("Polling selesai: %s", summary)
    return summary
