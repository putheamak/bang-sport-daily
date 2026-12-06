"""Daily run: collect -> rank -> write (EN) -> adapt (ZH/RU) -> save -> export -> review/publish -> website."""
from __future__ import annotations

import json
import re

from . import collect as C
from .common import (MEMOS, STATE, log_to_file, load_articles, load_athletes, load_config, log, read_json, read_text,
                     save_articles, slugify, today, write_json)
from .writer import write_article


# Pre-match pieces are not news for us (no previews): line-ups, predictions, "how to watch", scouting reports...
PREVIEW = re.compile(
    r"(preview|predicted|prediction|line-?ups?|team news|how to watch|where to watch|live stream|what time|kick-?off time|"
    r"odds|betting|scouting report|starting xi|probable|confirmed team|"
    r"превью|прогноз|составы|анонс|где смотреть|онлайн-трансляц|"
    r"前瞻|预测|首发|直播|赛前)", re.I)
RESULT = re.compile(
    r"\b(beats?|beat|defeats?|defeated|wins?|won|knocks? out|knocked out|stops|stopped|submits|edges?|thrash|"
    r"crowned|claims?|retains?|draws? with|\d+\s*[-:–]\s*\d+)\b|"
    r"нокаутировал|победил|обыграл|выиграл|разгромил|одолел|击败|战胜|夺冠|获胜|胜出", re.I)
# In-play goal alerts ("CSKA – Akhmat — 0:2, Melkadze doubles the lead in the 63rd minute"): the match is not over,
# so a story would report a half-time state as news (22 Nov 2026). Only finished events are written.
LIVE = re.compile(
    r"(\bin the \d{1,3}(st|nd|rd|th) minute\b.*\b(leads?|lead|doubles?|equalis|equaliz)|\blive[:!]|live blog|live updates|"
    r"на \d{1,3}-й минуте|удвоил преимущество|забили (первый|второй|третий) гол в матче|открыл счёт в матче|"
    r"第\d{1,3}分钟|上半场战报)", re.I)


# Chinese names of national teams, so a Chinese headline about a match we already covered is caught before writing
# (1 Dec 2026: "中国队8比1战胜韩国队" was written again after our China 8-1 South Korea story).
TEAM_ZH = {"china": ("中国",), "south korea": ("韩国",), "korea": ("韩国",), "japan": ("日本",), "great britain": ("英国",),
           "england": ("英格兰",), "united states": ("美国",), "usa": ("美国",), "brazil": ("巴西",), "india": ("印度",),
           "hong kong": ("中国香港", "香港"), "hong kong, china": ("中国香港", "香港"), "thailand": ("泰国",),
           "vietnam": ("越南",), "malaysia": ("马来西亚",), "singapore": ("新加坡",), "indonesia": ("印度尼西亚", "印尼"),
           "philippines": ("菲律宾",), "cambodia": ("柬埔寨",), "russia": ("俄罗斯",), "france": ("法国",),
           "germany": ("德国",), "italy": ("意大利",), "spain": ("西班牙",), "australia": ("澳大利亚",),
           "saudi arabia": ("沙特",), "lebanon": ("黎巴嫩",), "iran": ("伊朗",), "qatar": ("卡塔尔",),
           "sweden": ("瑞典",), "croatia": ("克罗地亚",), "chinese taipei": ("中国台北",), "north korea": ("朝鲜",)}


