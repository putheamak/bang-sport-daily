"""Sitemap watch (editor, 2 Dec 2026): "it should check regularly, or at least send a message when the system changes".

On every site build the new sitemap.xml is compared with the one from the last build (data/sitemap_state.json).
- Pages that LEFT the sitemap (now noindex, or removed) are queued for IndexNow, so Bing re-crawls them and sees
  the change; new pages are already sent to IndexNow by indexnow.py.
- A BIG change (not the daily few new stories) sends the editor one Telegram message saying what changed and that
  Google's sitemap can be re-submitted in Search Console (Google has no free automatic way to do that).
Daily publishing (+1 to +6 pages) never triggers a message.
"""
from __future__ import annotations

import json
import os
import re
import urllib.request
from datetime import datetime, timezone

from . import common
from .common import log, read_json, write_json

BIG_REMOVED = 5      # 5+ pages left the sitemap in one build
BIG_ADDED = 15       # 15+ pages joined in one build (normal days add a handful)


def _urls(xml: str) -> set[str]:
    return set(re.findall(r"<loc>([^<]+)</loc>", xml or ""))


def _telegram(text: str) -> bool:
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_REVIEW_CHAT")
    if not (token and chat):
        return False
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage",
                                 data=json.dumps({"chat_id": chat, "text": text, "disable_web_page_preview": True}).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status == 200


def check(now: datetime | None = None, send=_telegram) -> dict:
    """Compare the sitemap just written with the last one. Returns {'added','removed','total','alert'}."""
    now = now or datetime.now(timezone.utc)
    path = common.DOCS / "sitemap.xml"
    if not path.exists():
        return {}
    cur = _urls(path.read_text(encoding="utf-8"))
    state_file = common.DATA / "sitemap_state.json"
    st = read_json(state_file, {})
    prev = set(st.get("urls") or [])
    if not prev:                                   # first run: remember, nothing to compare
        if (len(removed) >= BIG_REMOVED or len(added) >= BIG_ADDED) and not out["alert"] and live:
        return out          # no Telegram in this workflow: keep the old list, so a run that can send it alerts
    write_json(state_file, {"urls": sorted(cur), "checked": now.isoformat(timespec="seconds")})
        return {"added": 0, "removed": 0, "total": len(cur), "alert": False}
    added, removed = cur - prev, prev - cur
    out = {"added": len(added), "removed": len(removed), "total": len(cur), "alert": False}
    if removed:                                    # let Bing re-crawl them (it will find the noindex / 404)
        ix_file = common.DATA / "indexnow.json"
        ix = read_json(ix_file, {"sent": {}, "pending": {}})
        for u in removed:
            ix.setdefault("pending", {})[u] = {"stamp": "left-sitemap", "seen": now.isoformat(timespec="seconds")}
        write_json(ix_file, ix)
    live = os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("SPORTNEWS_MOCK") != "1"
    if len(removed) >= BIG_REMOVED or len(added) >= BIG_ADDED:
        msg = (f"Bang Sport Daily - sitemap changed: {len(prev)} -> {len(cur)} pages "
               f"(+{len(added)} added, -{len(removed)} removed).\n"
               "Bing: told automatically (IndexNow).\n"
               "Google: optional - Search Console > Sitemaps > submit sitemap.xml again so it reads the new list sooner.")
        if removed:
            msg += "\nRemoved, e.g.: " + ", ".join(sorted(u.rsplit("/", 1)[-1] for u in removed)[:5])
        try:
            out["alert"] = bool((live or send is not _telegram) and send(msg))
        except Exception as e:  # noqa: BLE001
            log.warning("Sitemap alert not sent: %s", str(e)[:200])
        log.warning("Sitemap changed a lot: %s", msg.splitlines()[0])
    write_json(state_file, {"urls": sorted(cur), "checked": now.isoformat(timespec="seconds"),
                            "last_change": {"added": len(added), "removed": len(removed)} if (added or removed)
                            else st.get("last_change")})
    return out
