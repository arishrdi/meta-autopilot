"""Tes end-to-end tanpa jaringan: Meta Graph API & AI di-mock."""
import hashlib
import hmac
import json
from datetime import datetime, timedelta, timezone

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient

from app import ai, db, meta, replier, scheduler
from app.main import app, parse_webhook

NOW = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+0000")
OLD = (datetime.now(timezone.utc) - timedelta(days=10)).strftime("%Y-%m-%dT%H:%M:%S+0000")


class FakeGraph:
    """Meniru Graph API Facebook/Instagram/Threads secukupnya untuk tes."""

    def __init__(self):
        self.calls = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        params = dict(request.url.params)
        if request.method == "POST":
            params.update(dict(x.split("=", 1) for x in request.content.decode().split("&") if x))
        self.calls.append((request.method, request.url.host, path, params))
        p = path.split("/", 2)[-1]  # buang versi API
        j = lambda d: httpx.Response(200, json=d)  # noqa: E731
        # --- Facebook
        if p == "PAGE1/feed": return j({"id": "PAGE1_post9"})
        if p == "PAGE1/photos": return j({"id": "photo9", "post_id": "PAGE1_post10"})
        if p == "PAGE1/posts": return j({"data": [{"id": "PAGE1_post1"}]})
        if p == "PAGE1_post1/comments" and request.method == "GET":
            return j({"data": [
                {"id": "fbc1", "message": "Harganya berapa kak?", "from": {"id": "u1", "name": "Budi"}, "created_time": NOW},
                {"id": "fbc2", "message": "Halo", "from": {"id": "PAGE1", "name": "Toko"}, "created_time": NOW},
                {"id": "fbc3", "message": "Lama banget", "from": {"id": "u3", "name": "Ani"}, "created_time": OLD},
                {"id": "fbc4", "message": "Bisa kirim ke Medan?", "from": {"id": "u4", "name": "Sari"}, "created_time": NOW},
            ]})
        if p == "PAGE1_post1": return j({"message": "Bolu pandan baru!"})
        if p.endswith("/comments") and request.method == "POST": return j({"id": "reply_" + p.split("/")[0]})
        # --- Instagram
        if p == "IG1" : return j({"username": "tokoku"})
        if p == "IG1/media" and request.method == "POST": return j({"id": "container1"})
        if p == "container1": return j({"status_code": "FINISHED"})
        if p == "IG1/media_publish": return j({"id": "igmedia9"})
        if p == "IG1/media": return j({"data": [{"id": "igm1"}]})
        if p == "igm1/comments": return j({"data": [
            {"id": "igc1", "text": "COD bisa?", "username": "rina", "timestamp": NOW},
            {"id": "igc2", "text": "makasih", "username": "tokoku", "timestamp": NOW},
        ]})
        if p.endswith("/replies") and request.method == "POST": return j({"id": "igreply"})
        # --- Threads
        if p == "me": return j({"username": "tokoku"})
        if p == "TH1/threads" and request.method == "POST": return j({"id": "thcontainer"})
        if p == "TH1/threads_publish": return j({"id": "thpost9"})
        if p == "TH1/threads": return j({"data": [{"id": "thp1"}]})
        if p == "thp1/replies": return j({"data": [{"id": "thr1", "text": "slot gacor cek bio", "username": "spammer", "timestamp": NOW}]})
        return httpx.Response(400, json={"error": {"message": f"unknown {request.method} {p}"}})


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    db.settings.db_path.unlink(missing_ok=True)
    db.init_db()
    replier._post_caption.cache_clear()
    fake = FakeGraph()
    http = httpx.Client(transport=httpx.MockTransport(fake))
    monkeypatch.setattr(meta, "TIMEOUT", None)
    orig = meta._BaseClient.__init__

    def init(self, token, _http=None):
        orig(self, token, http)
    monkeypatch.setattr(meta._BaseClient, "__init__", init)
    monkeypatch.setattr(meta.time, "sleep", lambda s: None)

    ai_calls = []

    def fake_ai(platform, author, text, ctx=None):
        ai_calls.append((platform, author, text, ctx))
        return ai.ReplyDecision("reply", f"Bisa kak {author}, kirim ke seluruh Indonesia 🙏", "info pengiriman ada di profil")
    monkeypatch.setattr(ai, "decide_reply", fake_ai)
    return fake, ai_calls