def ai_repeat_filter(cfg: dict, picked: list[dict], articles: list[dict], date: str, days: int = 3) -> list[dict]:
    """Editor's rule (1 Dec 2026): never write a topic we already have. The word checks in drop_previews_and_repeats
    missed the same match told in another language ("中国队8比1韩国队" after our English China 8-1 South Korea), a
    paid draft for nothing. So before any story is written, ONE short AI call (no web search, a tiny fraction of a
    draft's cost) compares today's candidates, in any language, with our stories of the last `days` days (published,
    drafts and rejected) and drops every candidate about the same event without a real new development.
    If the check cannot run, the candidates go through unchanged (the word checks still apply)."""
    from datetime import date as _D
    from .llm import generate, provider
    if not picked or provider(cfg) == "mock":
        return picked
    try:
        start = _D.fromordinal(_D.fromisoformat(date).toordinal() - days).isoformat()
    except ValueError:
        return picked
    ours = [a for a in articles if (a.get("date") or "") >= start and a.get("type") == "news"]
    if not ours:
        return picked
    have = "\n".join(f'- {(a.get("en") or {}).get("headline", "")} | {(a.get("en") or {}).get("subheadline", "")}'
                     for a in ours)
    cands = "\n".join(f'{n}. ' + " / ".join([it["title"]] + [r.get("title", "") for r in it.get("also_reported_by", [])][:2])
                      for n, it in enumerate(picked, 1))
    system = ("You check a sports news site for repeated topics. Headlines may be in English, Chinese, Russian or "
              "Khmer. Output JSON only.")
    prompt = ("OUR STORIES (last %d days):\n%s\n\nCANDIDATES:\n%s\n\n" % (days, have, cands) +
              "Which candidates are about an event or topic we already covered (same match, same result, same "
              "transfer, same announcement, a reaction to it or another angle on it)? A candidate is NEW only if it "
              "reports a real new development: a new match or result, a final score after our preview, a decision "
              "after our report of a hearing, and so on.\n"
              'Answer as JSON: {"repeats": [{"n": <candidate number>, "same_as": "<our headline>"}]}')
    try:
        text, _, _ = generate(cfg, system, prompt)
        m = re.search(r"\{.*\}", text or "", re.S)
        reps = (json.loads(m.group(0)) if m else {}).get("repeats") or []
    except Exception as e:  # noqa: BLE001
        log.warning("Repeat check (AI) skipped: %s", str(e)[:150])
        return picked
    drop = {}
    for r in reps:
        try:
            drop[int(r.get("n"))] = r.get("same_as", "")
        except (TypeError, ValueError):
            continue
    out = []
    for n, it in enumerate(picked, 1):
        if n in drop:
            log.info("Skipped before writing (repeat topic, same as our \"%s\"): %s", drop[n], it["title"])
        else:
            out.append(it)
    return out


def value_test_text() -> str:
    """The editor's value test (memos/general.md, section '## Value test ...'), or '' if it is not there."""
    m = re.search(r"^## Value test.*?(?=^## |\Z)", read_text(MEMOS / "general.md"), re.S | re.M)
    return m.group(0).strip() if m else ""


def ai_value_filter(cfg: dict, picked: list[dict]) -> list[dict]:
    """Editor's rule (3 Dec 2026): no stories that only retell what ESPN, BBC or Sky already covered in full (the
    Suns-Pelicans trade and a Premier League award shortlist were drafted and rejected for this). The writer saw the
    value test, but the picker did not, so it kept choosing such stories. ONE short AI call (no web search) applies
    the test in memos/general.md to the candidates before any draft is paid for. If the test is missing or the check
    cannot run, the candidates go through unchanged. Editor, 6 Dec 2026: if EVERY candidate fails, the run must not
    end empty-handed: the one the AI names as the strongest (most room for an original, outcome-focused angle) is
    still written, and the editor decides."""
    from .llm import generate, provider
    test = value_test_text()
    if not picked or not test or provider(cfg) == "mock":
        return picked
    cands = "\n".join(f'{n}. [{it.get("region") or "?"} · {1 + len(it.get("also_reported_by", []))} outlets] ' +
                      " / ".join([it["title"]] + [r.get("title", "") for r in it.get("also_reported_by", [])][:2])
                      for n, it in enumerate(picked, 1))
    system = ("You are the editor of a sports news site for readers in Cambodia and Southeast Asia. "
              "Headlines may be in English, Chinese, Russian, Thai, Vietnamese or Khmer. Output JSON only.")
    prompt = (f"THE EDITOR'S VALUE TEST:\n{test}\n\nCANDIDATES:\n{cands}\n\n"
              "Which candidates fail the test, i.e. a story with none of the listed values, that the big English "
              "outlets already covered in full? Also name the single strongest candidate: the one with the most room "
              "for an original story about what happens next (outcome, consequences, a Southeast Asian angle).\n"
              'Answer as JSON: {"fail": [{"n": <candidate number>, "why": "<a few words>"}], "best": <candidate number>}')
    try:
        text, _, _ = generate(cfg, system, prompt)
        m = re.search(r"\{.*\}", text or "", re.S)
        answer = json.loads(m.group(0)) if m else {}
        fails = answer.get("fail") or []
    except Exception as e:  # noqa: BLE001
        log.warning("Value test (AI) skipped: %s", str(e)[:150])
        return picked
    drop = {}
    for f in fails:
        try:
            drop[int(f.get("n"))] = f.get("why", "")
        except (TypeError, ValueError):
            continue
    out = []
    for n, it in enumerate(picked, 1):
        if n in drop:
            log.info("Skipped before writing (fails the value test: %s): %s", drop[n], it["title"])
        else:
            out.append(it)
    if not out and picked:
        try:
            best = int(answer.get("best") or 1)
        except (TypeError, ValueError):
            best = 1
        keep = picked[best - 1] if 1 <= best <= len(picked) else picked[0]
        log.info("All candidates failed the value test; still writing the strongest one for the editor to judge: %s",
                 keep["title"])
        out.append(keep)
    return out


