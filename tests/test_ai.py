"""Tes lapisan AI: Claude & Gemini dipanggil lewat SDK asli dengan HTTP di-mock."""
import json

import anthropic
import httpx2 as httpx
import pytest
from google import genai
from google.genai import types

from app import ai

DECISION = {"action": "reply", "reply": "Bisa kirim ke Medan kak 🙏", "reason": "info pengiriman"}


def claude_ok(captured):
    def handler(req):
        captured.append(json.loads(req.content))
        return httpx.Response(200, json={
            "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
            "content": [{"type": "text", "text": json.dumps(DECISION)}],
            "stop_reason": "end_turn", "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}})
    return handler


def claude_status(code):
    return lambda req: httpx.Response(code, json={"type": "error", "error": {"type": "x", "message": "gagal"}})


def gemini_ok(captured, text=json.dumps(DECISION), finish="STOP"):
    def handler(req):
        captured.append((str(req.url), json.loads(req.content)))
        return httpx.Response(200, json={"candidates": [
            {"content": {"role": "model", "parts": [{"text": text}]}, "finishReason": finish}]})
    return handler


def gemini_status(code):
    return lambda req: httpx.Response(code, json={"error": {"code": code, "message": "gagal", "status": "X"}})


@pytest.fixture
def providers(monkeypatch):
    """Pasang handler HTTP palsu untuk Claude & Gemini. Return fungsi setter."""
    def setup(claude_handler, gemini_handler, primary="claude", fallback="gemini"):
        monkeypatch.setattr(ai.settings, "ai_provider", primary)
        monkeypatch.setattr(ai.settings, "ai_fallback_provider", fallback)
        monkeypatch.setattr(ai, "_claude", anthropic.Anthropic(
            api_key="x", max_retries=0,
            http_client=anthropic.DefaultHttpxClient(transport=httpx.MockTransport(claude_handler))))
        monkeypatch.setattr(ai, "_gemini", genai.Client(api_key="x", http_options=types.HttpOptions(
            httpx_client=httpx.Client(transport=httpx.MockTransport(gemini_handler)),
            retry_options=types.HttpRetryOptions(attempts=1))))
    return setup


def test_claude_primary(providers):
    cl, ge = [], []
    providers(claude_ok(cl), gemini_ok(ge))
    d = ai.decide_reply("instagram", "rina", "bisa kirim ke Medan?", "Bolu pandan")
    assert (d.action, d.provider) == ("reply", "claude") and "Medan" in d.reply
    assert not ge  # Gemini tidak dipanggil
    body = cl[0]
    assert body["model"] == "claude-opus-5-5" and body["output_config"]["format"]["type"] == "json_schema"
    assert "<komentar>" in body["messages"][0]["content"]


def test_gemini_primary_request_shape(providers):
    cl, ge = [], []
    providers(claude_ok(cl), gemini_ok(ge), primary="gemini", fallback="")
    d = ai.decide_reply("facebook", "budi", "bisa kirim ke Medan?")
    assert (d.action, d.provider) == ("reply", "gemini")
    assert not cl
    url, body = ge[0]
    assert url.endswith(f"models/{ai.settings.gemini_model}:generateContent")
    gc = body["generationConfig"]
    assert gc["responseMimeType"] == "application/json"
    assert gc["responseJsonSchema"]["required"] == ["action", "reply", "reason"]
    assert "additionalProperties" not in gc["responseJsonSchema"]
    assert "profil_bisnis" in body["systemInstruction"]["parts"][0]["text"]


@pytest.mark.parametrize("code", [401, 429, 500])
def test_fallback_to_gemini_when_claude_errors(providers, code):
    ge = []
    providers(claude_status(code), gemini_ok(ge))
    d = ai.decide_reply("threads", "sari", "bisa kirim ke Medan?")
    assert (d.action, d.provider) == ("reply", "gemini") and len(ge) == 1


def test_fallback_to_claude_when_gemini_errors(providers):
    cl = []
    providers(claude_ok(cl), gemini_status(429), primary="gemini", fallback="claude")
    assert ai.decide_reply("threads", "sari", "halo").provider == "claude"


def test_both_fail_escalates(providers):
    providers(claude_status(500), gemini_status(503))
    d = ai.decide_reply("facebook", "x", "halo")
    assert d.action == "escalate" and "claude" in d.reason and "gemini" in d.reason


def test_gemini_safety_block_escalates_without_fallback(providers):
    cl = []
    providers(claude_ok(cl), gemini_ok([], text="", finish="SAFETY"), primary="gemini", fallback="claude")
    d = ai.decide_reply("facebook", "x", "komentar kasar")
    assert d.action == "escalate" and "memblokir" in d.reason
    assert not cl  # konten yang diblokir tidak dilempar ke provider lain


def test_invalid_json_escalates(providers):
    providers(claude_ok([]), gemini_ok([], text="bukan json"), primary="gemini", fallback="")
    d = ai.decide_reply("facebook", "x", "halo")
    assert d.action == "escalate" and "tidak valid" in d.reason


def test_caption_with_gemini(providers):
    ge = []
    providers(claude_ok([]), gemini_ok(ge, text="  Bolu pandan lembut! #bolu  "), primary="gemini", fallback="")
    assert ai.generate_caption("promo bolu", ["instagram"]) == "Bolu pandan lembut! #bolu"
    assert "responseMimeType" not in ge[0][1].get("generationConfig", {})


def test_unknown_provider(providers):
    providers(claude_ok([]), gemini_ok([]), primary="openai", fallback="")
    assert ai.decide_reply("facebook", "x", "halo").action == "escalate"