def test_rule_matching():
    rules = {"rules": [{"keywords": ["harga", "brp"], "reply": "X {name}"}], "ignore_keywords": ["slot"]}
    assert replier.match_rule("Harganya berapa?", rules) == "X {name}"  # imbuhan -nya tetap cocok
    assert replier.match_rule("brp kak", rules) == "X {name}"
    assert replier.match_rule("pengharga", rules) is None  # harus di awal kata
    assert replier.is_ignored("SLOT gacor", rules)
    assert not replier.is_ignored("terslot", rules)


def test_poll_all_replies_and_filters(fresh):
    fake, ai_calls = fresh
    summary = replier.poll_all()
    rows = {r["comment_id"]: r for r in db.list_comments()}

    # komentar Page sendiri dan komentar lama tidak diproses
    assert "fbc2" not in rows and "fbc3" not in rows
    # fbc1 "Harganya berapa" -> aturan kata kunci; fbc4 -> AI
    assert rows["fbc1"]["status"] == "replied" and rows["fbc1"]["source"] == "rule" and "Budi" in rows["fbc1"]["reply"]
    assert rows["fbc4"]["status"] == "replied" and rows["fbc4"]["source"] == "ai"
    # konteks caption postingan ikut dikirim ke AI
    assert ai_calls[0][3] == "Bolu pandan baru!"
    # IG: aturan 'cod' -> template, balasan sendiri diabaikan
    assert rows["igc1"]["source"] == "rule" and "rina" in rows["igc1"]["reply"]
    assert "igc2" not in rows
    # Threads: spam diabaikan
    assert rows["thr1"]["status"] == "skipped"
    assert summary["facebook"] == {"replied": 2}

    posted = [(c[2], c[3].get("message")) for c in fake.calls if c[0] == "POST"]
    assert any(path.endswith("fbc1/comments") for path, _ in posted)
    assert any(path.endswith("igc1/replies") for path, _ in posted)

    # polling kedua tidak membalas ulang (dedupe)
    n_posts = len([c for c in fake.calls if c[0] == "POST"])
    assert replier.poll_all() == {"facebook": {}, "instagram": {}, "threads": {}}
    assert len([c for c in fake.calls if c[0] == "POST"]) == n_posts


def test_escalation_and_rate_limit(fresh, monkeypatch):
    monkeypatch.setattr(ai, "decide_reply", lambda *a, **k: ai.ReplyDecision("escalate", "", "komplain pesanan"))
    replier.poll_all()
    assert db.list_comments(status="escalated")
    monkeypatch.setattr(replier.settings, "max_replies_per_hour", 0)
    c = meta.Comment("instagram", "igX", "igm1", "x", "cod?", None)
    assert replier.process_comment(meta.get_clients()["instagram"], c) == "escalated"


def test_dry_run_sends_nothing(fresh, monkeypatch):
    fake, _ = fresh
    monkeypatch.setattr(replier.settings, "dry_run", True)
    replier.poll_all()
    assert not [c for c in fake.calls if c[0] == "POST"]
    assert db.list_comments(status="dry_run")


def test_publish_all_platforms(fresh):
    fake, _ = fresh
    pid = db.add_post("Promo hari ini!", "https://example.com/a.jpg", ["facebook", "instagram", "threads"],
                      db.now_utc() - timedelta(minutes=1))
    scheduler.publish_due_posts()
    row = [p for p in db.list_posts() if p["id"] == pid][0]
    results = json.loads(row["results"])
    assert row["status"] == "published", results
    assert results["instagram"]["id"] == "igmedia9" and results["threads"]["id"] == "thpost9"
    paths = [c[2] for c in fake.calls if c[0] == "POST"]
    assert any(p.endswith("PAGE1/photos") for p in paths)  # gambar -> /photos
    # tidak dipublish dua kali
    scheduler.publish_due_posts()
    assert len([c for c in fake.calls if c[0] == "POST"]) == len(paths)


