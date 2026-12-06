"""Klien Meta Graph API untuk Facebook Page, Instagram (Business/Creator) dan Threads.

Referensi endpoint:
- Facebook Page : POST /{page-id}/feed, POST /{page-id}/photos, GET /{post-id}/comments, POST /{comment-id}/comments
- Instagram     : POST /{ig-user-id}/media -> POST /{ig-user-id}/media_publish, GET /{media-id}/comments,
                  POST /{ig-comment-id}/replies
- Threads       : POST /{threads-user-id}/threads -> POST /{threads-user-id}/threads_publish,
                  GET /{media-id}/replies, balasan = container dengan reply_to_id lalu publish
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import httpx2 as httpx

from . import db
from .config import settings

log = logging.getLogger("meta")

TIMEOUT = httpx.Timeout(60.0, connect=10.0)


class MetaAPIError(Exception):
    pass


@dataclass
class Comment:
    platform: str
    comment_id: str
    post_id: str
    author: str
    text: str
    created_at: datetime | None


def _parse_time(s: str | None) -> datetime | None:
    if not s:
        return None
    # Meta mengirim format "2026-12-06T10:15:30+0000"
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


class _BaseClient:
    platform = ""
    base_url = ""

    def __init__(self, token: str, http: httpx.Client | None = None):
        self.token = token
        self.http = http or httpx.Client(timeout=TIMEOUT)

    def _req(self, method: str, path: str, **params) -> dict:
        params = {k: v for k, v in params.items() if v is not None}
        params["access_token"] = self.token
        url = f"{self.base_url}/{path.lstrip('/')}"
        if method == "GET":
            r = self.http.get(url, params=params)
        else:
            r = self.http.post(url, data=params)
        try:
            data = r.json()
        except ValueError:
            data = {"raw": r.text}
        if r.status_code >= 400 or (isinstance(data, dict) and "error" in data):
            err = data.get("error", data) if isinstance(data, dict) else data
            msg = err.get("message") if isinstance(err, dict) else str(err)
            raise MetaAPIError(f"[{self.platform}] {method} {path} -> {r.status_code}: {msg}")
        return data

    def _is_recent(self, created: datetime | None) -> bool:
        if created is None:
            return True
        return created >= datetime.now(timezone.utc) - timedelta(hours=settings.ignore_older_than_hours)


# ======================================================================
# Facebook Page
# ======================================================================
class FacebookClient(_BaseClient):
    platform = "facebook"

    def __init__(self, page_id: str, token: str, http: httpx.Client | None = None):
        super().__init__(token, http)
        self.page_id = page_id
        self.base_url = f"https://graph.facebook.com/{settings.graph_version}"

    def publish(self, text: str, image_url: str | None = None) -> str:
        if image_url:
            data = self._req("POST", f"{self.page_id}/photos", url=image_url, caption=text)
            return data.get("post_id") or data["id"]
        data = self._req("POST", f"{self.page_id}/feed", message=text)
        return data["id"]

    def recent_comments(self) -> list[Comment]:
        posts = self._req("GET", f"{self.page_id}/posts", fields="id", limit=settings.poll_recent_posts)
        out: list[Comment] = []
        for p in posts.get("data", []):
            data = self._req(
                "GET", f"{p['id']}/comments",
                fields="id,message,from,created_time,parent", filter="stream",
                order="reverse_chronological", limit=50,
            )
            for c in data.get("data", []):
                frm = c.get("from") or {}
                if frm.get("id") == self.page_id:  # komentar milik Page sendiri
                    continue
                created = _parse_time(c.get("created_time"))
                if not self._is_recent(created):
                    continue
                out.append(Comment("facebook", c["id"], p["id"], frm.get("name", ""), c.get("message", ""), created))
        return out

    def reply(self, comment_id: str, text: str) -> str:
        return self._req("POST", f"{comment_id}/comments", message=text)["id"]


# ======================================================================
# Instagram
# ======================================================================
class InstagramClient(_BaseClient):
    platform = "instagram"

    def __init__(self, ig_user_id: str, token: str, http: httpx.Client | None = None):
        super().__init__(token, http)
        self.ig_user_id = ig_user_id
        self.base_url = f"https://graph.facebook.com/{settings.graph_version}"
        self._username: str | None = None

    @property
    def username(self) -> str:
        if self._username is None:
            self._username = self._req("GET", self.ig_user_id, fields="username").get("username", "")
        return self._username

    def publish(self, text: str, image_url: str | None = None) -> str:
        if not image_url:
            raise MetaAPIError("[instagram] Instagram wajib memakai gambar (image_url publik).")
        container = self._req("POST", f"{self.ig_user_id}/media", image_url=image_url, caption=text)["id"]
        self._wait_container(container)
        return self._req("POST", f"{self.ig_user_id}/media_publish", creation_id=container)["id"]

    def _wait_container(self, container_id: str, attempts: int = 10, delay: float = 3.0) -> None:
        for _ in range(attempts):
            status = self._req("GET", container_id, fields="status_code").get("status_code")
            if status in (None, "FINISHED"):
                return
            if status in ("ERROR", "EXPIRED"):
                raise MetaAPIError(f"[instagram] container {container_id} status {status}")
            time.sleep(delay)
        raise MetaAPIError(f"[instagram] container {container_id} belum siap")

    def recent_comments(self) -> list[Comment]:
        media = self._req("GET", f"{self.ig_user_id}/media", fields="id", limit=settings.poll_recent_posts)
        me = self.username
        out: list[Comment] = []
        for m in media.get("data", []):
            data = self._req("GET", f"{m['id']}/comments", fields="id,text,username,timestamp", limit=50)
            for c in data.get("data", []):
                if c.get("username") == me:
                    continue
                created = _parse_time(c.get("timestamp"))
                if not self._is_recent(created):
                    continue
                out.append(Comment("instagram", c["id"], m["id"], c.get("username", ""), c.get("text", ""), created))
        return out

    def reply(self, comment_id: str, text: str) -> str:
        return self._req("POST", f"{comment_id}/replies", message=text)["id"]


# ======================================================================
# Threads
# ======================================================================
class ThreadsClient(_BaseClient):
    platform = "threads"
    base_url = "https://graph.threads.net/v1.0"

    def __init__(self, user_id: str, token: str, http: httpx.Client | None = None):
        super().__init__(token, http)
        self.user_id = user_id
        self._username: str | None = None

    @property
    def username(self) -> str:
        if self._username is None:
            self._username = self._req("GET", "me", fields="username").get("username", "")
        return self._username

    def _create_and_publish(self, publish_delay: float, **container_params) -> str:
        container = self._req("POST", f"{self.user_id}/threads", **container_params)["id"]
        if publish_delay:
            # Meta menyarankan jeda sebelum publish agar media selesai diproses
            time.sleep(publish_delay)
        return self._req("POST", f"{self.user_id}/threads_publish", creation_id=container)["id"]

    def publish(self, text: str, image_url: str | None = None) -> str:
        if image_url:
            return self._create_and_publish(10, media_type="IMAGE", image_url=image_url, text=text)
        return self._create_and_publish(0, media_type="TEXT", text=text)

    def recent_comments(self) -> list[Comment]:
        posts = self._req("GET", f"{self.user_id}/threads", fields="id", limit=settings.poll_recent_posts)
        me = self.username
        out: list[Comment] = []
        for p in posts.get("data", []):
            data = self._req("GET", f"{p['id']}/replies", fields="id,text,username,timestamp", limit=50)
            for c in data.get("data", []):
                if c.get("username") == me:
                    continue
                created = _parse_time(c.get("timestamp"))
                if not self._is_recent(created):
                    continue
                out.append(Comment("threads", c["id"], p["id"], c.get("username", ""), c.get("text", ""), created))
        return out

    def reply(self, comment_id: str, text: str) -> str:
        return self._create_and_publish(0, media_type="TEXT", text=text, reply_to_id=comment_id)

    def refresh_token(self) -> str:
        """Perpanjang long-lived token Threads (berlaku 60 hari)."""
        r = self.http.get(
            "https://graph.threads.net/refresh_access_token",
            params={"grant_type": "th_refresh_token", "access_token": self.token},
        )
        data = r.json()
        if "access_token" not in data:
            raise MetaAPIError(f"[threads] gagal refresh token: {data}")
        self.token = data["access_token"]
        return self.token


# ======================================================================
def get_clients() -> dict[str, _BaseClient]:
    s = settings
    clients: dict[str, _BaseClient] = {}
    if s.fb_page_id and s.fb_token:
        clients["facebook"] = FacebookClient(s.fb_page_id, s.fb_token)
    if s.ig_user_id and s.ig_token:
        clients["instagram"] = InstagramClient(s.ig_user_id, s.ig_token)
    threads_token = db.kv_get("threads_token") or s.threads_token
    if s.threads_user_id and threads_token:
        clients["threads"] = ThreadsClient(s.threads_user_id, threads_token)
    return clients
