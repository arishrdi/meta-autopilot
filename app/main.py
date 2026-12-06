"""Aplikasi web: dashboard admin + endpoint webhook Meta."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
from contextlib import asynccontextmanager
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import BackgroundTasks, Depends, FastAPI, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates

from . import ai, db, replier, scheduler
from .config import BASE_DIR, settings
from .meta import Comment, get_clients

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    if not settings.admin_password:
        log.warning("ADMIN_PASSWORD kosong! Dashboard tidak bisa diakses sampai diisi di .env")
    sched = scheduler.start()
    log.info("Platform aktif: %s | DRY_RUN=%s", settings.enabled_platforms() or "-", settings.dry_run)
    yield
    sched.shutdown(wait=False)


app = FastAPI(title="Meta Autopilot", lifespan=lifespan)
templates = Jinja2Templates(directory=str(BASE_DIR / "app" / "templates"))
security = HTTPBasic()
TZ = ZoneInfo(settings.timezone)


def require_admin(creds: HTTPBasicCredentials = Depends(security)) -> str:
    ok = bool(settings.admin_password) and secrets.compare_digest(creds.username, settings.admin_user) \
        and secrets.compare_digest(creds.password, settings.admin_password)
    if not ok:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Unauthorized", headers={"WWW-Authenticate": "Basic"})
    return creds.username


def _local(iso_str: str | None) -> str:
    if not iso_str:
        return ""
    return datetime.fromisoformat(iso_str).astimezone(TZ).strftime("%d %b %Y %H:%M")


templates.env.filters["local"] = _local
templates.env.filters["fromjson"] = lambda s: json.loads(s) if s else {}


# ======================================================================
# Dashboard
# ======================================================================
@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request, _: str = Depends(require_admin)):
    return templates.TemplateResponse(request, "dashboard.html", {
        "posts": db.list_posts(),
        "comments": db.list_comments(100),
        "escalated": db.list_comments(50, status="escalated"),
        "platforms": settings.enabled_platforms(),
        "all_platforms": ["facebook", "instagram", "threads"],
        "settings": settings,
        "now_local": datetime.now(TZ).strftime("%Y-%m-%dT%H:%M"),
        "msg": request.query_params.get("msg", ""),
    })


@app.post("/posts")
def create_post(
    text: str = Form(...),
    image_url: str = Form(""),
    scheduled_at: str = Form(""),
    platforms: list[str] = Form(default=[]),
    _: str = Depends(require_admin),
):
    if not platforms:
        return RedirectResponse("/?msg=Pilih minimal satu platform", status_code=303)
    if "instagram" in platforms and not image_url.strip():
        return RedirectResponse("/?msg=Instagram wajib memakai URL gambar", status_code=303)
    if "threads" in platforms and len(text) > 500:
        return RedirectResponse("/?msg=Teks Threads maksimal 500 karakter", status_code=303)
    when = datetime.fromisoformat(scheduled_at).replace(tzinfo=TZ) if scheduled_at else db.now_utc()
    post_id = db.add_post(text.strip(), image_url.strip() or None, platforms, when)
    return RedirectResponse(f"/?msg=Post #{post_id} dijadwalkan", status_code=303)


@app.post("/posts/{post_id}/cancel")
def cancel(post_id: int, _: str = Depends(require_admin)):
    db.cancel_post(post_id)
    return RedirectResponse("/?msg=Post dibatalkan", status_code=303)


@app.post("/caption", response_class=PlainTextResponse)
def caption(brief: str = Form(...), platforms: list[str] = Form(default=[]), _: str = Depends(require_admin)):
    try:
        return ai.generate_caption(brief, platforms)
    except Exception as e:
        raise HTTPException(500, f"Gagal membuat caption: {e}")


@app.post("/comments/{row_id}/send")
def send_manual(row_id: int, reply: str = Form(...), _: str = Depends(require_admin)):
    row = db.get_comment(row_id)
    if not row:
        raise HTTPException(404)
    client = get_clients().get(row["platform"])
    if not client:
        return RedirectResponse("/?msg=Platform belum dikonfigurasi", status_code=303)
    result = replier.send_reply(client, row["platform"], row["comment_id"], reply.strip(), "manual", "dikirim manual oleh admin")
    return RedirectResponse(f"/?msg=Balasan: {result}", status_code=303)


@app.post("/comments/{row_id}/dismiss")
def dismiss(row_id: int, _: str = Depends(require_admin)):
    row = db.get_comment(row_id)
    if row:
        db.update_comment(row["platform"], row["comment_id"], status="skipped", note="diabaikan admin")
    return RedirectResponse("/?msg=Komentar diabaikan", status_code=303)


@app.post("/poll-now")
def poll_now(_: str = Depends(require_admin)):
    summary = replier.poll_all()
    return RedirectResponse(f"/?msg=Cek komentar: {summary or 'tidak ada platform aktif'}", status_code=303)


@app.get("/health")
def health():
    return {"ok": True, "platforms": settings.enabled_platforms(), "dry_run": settings.dry_run}


# ======================================================================
# Webhook Meta (Facebook Page "feed" & Instagram "comments") - real-time
# ======================================================================
@app.get("/webhook", response_class=PlainTextResponse)
def webhook_verify(request: Request):
    q = request.query_params
    if q.get("hub.mode") == "subscribe" and settings.webhook_verify_token \
            and secrets.compare_digest(q.get("hub.verify_token", ""), settings.webhook_verify_token):
        return q.get("hub.challenge", "")
    raise HTTPException(403, "verify token salah")


def _valid_signature(body: bytes, header: str | None) -> bool:
    if not settings.meta_app_secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(settings.meta_app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))


def parse_webhook(payload: dict) -> list[Comment]:
    out: list[Comment] = []
    obj = payload.get("object")
    for entry in payload.get("entry", []):
        for ch in entry.get("changes", []):
            v = ch.get("value", {})
            if obj == "page" and ch.get("field") == "feed" and v.get("item") == "comment" and v.get("verb") == "add":
                frm = v.get("from", {})
                if frm.get("id") == settings.fb_page_id:
                    continue
                out.append(Comment("facebook", v["comment_id"], v.get("post_id", ""), frm.get("name", ""),
                                   v.get("message", ""), None))
            elif obj == "instagram" and ch.get("field") == "comments":
                frm = v.get("from", {})
                if frm.get("id") == settings.ig_user_id:
                    continue
                out.append(Comment("instagram", v["id"], (v.get("media") or {}).get("id", ""),
                                   frm.get("username", ""), v.get("text", ""), None))
    return out


def _process_webhook_comments(comments: list[Comment]) -> None:
    if not settings.auto_reply_enabled:
        return
    clients = get_clients()
    for c in comments:
        client = clients.get(c.platform)
        if client is None:
            continue
        if c.platform == "instagram" and c.author and c.author == getattr(client, "username", None):
            continue
        try:
            replier.process_comment(client, c)
        except Exception:
            log.exception("Gagal memproses komentar webhook %s", c.comment_id)


@app.post("/webhook")
async def webhook_receive(request: Request, bg: BackgroundTasks):
    body = await request.body()
    if not _valid_signature(body, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(403, "signature tidak valid")
    comments = parse_webhook(json.loads(body or b"{}"))
    if comments:
        bg.add_task(_process_webhook_comments, comments)  # balas cepat 200 ke Meta, proses di belakang
    return {"received": len(comments)}
