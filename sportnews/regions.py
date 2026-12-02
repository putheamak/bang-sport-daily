"""Regional balance: which part of the world a story is about, and which region is behind its weekly target.

Targets live in config.yaml under `regions:` (shares of all stories over a rolling window, default 7 days).
The quota is a TARGET, never a reason to publish a weak story: if a region has no good candidate today,
the slot goes to the best story from the next region that is behind.
"""
from __future__ import annotations

import re
from datetime import date as Date, timedelta

ORDER = ["cambodia", "sea", "china", "russia", "global"]          # most specific first
LABEL = {"global": "Global", "china": "China", "russia": "Russia", "sea": "Southeast Asia", "cambodia": "Cambodia"}
DEFAULT_TARGETS = {"global": 45, "china": 15, "russia": 15, "sea": 15, "cambodia": 10}

_KW = {
    "cambodia": r"cambodia|cambodian|khmer|phnom penh|siem reap|svay rieng|visakha|boeung ket|preah khan reach|"
                r"angkor tiger|kun khmer|bokator|morodok techo|柬埔寨|金边|камбодж|пномпень|"
                r"កម្ពុជា|ខ្មែរ|ភ្នំពេញ|សៀមរាប|ស្វាយរៀង|វិសាខា|បឹងកេត|អង្គរ|គុនខ្មែរ|ល្បុក្កតោ|មរតកតេជោ",
    "sea": r"southeast asia|south-east asia|asean|\baff\b|mitsubishi electric cup|sea games|thailand|thai\b|bangkok|"
           r"buriram|vietnam|vietnamese|hanoi|ho chi minh|indonesia|indonesian|jakarta|persib|persija|malaysia|"
           r"malaysian|kuala lumpur|johor darul|philippines|filipino|manila|singapore|singaporean|myanmar|laos|lao\b|"
           r"brunei|timor-leste|muay thai|pacquiao|lee chong wei|ratchanok|"
           r"东南亚|泰国|越南|印尼|马来西亚|菲律宾|新加坡|юго-восточн|таиланд|вьетнам|индонези|малайзи|филиппин|сингапур|"
           r"អាស៊ាន|អាស៊ីអាគ្នេយ៍|ស៊ីហ្គេម|ថៃ|វៀតណាម|ឥណ្ឌូណេស៊ី|ម៉ាឡេស៊ី|ហ្វីលីពីន|សិង្ហបុរី|ឡាវ|មីយ៉ាន់ម៉ា",
    "china": r"\bchina\b|chinese|beijing|shanghai|guangzhou|shenzhen|chengdu|wuhan|hangzhou|\bcsl\b|super league china|"
             r"chinese super league|\bcba\b|hong kong|macau|taipei|"
             r"中国|国足|女足|女排|中超|中甲|CBA|全运|省运|北京|上海|广州|深圳|杭州|成都|武汉|香港|台北|"
             r"китай|китайск|пекин|шанха",
    "russia": r"russia|russian|moscow|st petersburg|saint petersburg|kazan|sochi|zenit|spartak|cska|lokomotiv|"
              r"dynamo moscow|krasnodar|\bkhl\b|\brpl\b|ovechkin|kaprizov|medvedev|rublev|khabib|"
              r"росси|русск|москв|петербург|казан|сочи|зенит|спартак|цска|локомотив|динамо|краснодар|кхл|рпл|"
              r"俄罗斯|莫斯科",
}
_RX = {k: re.compile(v, re.I) for k, v in _KW.items()}


def classify(text: str, lang: str = "en") -> str:
    """Region of a story from its title/summary. Russian- or Chinese-language items count for that country
    only when they are about it (an NBA story in Chinese is still 'global')."""
    t = text or ""
    for region in ORDER[:-1]:
        if _RX[region].search(t):
            return region
    return "global"


def targets(cfg: dict) -> dict:
    t = dict(DEFAULT_TARGETS)
    t.update({k: v for k, v in ((cfg or {}).get("regions") or {}).items() if k in DEFAULT_TARGETS})
    total = sum(t.values()) or 1
    return {k: v / total for k, v in t.items()}


def article_region(a: dict) -> str:
    if a.get("region") in DEFAULT_TARGETS:
        return a["region"]
    en = a.get("en") or {}
    return classify(" ".join([en.get("headline", ""), en.get("subheadline", ""), " ".join(a.get("tags") or [])]))


def counts(articles: list[dict], today: str, days: int = 7, since: str = "", news_only: bool = False) -> dict:
    """Stories per region in the last `days` days (published + drafts waiting; rejected ones don't count).
    `since`: ignore stories before this date (editor, 2 Dec 2026: the new quota starts clean, stories written under
    the old 45% global quota must not make global look 'over quota'). `news_only`: features have their own plan."""
    start = max((Date.fromisoformat(today) - timedelta(days=days - 1)).isoformat(), since or "")
    c = {k: 0 for k in DEFAULT_TARGETS}
    for a in articles:
        if a.get("status") == "rejected" or str(a.get("date", "")) < start:
            continue
        if news_only and a.get("type") != "news":
            continue
        c[article_region(a)] += 1
    return c