def drop_previews_and_repeats(items: list[dict], articles: list[dict], date: str, days: int = 7) -> list[dict]:
    """Remove pre-match items and stories we already have (published, drafted, rejected or written by hand in the
    last `days` days), comparing the item's headline(s) with our headlines and the titles of the sources we used."""
    from datetime import date as _D
    from rapidfuzz import fuzz
    try:
        start = _D.fromordinal(_D.fromisoformat(date).toordinal() - days).isoformat()
    except ValueError:
        start = ""
    ours, links = [], set()
    for a in articles:
        if (a.get("date") or "") < start:
            continue
        for lang in ("en", "zh", "ru"):
            h = (a.get(lang) or {}).get("headline")
            if h:
                ours.append(h.lower())
        for src in a.get("sources") or []:
            if src.get("title"):
                ours.append(src["title"].split(": ", 1)[-1].lower())
            if src.get("url"):
                links.add(src["url"])
    # Same match, other angle (editor, 30 Nov 2026): "Alcaraz digesting Davis Cup defeat" was written after our
    # Italy 2-1 Spain story and only then auto-rejected as a duplicate, a paid draft for nothing. Now an item whose
    # headlines name both teams of a match we covered in the last 3 days is skipped BEFORE writing, unless its
    # headlines give a different score (a new meeting of the same teams).
    from .standards import _team
    try:
        recent = _D.fromordinal(_D.fromisoformat(date).toordinal() - 3).isoformat()
    except ValueError:
        recent = ""
    matches = []
    for a in articles:
        m = a.get("match") if isinstance(a.get("match"), dict) else None
        if m and (a.get("date") or "") >= recent and _team(m.get("home")) and _team(m.get("away")):
            matches.append((_team(m["home"]), _team(m["away"]), {f'{m.get("home_score")}-{m.get("away_score")}',
                            f'{m.get("away_score")}-{m.get("home_score")}'}, a["id"]))
    out = []
    for it in items:
        titles = [it["title"]] + [r.get("title", "") for r in it.get("also_reported_by", [])]
        raw = " ".join(t or "" for t in titles)
        blob = " " + _team(raw) + " "
        scores = {f"{x}-{y}" for x, y in re.findall(r"(\d+)\s*(?:[-:–]|比)\s*(\d+)", raw)}

        def named(team: str) -> bool:      # English name, or its Chinese name in a Chinese headline (1 Dec 2026)
            return f" {team} " in blob or any(z in raw for z in TEAM_ZH.get(team, ()))
        hit = next((mid for h, aw, sc, mid in matches if named(h) and named(aw) and (not scores or scores & sc)), None)
        if hit:
            log.info("Skipped (same match as our story %s, nothing new): %s", hit, it["title"])
            continue
        if any(PREVIEW.search(t or "") for t in titles):
            log.info("Skipped (pre-match piece, no previews): %s", it["title"])
            continue
        if any(LIVE.search(t or "") for t in titles):
            log.info("Skipped (match still in progress, live update): %s", it["title"])
            continue
        its_links = {it.get("link")} | {r.get("link") for r in it.get("also_reported_by", [])}
        same = [o for t in titles if len(t or '') >= 16 for o in ours if len(o) >= 16   # short titles match too easily
                if fuzz.token_set_ratio(t.lower(), o) >= 82]
        # A result after our pre-event piece is new news (22 Nov 2026: "Stirling knocks out Procházka" was skipped
        # because we had the weigh-in story with the same two names).
        if same and any(RESULT.search(t or "") for t in titles) and not any(RESULT.search(o) for o in same):
            log.info("Kept (result after our pre-event story): %s", it["title"])
            same = []
        if its_links & links or same:
            log.info("Skipped (we already have this story): %s", it["title"])
            continue
        out.append(it)
    return out


