"""Radar watch (editor, 30 Nov 2026): a one-week test, no AI cost.

After every writer run we save, side by side, what the trending radar ranked at that moment (top 5 + combat
top 5) and which stories the writer actually drafted. The report then adds the editor's decisions (published /
rejected / waiting) so we can see whether picking from the radar would give fewer rejected (paid-for) drafts.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from . import common
from .common import read_json, write_json
from .talking import _marks

KEEP_DAYS = 30


def _short(st: dict) -> dict:
    return {k: st.get(k) for k in ("key", "title", "lang", "sport", "outlets", "heat")}


def top_by_sport(t: dict, n: int = 5, hours: int = 24) -> list[dict]:
    """Radar top n across different sports (editor, 30 Nov 2026): the hottest story of each sport, combat left out
    (it has its own top 5), so one big event (e.g. 3 Qatar GP items) cannot fill the whole list."""
    pool = list((t.get("known") or {}).values()) or list(t.get("stories") or [])
    if t.get("updated"):
        cut = (datetime.fromisoformat(t["updated"]) - timedelta(hours=hours)).isoformat()
        pool = [s for s in pool if (s.get("latest") or s.get("published") or "") >= cut] or pool
    best: dict[str, dict] = {}
    for st in sorted(pool, key=lambda x: -(x.get("heat") or 0)):
        sport = st.get("sport") or "other"
        if sport != "combat" and sport not in best:
            best[sport] = st
    return list(best.values())[:n]


def _match(article: dict, radar: list[dict]) -> int | None:
    """Rank (1-based) of the radar story this draft is about, or None."""
    if article.get("trending_key"):
        for i, st in enumerate(radar, 1):
            if st.get("key") == article["trending_key"]:
                return i
    for i, st in enumerate(radar, 1):
        lang = st.get("lang") or "en"
        mine = _marks(st.get("title") or "", lang)
        h = (article.get(lang) or {}).get("headline") or ""
        if len(mine & _marks(h, lang)) >= (4 if lang == "zh" else 2):
            return i
    return None


def record(new: list[dict]) -> None:
    picks = [a for a in new if a.get("model") not in ("editor", "mock")]
    if not picks:
        return
    t = read_json(common.DATA / "trending.json", {})
    top, combat = top_by_sport(t), (t.get("combat") or [])[:5]
    data = read_json(common.DATA / "radar_watch.json", [])
    cut = (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).isoformat()
    data = [r for r in data if r.get("run_at", "") >= cut]
    data.append({
        "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "radar_updated": t.get("updated"),
        "top": [_short(s) for s in top],
        "combat": [_short(s) for s in combat],
        "picks": [{"id": a["id"], "type": a.get("type"), "headline": (a.get("en") or {}).get("headline", ""),
                   "region": a.get("region"), "sport": a.get("sport"),
                   "top_rank": _match(a, top), "combat_rank": _match(a, combat)} for a in picks],
    })
    write_json(common.DATA / "radar_watch.json", data)


def _ict(iso: str | None) -> str:
    if not iso:
        return "?"
    return datetime.fromisoformat(iso).astimezone(timezone(timedelta(hours=7))).strftime("%d %b %H:%M")


def report(articles: list[dict], days: int = 7) -> str:
    status = {a["id"]: a.get("status", "?") for a in articles}
    cut = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    runs = [r for r in read_json(common.DATA / "radar_watch.json", []) if r.get("run_at", "") >= cut]
    out = [f"# Radar watch: last {days} days ({len(runs)} writer runs)", ""]
    groups = {"in radar": [0, 0, 0], "not in radar": [0, 0, 0]}   # published, rejected, waiting
    missed: dict[str, list] = {}
    for r in runs:
        age = ""
        if r.get("radar_updated"):
            h = (datetime.fromisoformat(r["run_at"]) - datetime.fromisoformat(r["radar_updated"])).total_seconds() / 3600
            age = f" · radar list {h:.1f} h old"
        out += [f"## Run {_ict(r['run_at'])} (Cambodia){age}", "", "Radar top 5 (one per sport):"]
        out += [f"{i}. {s['title']} ({s.get('sport')}, {s.get('outlets')} outlets)" for i, s in enumerate(r["top"], 1)]
        if r.get("combat"):
            out += ["", "Combat top 5:"]
            out += [f"C{i}. {s['title']} ({s.get('outlets')} outlets)" for i, s in enumerate(r["combat"], 1)]
        out += ["", "Writer drafted:"]
        hit_top, hit_c = set(), set()
        for p in r["picks"]:
            st = status.get(p["id"], "?")
            where = ("radar #%d" % p["top_rank"]) if p.get("top_rank") else (
                    "combat C%d" % p["combat_rank"] if p.get("combat_rank") else "not in radar")
            hit_top.add(p.get("top_rank")); hit_c.add(p.get("combat_rank"))
            g = groups["not in radar" if where == "not in radar" else "in radar"]
            g[0 if st == "published" else 1 if st == "rejected" else 2] += 1
            out.append(f"- {p['headline'] or p['id']} [{p.get('type')}, {p.get('region')}] → {where} → **{st}**")
        for i, s in enumerate(r["top"], 1):
            if i not in hit_top:
                missed.setdefault(s["key"], [s, 0])[1] += 1
        out.append("")
    summary = ["## Summary", "", "| Drafts | Published | Rejected | Waiting |", "|---|---|---|---|"]
    summary += [f"| {k} | {v[0]} | {v[1]} | {v[2]} |" for k, v in groups.items()]
    big = sorted(missed.values(), key=lambda x: -(x[0].get("outlets") or 0))[:10]
    if big:
        summary += ["", "Biggest radar stories we never drafted:"]
        summary += [f"- {s['title']} ({s.get('sport')}, {s.get('outlets')} outlets)" for s, _ in big]
    text = "\n".join(out[:2] + summary + [""] + out[2:])
    (common.DATA / "radar_report.md").write_text(text, encoding="utf-8")
    return text
