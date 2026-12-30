import os
from datetime import datetime, timezone
from pathlib import Path

number = os.environ["ISSUE_NUMBER"]
title = os.environ.get("ISSUE_TITLE", "").removeprefix("[ai]").strip()
body = os.environ.get("ISSUE_BODY") or ""
url = os.environ.get("ISSUE_URL", "")
stamp = datetime.now(timezone.utc).isoformat()

out = Path("docs/tasks")
out.mkdir(parents=True, exist_ok=True)
(out / f"issue-{number}.md").write_text(
    f"# {title}\n\n- Issue: {url}\n- Created: {stamp}\n- Status: queued\n\n## รายละเอียดงาน\n\n{body}\n",
    encoding="utf-8",
)
print(f"created docs/tasks/issue-{number}.md")
