from __future__ import annotations
import os, subprocess, threading
from datetime import datetime
from pathlib import Path

REPO_DIR = Path(os.getenv("RESEARCH_OS_CHAT_LOG_REPO", Path(__file__).resolve().parents[2]))
LOG_FILE = REPO_DIR / "docs" / "conversation-live.md"
_lock = threading.Lock()
_timer = None

def _git(*args):
    r = subprocess.run(["git", *args], cwd=REPO_DIR, capture_output=True, text=True, encoding="utf-8", errors="ignore")
    return (r.stdout + r.stderr).strip()

def _push():
    with _lock:
        _git("add", str(LOG_FILE.relative_to(REPO_DIR)))
        if not _git("diff", "--cached", "--name-only"):
            return
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        print(_git("commit", "-m", f"docs(chat): live update {stamp}"))
        branch = _git("branch", "--show-current")
        print(_git("pull", "--rebase", "origin", branch))
        print(_git("push", "origin", branch))

def append_message(role, text, debounce_sec=5.0):
    role = str(role or "user").strip().lower()
    text = str(text or "").strip()
    if role not in ("user", "assistant"):
        raise ValueError("role must be user or assistant")
    if not text:
        raise ValueError("text is required")
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not LOG_FILE.exists():
        LOG_FILE.write_text("# Live Conversation\n\n", encoding="utf-8")
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    title = "ผู้ใช้" if role == "user" else "Meta AI"
    with _lock:
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(f"## {title} - {stamp}\n\n{text}\n\n")
    global _timer
    if _timer:
        _timer.cancel()
    _timer = threading.Timer(debounce_sec, _push)
    _timer.daemon = True
    _timer.start()
    return {"ok": True, "file": str(LOG_FILE)}
