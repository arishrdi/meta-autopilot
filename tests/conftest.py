"""Environment tes: diset sebelum modul app di-import (DB sementara, kredensial palsu)."""
import os
import tempfile

os.environ.update({
    "DB_PATH": os.path.join(tempfile.mkdtemp(), "test.db"),
    "DRY_RUN": "false",
    "ADMIN_USER": "admin", "ADMIN_PASSWORD": "rahasia",
    "META_APP_SECRET": "appsecret", "META_WEBHOOK_VERIFY_TOKEN": "verifyme",
    "FB_PAGE_ID": "PAGE1", "FB_PAGE_ACCESS_TOKEN": "fbtok",
    "IG_USER_ID": "IG1", "IG_ACCESS_TOKEN": "igtok",
    "THREADS_USER_ID": "TH1", "THREADS_ACCESS_TOKEN": "thtok",
    "MAX_REPLIES_PER_HOUR": "100",
    "AI_PROVIDER": "claude", "AI_FALLBACK_PROVIDER": "gemini",
    "ANTHROPIC_API_KEY": "test-key", "GEMINI_API_KEY": "test-key",
})