def deficits(cfg: dict, c: dict, extra: int = 1) -> list[tuple[str, float]]:
    """Regions sorted by how far behind target they are, if `extra` more stories were written."""
    t = targets(cfg)
    total = sum(c.values()) + extra
    return sorted(((r, t[r] * total - c.get(r, 0)) for r in t), key=lambda x: -x[1])


def pick_balanced(cfg: dict, items: list[dict], n: int, c: dict, max_per_sport: int = 1,
                  min_share: float = 0.6, today: dict | None = None) -> list[dict]:
    """Choose n news items, each time from the region furthest behind its target that has a good candidate.
    'Good' = score at least `min_share` (60%) of the best score available (quality first)."""
    c = dict(c)
    pool = sorted(items, key=lambda x: -x["score"])
    for it in pool:
        it.setdefault("region", classify(f"{it.get('title', '')} {it.get('summary', '')}", it.get("lang", "en")))
    # editor, 2 Dec 2026: a region with a 0% quota is never written (no fallback), and a daily cap per region
    # (daily_region_cap, e.g. china: 1) stops one region filling every slot when the others are thin
    t = targets(cfg)
    caps = dict((cfg.get("regions") or {}).get("daily_cap") or {})
    used = dict(today or {})
    pool = [i for i in pool if t.get(i["region"], 0) > 0]
    picked, per_sport = [], {}
    while len(picked) < n:
        avail = [i for i in pool if i not in picked and per_sport.get(i.get("sport") or "other", 0) < max_per_sport
                 and (i["region"] not in caps or used.get(i["region"], 0) < caps[i["region"]])]
        if not avail:
            break
        bar = avail[0]["score"] * min_share
        choice = None
        for region, gap in deficits(cfg, c):
            cand = [i for i in avail if i["region"] == region and i["score"] >= bar]
            if cand:
                choice = cand[0]
                break
        choice = choice or avail[0]
        picked.append(choice)
        per_sport[choice.get("sport") or "other"] = per_sport.get(choice.get("sport") or "other", 0) + 1
        c[choice["region"]] = c.get(choice["region"], 0) + 1
        used[choice["region"]] = used.get(choice["region"], 0) + 1
    return picked


ASIA = ("cambodia", "sea", "china")


def ensure_asia(items: list[dict], picked: list[dict], n: int, min_asia: int = 1, share: float = 0.3,
                today: dict | None = None, caps: dict | None = None) -> list[dict]:
    """Editor's rule (13 Nov 2026): every day at least `min_asia` of the n news stories come from Asia
    (Cambodia, Southeast Asia or China), as long as a confirmed Asian story is at least `share` (30%) as strong as the
    day's best. Asian stories have fewer English outlets, so the bar is lower than for the normal balance."""
    if min_asia <= 0 or not picked:
        return picked
    head, tail = list(picked[:n]), list(picked[n:])
    # 2 Dec 2026: once a DAY, not once a run (3 runs a day each forced an Asian story, mostly Chinese)
    have = sum(1 for i in head if i.get("region") in ASIA) + sum((today or {}).get(r, 0) for r in ASIA)
    caps = caps or {}
    if have >= min_asia:
        return picked
    best = max(i.get("score", 0) for i in items) if items else 0
    pool = [i for i in sorted(items, key=lambda x: -x.get("score", 0))
            if i.get("region") in ASIA and i not in head and i.get("score", 0) >= best * share
            and (i.get("region") not in caps or (today or {}).get(i["region"], 0)
                 + sum(1 for h in head if h.get("region") == i["region"]) < caps[i["region"]])]
    for cand in pool:
        if have >= min_asia:
            break
        # replace the weakest non-Asian story among today's picks; it becomes a spare
        weakest = min((i for i in head if i.get("region") not in ASIA), key=lambda x: x.get("score", 0), default=None)
        if weakest is None:
            break
        head[head.index(weakest)] = cand
        tail = [weakest] + [t for t in tail if t is not cand]
        have += 1
    return head + tail


def next_region(cfg: dict, c: dict) -> str:
    return deficits(cfg, c)[0][0]


def balance_line(cfg: dict, c: dict) -> str:
    total = sum(c.values()) or 1
    t = targets(cfg)
    return " · ".join(f"{LABEL[r]} {c.get(r, 0) * 100 // total}% (target {round(t[r] * 100)}%)"
                      for r in ["global", "china", "russia", "sea", "cambodia"])
