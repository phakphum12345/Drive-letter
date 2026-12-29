from __future__ import annotations
import os
import string
from pathlib import Path
from typing import Any

MAX_BYTES = 1024 * 1024

def list_local(path: str = "") -> dict[str, Any]:
    if not path.strip():
        items = [{"name": f"{d}:\\", "path": f"{d}:\\", "type": "dir", "size": 0}
                 for d in string.ascii_uppercase if Path(f"{d}:\\").exists()]
        home = Path.home()
        items.insert(0, {"name": f"Home ({home})", "path": str(home), "type": "dir", "size": 0})
        return {"path": "", "parent": "", "items": items}
    target = Path(path)
    if not target.is_dir():
        raise ValueError("path is not a folder")
    items = []
    for child in sorted(target.iterdir(), key=lambda c: (not c.is_dir(), c.name.lower())):
        try:
            items.append({"name": child.name, "path": str(child),
                          "type": "dir" if child.is_dir() else "file",
                          "size": child.stat().st_size if child.is_file() else 0})
        except OSError:
            continue
        if len(items) >= 500:
            break
    parent = str(target.parent) if str(target.parent) != str(target) else ""
    return {"path": str(target), "parent": parent, "items": items}

def read_local(path: str) -> dict[str, Any]:
    target = Path(path)
    if not target.is_file():
        raise ValueError("path is not a file")
    raw = target.read_bytes()[:MAX_BYTES]
    return {"path": str(target), "size": target.stat().st_size,
            "content": raw.decode("utf-8", errors="replace")}