def test_instagram_without_image_fails_only_ig(fresh):
    db.add_post("Teks saja", None, ["facebook", "instagram"], db.now_utc())
    scheduler.publish_due_posts()
    row = db.list_posts()[0]
    res = json.loads(row["results"])
    assert row["status"] == "partial" and res["facebook"]["ok"] and not res["instagram"]["ok"]


def test_future_post_not_published(fresh):
    db.add_post("Nanti", None, ["facebook"], db.now_utc() + timedelta(hours=2))
    scheduler.publish_due_posts()
    assert db.list_posts()[0]["status"] == "scheduled"


def test_webhook_parse_and_signature(fresh):
    payload = {"object": "page", "entry": [{"changes": [
        {"field": "feed", "value": {"item": "comment", "verb": "add", "comment_id": "c9", "post_id": "p9",
                                    "message": "alamat dimana?", "from": {"id": "u9", "name": "Dewi"}}},
        {"field": "feed", "value": {"item": "comment", "verb": "add", "comment_id": "c10", "post_id": "p9",
                                    "message": "terima kasih", "from": {"id": "PAGE1", "name": "Toko"}}},
    ]}]}
    assert [c.comment_id for c in parse_webhook(payload)] == ["c9"]

    with TestClient(app) as tc:
        r = tc.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "verifyme", "hub.challenge": "42"})
        assert r.text == "42"
        assert tc.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "x", "hub.challenge": "1"}).status_code == 403
        body = json.dumps(payload).encode()
        assert tc.post("/webhook", content=body).status_code == 403
        sig = "sha256=" + hmac.new(b"appsecret", body, hashlib.sha256).hexdigest()
        r = tc.post("/webhook", content=body, headers={"X-Hub-Signature-256": sig})
        assert r.json() == {"received": 1}
    row = db.list_comments()[0]
    assert row["comment_id"] == "c9" and row["source"] == "rule" and row["status"] == "replied"


def test_dashboard_auth_and_create_post(fresh):
    with TestClient(app) as tc:
        assert tc.get("/").status_code == 401
        auth = ("admin", "rahasia")
        assert tc.get("/", auth=auth).status_code == 200
        r = tc.post("/posts", auth=auth, data={"text": "Halo", "platforms": ["instagram"]}, follow_redirects=False)
        assert "wajib" in r.headers["location"]
        r = tc.post("/posts", auth=auth, data={"text": "Halo", "platforms": ["facebook"], "scheduled_at": "2099-01-01T09:00"},
                    follow_redirects=False)
        assert r.status_code == 303
        post = db.list_posts()[0]
        assert post["scheduled_at"] == "2099-01-01T02:00:00+00:00"  # 09:00 WIB = 02:00 UTC
        assert "Halo" in tc.get("/", auth=auth).text


def test_config_dir_prefers_server_copy(tmp_path, monkeypatch):
    from app import config
    monkeypatch.delenv("CONFIG_DIR", raising=False)
    monkeypatch.setattr(config, "BASE_DIR", tmp_path)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "business_profile.md").write_text("contoh")
    assert config.settings.business_profile() == "contoh"
    (tmp_path / "data" / "config").mkdir(parents=True)
    (tmp_path / "data" / "config" / "business_profile.md").write_text("milik server")
    assert config.settings.business_profile() == "milik server"


def test_interrupted_publish_marked_failed_not_reposted():
    pid = db.add_post("x", None, ["facebook"], db.now_utc())
    db.claim_due_posts()  # status -> publishing, lalu "aplikasi mati"
    db.init_db()          # aplikasi menyala lagi
    row = [p for p in db.list_posts() if p["id"] == pid][0]
    assert row["status"] == "failed" and "cek manual" in row["results"]