def _news_context(item: dict) -> dict:
    body = C.fetch_full_text(item["link"])
    links = [{"title": f"{item['source']}: {item['title']}", "url": item["link"]}]
    links += [{"title": f"{o['source']}: {o.get('title', '')}", "url": o["link"]} for o in item.get("also_reported_by", [])]
    src = (f"HEADLINE: {item['title']}\nPUBLISHER: {item['source']}\nPUBLISHED: {item['published']}\n"
           f"SPORT: {item.get('sport') or 'unknown'}\nLINK: {item['link']}\nSUMMARY: {item['summary']}\n")
    for o in item.get("also_reported_by", []):
        src += f"ALSO REPORTED BY {o['source']}: {o.get('title', '')}\n"
    if body:
        src += f"\nARTICLE TEXT (for facts only, do not copy):\n{body}\n"
    return {"title": item["title"], "sport": item.get("sport"), "sources": src, "source_links": links}


def must_cover(memo: str) -> list[tuple[str, list[str]]]:
    """Memo lines 'Must cover: <topic>' followed by optional 'Source: <url>' lines."""
    out: list[tuple[str, list[str]]] = []
    for line in memo.splitlines():
        low = line.strip().lower()
        if low.startswith("must cover:"):
            out.append((line.split(":", 1)[1].strip(), []))
        elif low.startswith("source:") and out:
            url = line.split(":", 1)[1].strip()
            if url.startswith("http"):
                out[-1][1].append(url)
    return [(t, u) for t, u in out if t]


