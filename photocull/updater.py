"""检查 GitHub Release 是否有新版本。"""
from __future__ import annotations

import json
import urllib.request

REPO = "Xing-yuyu/PhotoCull"


def _parse_version(tag: str) -> tuple:
    v = str(tag).lstrip("vV")
    parts = []
    for p in v.split("."):
        try:
            parts.append(int(p))
        except ValueError:
            parts.append(0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def check_latest(current_version: str, repo: str = REPO, timeout: float = 8.0):
    """返回 dict(tag, html_url, download, is_newer) 或 None。"""
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(
        url, headers={"User-Agent": "PhotoCull", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception:
        return None
    tag = data.get("tag_name")
    html = data.get("html_url")
    asset = next((a for a in data.get("assets", [])
                  if a.get("name", "").lower().endswith(".exe")), None)
    download = asset.get("browser_download_url") if asset else None
    try:
        newer = _parse_version(tag) > _parse_version(current_version)
    except Exception:
        newer = False
    return {"tag": tag, "html_url": html, "download": download, "is_newer": newer}
