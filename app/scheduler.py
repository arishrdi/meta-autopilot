"""Job terjadwal: publish postingan yang jatuh tempo, polling komentar, refresh token Threads."""
from __future__ import annotations

import json
import logging

from apscheduler.schedulers.background import BackgroundScheduler

from . import db, replier
from .config import settings
from .meta import MetaAPIError, ThreadsClient, get_clients

log = logging.getLogger("scheduler")


def publish_post_row(row) -> tuple[str, dict]:
    platforms = json.loads(row["platforms"])
    clients = get_clients()
    results: dict[str, dict] = {}
    for p in platforms:
        client = clients.get(p)
        if not client:
            results[p] = {"ok": False, "error": "platform belum dikonfigurasi di .env"}
            continue
        if settings.dry_run:
            results[p] = {"ok": True, "id": "DRY_RUN"}
            continue
        try:
            results[p] = {"ok": True, "id": client.publish(row["text"], row["image_url"])}
        except (MetaAPIError, Exception) as e:  # satu platform gagal tidak boleh menggagalkan yang lain
            results[p] = {"ok": False, "error": str(e)}
            log.error("Publish %s gagal: %s", p, e)
    oks = [r["ok"] for r in results.values()]
    status = "published" if all(oks) else ("partial" if any(oks) else "failed")
    return status, results


def publish_due_posts() -> None:
    for row in db.claim_due_posts():
        status, results = publish_post_row(row)
        db.finish_post(row["id"], status, results)
        log.info("Post #%s -> %s %s", row["id"], status, results)


def refresh_threads_token() -> None:
    client = get_clients().get("threads")
    if not isinstance(client, ThreadsClient):
        return
    try:
        db.kv_set("threads_token", client.refresh_token())
        log.info("Token Threads diperbarui")
    except MetaAPIError as e:
        log.error("%s", e)


def _safe(fn):
    def wrapper():
        try:
            fn()
        except Exception:  # jangan biarkan scheduler mati karena satu error
            log.exception("Job %s error", fn.__name__)
    wrapper.__name__ = fn.__name__
    return wrapper


def start() -> BackgroundScheduler:
    sched = BackgroundScheduler(timezone="UTC")
    sched.add_job(_safe(publish_due_posts), "interval", minutes=1, id="publish", max_instances=1, coalesce=True)
    sched.add_job(_safe(replier.poll_all), "interval", minutes=settings.poll_interval_minutes, id="poll",
                  max_instances=1, coalesce=True)
    sched.add_job(_safe(refresh_threads_token), "interval", days=7, id="threads_refresh", max_instances=1)
    sched.start()
    return sched