def _must_context(topic: str, urls: list[str], items: list[dict]) -> dict | None:
    from rapidfuzz import fuzz
    words = [w for w in re.findall(r"\w+", topic.lower()) if len(w) > 3]
    matched = [i for i in items if fuzz.token_set_ratio(topic.lower(), i["title"].lower()) >= 60
               or (words and sum(w in i["title"].lower() for w in words) >= max(2, len(words) // 2))][:4]
    src, links = f"EDITOR'S ASSIGNMENT: {topic}\n", []
    for i in matched:
        src += f"\nHEADLINE: {i['title']}\nPUBLISHER: {i['source']}\nPUBLISHED: {i['published']}\nSUMMARY: {i['summary']}\n"
        links.append({"title": f"{i['source']}: {i['title']}", "url": i["link"]})
    got_text = False
    for u in urls:
        body = C.fetch_full_text(u)
        if body:
            got_text = True
            src += f"\nARTICLE TEXT from {u} (for facts only, do not copy):\n{body}\n"
        links.append({"title": u.split("/")[2], "url": u})
    if not matched and not got_text:
        return None
    return {"title": topic, "sources": src, "source_links": links, "_matched": matched}


def merge_articles(new: list[dict], existing: list[dict]) -> list[dict]:
    """New stories first; an update replaces the story with the same ID in place."""
    upd = {a["id"]: a for a in new if a.pop("_update", False)}
    fresh = [a for a in new if a["id"] not in upd]
    return fresh + [upd.get(a["id"], a) for a in existing]


def retry_translations(cfg: dict, articles: list[dict], limit: int = 5) -> int:
    """Stories saved in English only (AI was overloaded) get their Chinese/Russian versions on a later run."""
    from .writer import localize
    langs = cfg["languages"].get("others", ["zh", "ru"])
    n = 0
    for a in articles:
        from .site import stale
        if n >= limit or a.get("status") == "rejected" or all(a.get(l) and not stale(a, l) for l in langs):
            continue
        loc = localize(cfg, a["en"])
        ok = 0
        for l in langs:
            if isinstance(loc.get(l), dict) and loc[l].get("headline"):
                a[l] = {k: loc[l].get(k, "") for k in ("headline", "subheadline", "body_markdown", "social_post")}
                ok += 1
        if ok == len(langs):
            from .common import now_iso
            a["translated_at"] = now_iso(cfg)
            a["lang_updated"] = {l: a["translated_at"] for l in langs}
        log.info("Translation retry for %s: %s", a["id"], [l for l in langs if a.get(l)])
        n += 1
    return n


def run_inbox() -> list[dict]:
    """Only import editor's articles from inbox/ (no AI news writing)."""
    log_to_file("last_inbox.log")
    cfg = load_config()
    date = today(cfg)
    state = read_json(STATE, {})
    from .inbox import import_inbox
    new = import_inbox(cfg, date, state)
    if cfg["publish"].get("photos", True):
        from .images import attach_images
        for a in new:
            if "images" in a:            # updates keep their photos
                continue
            try:
                attach_images(a)
            except Exception as e:  # noqa: BLE001
                log.warning("Photos failed for %s: %s", a["id"], e)
    write_json(STATE, state)
    from .standards import stamp
    stamp(cfg, new, date)              # ethics / professionalism / sources check, shown in the review message
    articles = merge_articles(new, load_articles())
    retry_translations(cfg, [a for a in articles if a not in new])
    save_articles(articles)
    from .exporters import export_day
    export_day(cfg, date, [a for a in articles if a["date"] == date])
    from .publishers import send_digest, send_for_review
    if new:
        send_for_review(cfg, new)
        if cfg["publish"].get("email_digest"):
            send_digest(cfg, date, new)
    from .site import build_site
    build_site(cfg)
    log.info("Imported %d editor's article(s): %s", len(new), ", ".join(a["id"] for a in new))
    return new


FEATURES = ("history", "athlete_story")


def feature_plan(cfg: dict, plan: dict, articles: list[dict], date: str):
    """Weekly features (editor, 30 Nov 2026): at most `features_per_week` history / life stories in any 7 days,
    at least `feature_gap_days` apart, history and life story in turn, each time for the region furthest behind
    its quota among the features of the last 90 days. Returns (do_history, do_athlete, region)."""
    from datetime import date as _D, timedelta as _TD
    from .regions import counts, next_region
    feats = sorted((a for a in articles if a.get("type") in FEATURES and a.get("model") not in ("editor", "mock")),
                   key=lambda a: (str(a.get("date", "")), str(a.get("created", ""))))
    d = _D.fromisoformat(date)
    start = max((d - _TD(days=6)).isoformat(), str(plan.get("features_counted_from", "")))
    week = [a for a in feats if str(a.get("date", "")) >= start]
    if len(week) >= int(plan.get("features_per_week", 2)):
        log.info("Feature: %d already written this week: none today", len(week))
        return 0, 0, None
    if feats and str(feats[-1].get("date", "")) > (d - _TD(days=int(plan.get("feature_gap_days", 3)))).isoformat():
        log.info("Feature: last one on %s; the next comes later in the week", feats[-1].get("date"))
        return 0, 0, None
    hist = not feats or feats[-1]["type"] == "athlete_story"
    region = next_region(cfg, counts(feats, date, 90))
    log.info("Feature today: %s for region %s", "history" if hist else "life story", region)
    return (plan.get("history", 0) if hist else 0), (0 if hist else plan.get("athlete_story", 0)), region


def ai_drafts_since_billing_day(articles: list[dict], now=None) -> int:
    """Stories the AI wrote since Google's billing day began (midnight Pacific time = 15:00 Cambodia time in
    winter, 14:00 in summer), whatever happened to them: a rejected draft is still paid for. One count = one bar
    on the Gemini usage chart."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    pac = ZoneInfo("America/Los_Angeles")
    now = now or datetime.now(timezone.utc)
    start = now.astimezone(pac).replace(hour=0, minute=0, second=0, microsecond=0)
    n = 0
    for a in articles:
        if a.get("model") in ("editor", "mock") or not a.get("created"):
            continue
        try:
            t = datetime.fromisoformat(a["created"])
        except ValueError:
            continue
        if (t if t.tzinfo else t.replace(tzinfo=timezone.utc)) >= start:
            n += 1
    return n


def run_daily(publish_now: bool | None = None, once: bool = False) -> list[dict]:
    """once=True (the scheduled runs): do nothing if today's stories were already written. The daily job is
    scheduled 3 times because GitHub often starts scheduled jobs late, skips them, or a newer job in the same
    queue cancels a waiting one; the first run that gets through does the work, the others stop at once."""
    cfg = load_config()
    date = today(cfg)
    state = read_json(STATE, {})
    if once and state.get("daily_done") == date:
        print(f"Today's stories ({date}) are already written: nothing to do.")
        return []
    log_to_file()
    plan = cfg.get("daily_plan", {})
    memo = read_text(MEMOS / f"{date}.md").lower()
    new: list[dict] = []

    from .inbox import import_inbox
    new += import_inbox(cfg, date, state)        # your own articles from inbox/
    cap = plan.get("max_drafts_24h")             # editor, 30 Nov 2026: 5-6 AI drafts a day; rejected drafts cost too
    budget = None if not cap else max(0, int(cap) - ai_drafts_since_billing_day(load_articles()))
    if budget is not None:
        log.info("AI drafts allowed this run: %d (limit %d per Google billing day, which starts 15:00 Cambodia time)", budget, cap)

    def room() -> bool:
        return budget is None or sum(1 for a in new if a.get("model") != "editor") < budget

    raw_memo = read_text(MEMOS / f"{date}.md")
    musts = must_cover(raw_memo)
    items = C.collect(cfg) if (plan.get("news", 0) or musts) else []
    done_titles = []
    from .writer import split_memo
    assignment_memo = split_memo(raw_memo)[1]
    covered = state.setdefault("must_covered", [])
    for topic, urls in musts:
        if topic.lower() in covered:
            log.info("Must cover %r: already written earlier — skipped", topic)
            continue
        ctx = _must_context(topic, urls, items)
        if not ctx:
            log.error("Must cover %r: no source text found — add a 'Source: <link>' line to the memo", topic)
            continue
        log.info("Must cover: %s (%d source(s))", topic, len(ctx["source_links"]))
        try:
            ctx["assignment_memo"] = assignment_memo
            new.append(write_article(cfg, "news", ctx, date))
            done_titles += [x["title"] for x in ctx.pop("_matched", [])]
            covered.append(topic.lower())
        except Exception as e:  # noqa: BLE001
            log.error("Must-cover story failed (%s): %s", topic, e)

    if plan.get("news", 0) and "skip: news" not in memo:
        n_left = max(0, plan["news"] - len(new))
        if budget is not None:
            n_left = min(n_left, max(0, budget - sum(1 for a in new if a.get("model") != "editor")))
        items = [i for i in items if i["title"] not in done_titles]
        from .regions import counts, pick_balanced
        rcfg = cfg.get("regions") or {}
        bal = counts(load_articles() + new, date, rcfg.get("window_days", 7), rcfg.get("counted_from", ""), news_only=True)
        today_news = counts(load_articles() + new, date, 1, news_only=True)       # for the daily cap per region
        items = drop_previews_and_repeats(items, load_articles() + new, date)
        if n_left:
            from .corroborate import confirm
            items = confirm(items, cfg)            # 2+ independent outlets, no politics: before any AI is spent
        spare = (cfg.get("corroborate") or {}).get("spare_attempts", 2)
        picked = pick_balanced(cfg, items, n_left + spare, bal, plan.get("max_per_sport", 1), today=today_news) if n_left else []
        from .regions import ensure_asia
        picked = ensure_asia(items, picked, n_left, plan.get("min_asia_news", 1), plan.get("asia_min_share", 0.3),
                             today=today_news, caps=rcfg.get("daily_cap"))
        picked = ai_repeat_filter(cfg, picked, load_articles() + new, date)
        picked = ai_value_filter(cfg, picked)
        from .standards import auto_reject_reasons
        good = 0
        for it in picked:
            if good >= n_left or not room():
                break
            log.info("Picked [%s %s %.1f · %d outlets] %s", it.get("region"), it.get("sport"), it["score"],
                     1 + len(it.get("also_reported_by", [])), it["title"])
            try:
                ctx = _news_context(it)
                art = write_article(cfg, "news", ctx, date)
                art["region"] = it.get("region") or art.get("region")
                new.append(art)
                done_titles.append(it["title"])
                why = auto_reject_reasons(cfg, art)
                if any(w.startswith("duplicate") for w in why):
                    # editor, 1 Dec 2026: a repeated topic means the checks failed; stop writing, don't spend more
                    log.error("PAUSED: a repeated topic was written (%s). No more news stories this run.", "; ".join(why))
                    break
                if why:
                    log.warning("Draft will be auto-rejected (%s); trying the next story", "; ".join(why))
                else:
                    good += 1
            except Exception as e:  # noqa: BLE001
                log.error("News article failed (%s): %s", it["title"], e)

    C.mark_seen(done_titles)   # failed stories stay available for the next run

    from .regions import LABEL, article_region, counts, next_region
    win = (cfg.get("regions") or {}).get("window_days", 7)
    do_history, do_athlete = plan.get("history", 0), plan.get("athlete_story", 0)
    feat_focus = None
    if plan.get("features_per_week"):        # editor, 30 Nov 2026: 1-2 features a week, history and life story in turn
        do_history, do_athlete, feat_focus = feature_plan(cfg, plan, load_articles() + new, date)
    elif plan.get("alternate_features"):     # one feature a day: history on even days, life story on odd days
        from datetime import date as _D
        even = _D.fromisoformat(date).toordinal() % 2 == 0
        do_history, do_athlete = (do_history and even), (do_athlete and not even)
    # a rejected history story also counts: the same day's event would only be written again
    done_hist = [a for a in load_articles() if a.get("type") == "history" and a.get("date") == date]
    if do_history and done_hist:
        log.info("History story for %s already written (%s): not repeated", date, done_hist[0]["id"])
    if do_history and not done_hist and "skip: history" not in memo and room():
        try:
            focus = feat_focus or next_region(cfg, counts(load_articles() + new, date, win))
            from .factsource import history_context
            hctx = history_context(date[5:], focus)
            if not hctx:
                log.warning("No dated sport event found for %s: no history story today (never written from memory)", date[5:])
                if feat_focus:                   # weekly feature: write the life story instead
                    do_athlete = plan.get("athlete_story", 0)
            else:
                art = write_article(cfg, "history", hctx, date)
                art["region"] = article_region(art) if article_region(art) != "global" else hctx.get("region_hint", "global")
                new.append(art)
        except Exception as e:  # noqa: BLE001
            log.error("History article failed: %s", e)

    athletes = load_athletes()
    if do_athlete and athletes and "skip: athlete" not in memo and room():
        idx = state.get("athlete_idx", 0) % len(athletes)
        focus = feat_focus or next_region(cfg, counts(load_articles() + new, date, win))
        order = [(idx + k) % len(athletes) for k in range(len(athletes))]
        # never repeat an athlete written about in the last 6 months (13 Nov 2026: Sorn Seavmey came up twice)
        from datetime import date as _D, timedelta as _TD
        since = (_D.fromisoformat(date) - _TD(days=180)).isoformat()
        recent = [x for x in load_articles() + new if x.get("type") == "athlete_story" and x.get("status") != "rejected"
                  and str(x.get("date", "")) >= since]
        def _done(ath):
            nm = ath["name"].lower()
            return any(nm in (x.get("en") or {}).get("headline", "").lower()
                       or nm in [str(t).lower() for t in x.get("athletes") or []] for x in recent)
        fresh = [i for i in order if not _done(athletes[i])] or order
        idx = next((i for i in fresh if athletes[i].get("region", "global") == focus), fresh[0])  # region behind target
        a = athletes[idx]
        ctx = {"fmt": {"athlete": a["name"], "sport": a.get("sport", ""), "notes": a.get("notes", "")},
               "title": a["name"], "sport": a.get("sport", ""),
               "athlete_memo": read_text(MEMOS / "athletes" / f"{slugify(a['name'])}.md")}
        from .factsource import athlete_context
        ctx["sources"], ctx["source_links"] = athlete_context(a.get("wikipedia") or a["name"])
        try:
            art = write_article(cfg, "athlete_story", ctx, date)
            art["region"] = a.get("region") or article_region(art)
            new.append(art)
            state["athlete_idx"] = idx + 1          # only move on when the story was written
        except Exception as e:  # noqa: BLE001
            log.error("Athlete story failed (%s): %s", a["name"], e)

    write_json(STATE, state)
    if cfg["publish"].get("photos", True):
        from .images import attach_images
        for a in new:
            if "images" in a:
                continue
            try:
                attach_images(a)
            except Exception as e:  # noqa: BLE001
                log.warning("Photos failed for %s: %s", a["id"], e)
    from .collect import save_wire
    save_wire(cfg)
    from .standards import auto_reject_reasons, stamp
    stamp(cfg, new, date)              # ethics / professionalism / sources check, shown in the review message
    for a in new:
        why = auto_reject_reasons(cfg, a)
        if why:                        # never reaches the editor: fails the site's standards
            a["status"], a["auto_rejected"] = "rejected", why
            log.warning("Auto-rejected %s (%s): %s", a["id"], a["en"].get("headline", "")[:60], "; ".join(why)[:300])
    kept = [a for a in new if a["status"] != "rejected"]
    log.info("Drafts for review: %d of %d (others auto-rejected by the standards check)", len(kept), len(new))
    articles = merge_articles(new, load_articles())
    if cfg["publish"].get("photos", True):
        from .images import backfill
        try:
            backfill(articles)           # older published stories that never had a photo lookup
        except Exception as e:  # noqa: BLE001
            log.warning("Photo backfill failed: %s", e)
    from .images import apply_overrides, load_overrides
    apply_overrides(articles, load_overrides())
    retry_translations(cfg, articles)
    save_articles(articles)
    log.info("Wrote %d new articles for %s", len(new), date)
    try:
        from .radarwatch import record
        record(new)                          # one-week radar test (editor, 30 Nov 2026): no AI cost
    except Exception as e:  # noqa: BLE001
        log.warning("Radar watch not saved: %s", e)
    if kept:                                 # only a run with real drafts counts; if the AI failed or every draft
        st = read_json(STATE, {})            # was auto-rejected, the next scheduled time tries again
        st["daily_done"] = date
        write_json(STATE, st)
    if not new:
        log.error("No articles were written today — see the warnings above (data/last_run.log)")

    from .exporters import export_day
    export_day(cfg, date, [a for a in articles if a["date"] == date])

    from .publishers import publish_articles, send_digest, send_for_review
    auto = cfg["publish"].get("auto_publish", False) if publish_now is None else publish_now
    if kept:
        if auto:
            publish_articles(cfg, [a["id"] for a in kept])
        else:
            send_for_review(cfg, kept)
        if cfg["publish"].get("email_digest"):
            send_digest(cfg, date, kept, published=auto)

    from .site import build_site
    build_site(cfg)
    return new
