"""Static public website (GitHub Pages): /en /zh /ru article pages, home pages, RSS, sitemap, optional review page.

Only PUBLISHED stories appear on the public site.
"""
from __future__ import annotations

import html
import json
import os
import re
import shutil
import urllib.parse
from datetime import datetime
from email.utils import format_datetime
from pathlib import Path

from .common import DOCS, load_articles, log, pretty_path, write_json
from .exporters import label

LANGS = ("en", "zh", "ru")
HTML_LANG = {"en": "en", "zh": "zh-Hans", "ru": "ru"}
LANG_LABEL = {"en": "English", "zh": "中文", "ru": "Русский"}
UI = {
    "en": {"latest": "Latest stories", "sources": "Sources", "more": "More stories", "home": "Home",
           "ai": "Written by {author} with AI assistance, from the sources listed below.", "empty": "The first stories are coming soon.",
           "all": "All", "rss": "RSS", "pen": "Pen name · AI-assisted · edited by {author}", "about": "About us"},
    "zh": {"latest": "最新文章", "sources": "资料来源", "more": "更多文章", "home": "首页",
           "ai": "本文由 {author} 在 AI 协助下根据下列来源撰写。", "empty": "首批文章即将发布。", "all": "全部", "rss": "RSS",
           "pen": "笔名 · AI 辅助写作 · 主编 {author}", "about": "关于我们"},
    "ru": {"latest": "Последние материалы", "sources": "Источники", "more": "Ещё материалы", "home": "Главная",
           "ai": "Текст подготовлен автором {author} с помощью ИИ на основе источников ниже.", "empty": "Первые материалы скоро появятся.",
           "all": "Все", "rss": "RSS", "pen": "Псевдоним · с помощью ИИ · редактор {author}", "about": "О проекте"},
}
TEMPLATE_DIR = Path(__file__).parent
E = html.escape


def md_to_html(md: str) -> str:
    out = []
    for block in re.split(r"\n\s*\n", (md or "").strip()):
        b = block.strip()
        if not b:
            continue
        if b.startswith("#"):
            first, _, rest = b.partition("\n")
            out.append(f"<h2>{_inline(first.lstrip('#').strip())}</h2>")
            if rest.strip():
                out.append("<p>" + _inline(rest.strip()).replace("\n", "<br>") + "</p>")
        elif re.match(r"^[-*] ", b):
            lis = [_inline(re.sub(r"^[-*]\s*", "", ln)) for ln in b.splitlines()]
            out.append("<ul>" + "".join("<li>" + x + "</li>" for x in lis) + "</ul>")
        elif b.startswith("|") and len(b.splitlines()) >= 2 and re.match(r"^\|?\s*:?-{3,}", b.splitlines()[1]):
            rows = [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in b.splitlines() if ln.strip()]
            head, body = rows[0], rows[2:]
            out.append('<div class="tablewrap"><table><thead><tr>' + "".join(f"<th>{_inline(c)}</th>" for c in head)
                       + "</tr></thead><tbody>" + "".join("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>"
                                                         for r in body) + "</tbody></table></div>")
        elif b.startswith(">"):
            quote = _inline(re.sub(r"^>\s?", "", b, flags=re.M))
            out.append("<blockquote>" + quote + "</blockquote>")
        else:
            out.append("<p>" + _inline(b).replace("\n", "<br>") + "</p>")
    return "\n".join(out)


def _inline(s: str) -> str:
    s = E(s, quote=False)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"\*(.+?)\*", r"<em>\1</em>", s)
    return re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2" rel="noopener nofollow" target="_blank">\1</a>', s)


def _plain(md: str, n: int = 160) -> str:
    t = re.sub(r"\[\[img:[\w-]+\]\]", "", md or "")
    t = re.sub(r"[#*>\[\]|]|\(https?://[^)]+\)|-{3,}", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t[:n] + ("…" if len(t) > n else "")


def _cap(t: str, n: int = 158) -> str:
    """Search snippet length (29 Dec 2026: 69 descriptions were over 160 characters and got cut by Google)."""
    t = re.sub(r"\s+", " ", t or "").strip()
    if len(t) <= n:
        return t
    cut = t[:n - 1].rsplit(" ", 1)[0] if " " in t[:n - 1] else t[:n - 1]
    return cut.rstrip(",;:-—") + "…"


def _feed_excerpt(L: dict, n: int = 420) -> str:
    """Feed summary: subheadline plus the start of the story, at least 300 characters (Flipboard's RSS guideline,
    checked 30 Nov 2026), cut at a word."""
    sub = (L.get("subheadline") or "").strip()
    t = _plain(L.get("body_markdown", ""), 5000).rstrip("…")
    text = f"{sub} {t}".strip() if sub else t
    if len(text) <= n:
        return text
    return text[:n].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def _base(cfg) -> str:
    from .common import site_url
    return site_url(cfg)


def _abs(cfg, url: str) -> str:
    """Full address for a picture (social previews need one): '../photos/x.png' -> 'https://site/photos/x.png'."""
    if url.startswith("../") and _base(cfg):
        return f"{_base(cfg)}/{url[3:]}"
    return url

def _own_img(cfg, im: dict | None) -> str:
    """Full address of a picture for previews (og:image, schema, RSS): our own copy on bangsportdaily.com when we
    have one (docs/photos/c/...), because Flipboard and other preview robots often cannot load Wikimedia links."""
    if not im or not im.get("url"):
        return ""
    from .reels import _local_file, DOCS
    p = _local_file(im)
    if im["url"].startswith("http") and p and p.is_file() and _base(cfg):
        return f"{_base(cfg)}/{p.relative_to(DOCS).as_posix()}"
    return _abs(cfg, im["url"])


def _og_img(cfg, im: dict | None) -> str:
    """Link-card picture (og:image): a 1200x630 crop of our own copy, because Bluesky, Telegram and others cut a
    tall photo through the middle (Sotto's face was cut off on Bluesky). Portrait photos keep the upper part, where
    faces usually are; an image's `focus: [x, y]` (0-1) overrides. Falls back to the normal picture."""
    if not im or not im.get("url"):
        return ""
    from .reels import _local_file, DOCS
    p = _local_file(im)
    if not (im["url"].startswith("http") and p and p.is_file() and _base(cfg)):
        return _own_img(cfg, im)
    out = p.with_name(p.stem + "-og.jpg")
    if not out.is_file():
        try:
            from PIL import Image
            with Image.open(p) as img:
                img = img.convert("RGB")
                w, h = img.size
                fx, fy = (im.get("focus") or [0.5, 0.25 if h > w else 0.45])[:2]
                if w / h > 1200 / 630:
                    cw, ch = round(h * 1200 / 630), h
                else:
                    cw, ch = w, round(w * 630 / 1200)
                x = min(max(round(fx * w - cw / 2), 0), w - cw)
                y = min(max(round(fy * h - ch / 2), 0), h - ch)
                img.crop((x, y, x + cw, y + ch)).resize((1200, 630), Image.LANCZOS).save(out, "JPEG", quality=85)
        except Exception:  # noqa: BLE001
            return _own_img(cfg, im)
    return f"{_base(cfg)}/{out.relative_to(DOCS).as_posix()}"


def _site_name(cfg, lang):
    s = cfg["site"]
    return {"en": s["name"], "zh": s.get("name_zh", s["name"]), "ru": s.get("name_ru", s["name"])}[lang]


def _tagline(cfg, lang):
    return cfg["site"].get(f"tagline_{lang}", "")


MONTHS = {"en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
          "ru": ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября",
                 "ноября", "декабря"]}
UI2 = {
    "en": {"top": "Top stories", "latest_lbl": "Latest", "world": "Around the world", "world_note": "Headlines from other outlets",
           "follow": "Follow us on Telegram", "follow_btn": "Join the channel", "cols": "Our columnists", "read": "min read",
           "more_in": "More", "share": "Share", "copy": "Copy link", "copied": "Copied", "photo": "Photo", "via": "via Wikimedia Commons",
           "features": "Features", "home": "Home", "sections": "Sections", "nostories": "No stories in this section yet.",
           "small": "Stories are written with AI assistance and edited by {author}. Columnists are pen names. Photos from Wikimedia Commons contributors under their licences.",
           "latest_side": "Latest"},
    "zh": {"top": "头条", "latest_lbl": "最新", "world": "全球速递", "world_note": "来自其他媒体的标题",
           "follow": "关注我们的 Telegram 频道", "follow_btn": "加入频道", "cols": "专栏作者", "read": "分钟阅读",
           "more_in": "更多", "share": "分享", "copy": "复制链接", "copied": "已复制", "photo": "图片", "via": "来自维基共享资源",
           "features": "专题", "home": "首页", "sections": "栏目", "nostories": "本栏目暂无文章。",
           "small": "本站文章在 AI 协助下撰写，并由 {author} 编辑。专栏作者均为笔名。图片来自维基共享资源贡献者，遵循其授权协议。",
           "latest_side": "最新"},
    "ru": {"top": "Главное", "latest_lbl": "Срочно", "world": "В мире", "world_note": "Заголовки других СМИ",
           "follow": "Подписывайтесь в Telegram", "follow_btn": "Открыть канал", "cols": "Наши колумнисты", "read": "мин чтения",
           "more_in": "Ещё", "share": "Поделиться", "copy": "Скопировать ссылку", "copied": "Скопировано", "photo": "Фото",
           "via": "Викисклад", "features": "Истории", "home": "Главная", "sections": "Разделы", "nostories": "В этом разделе пока нет материалов.",
           "small": "Материалы готовятся с помощью ИИ и редактируются автором {author}. Колумнисты — псевдонимы. Фото — авторы Викисклада, по их лицензиям.",
           "latest_side": "Последнее"},
}
NAV_ORDER = ["football", "basketball", "tennis", "combat", "motorsport", "olympic", "hockey", "cricket", "history", "athlete_story"]


def fmt_date(d: str, lang: str) -> str:
    try:
        y, m, dd = (int(x) for x in d[:10].split("-"))
    except ValueError:
        return d
    if lang == "zh":
        return f"{y}年{m}月{dd}日"
    if lang == "ru":
        return f"{dd} {MONTHS['ru'][m - 1]} {y}"
    return f"{dd} {MONTHS['en'][m - 1]} {y}"


UPDATED_LBL = {"en": "Updated", "zh": "更新于", "ru": "Обновлено"}


def updated_note(a: dict, lang: str) -> str:
    """Editor, 6 Dec 2026: a published story that was changed later (new results, a correction) shows when, e.g.
    ' · Updated 6 Dec 2026, 22:22 (GMT+7)'. Only for changes more than an hour after publishing."""
    from datetime import datetime as _dt
    pub, upd = a.get("published_at") or "", a.get("updated_at") or ""
    try:
        if not pub or not upd or (_dt.fromisoformat(upd) - _dt.fromisoformat(pub)).total_seconds() < 3600:
            return ""
    except ValueError:
        return ""
    return (f' · <time datetime="{upd}">{UPDATED_LBL.get(lang, "Updated")} {fmt_date(upd[:10], lang)}, '
            f'{upd[11:16]} (GMT+7)</time>')


def read_minutes(L: dict, lang: str) -> int:
    body = L.get("body_markdown", "")
    n = len(re.sub(r"\s", "", body)) / 400 if lang == "zh" else len(body.split()) / (180 if lang == "ru" else 230)
    return max(1, round(n))


def sport_key(cfg, a) -> str:
    """Section of a story: history / athlete_story by type, else the detected sport (or 'default')."""
    if a["type"] in ("history", "athlete_story"):
        return a["type"]
    cols = cfg.get("columnists") or {}
    own = (a.get("sport") or "").strip().lower()
    if own in (cfg.get("sports") or {}):          # the story's own sport wins ("Grand Prix" in a skating headline is not F1)
        return own
    from .collect import detect_sport
    sport = detect_sport(f"{a.get('sport', '')} {a.get('en', {}).get('headline', '')}", cfg.get("sports", {}))
    if not sport and a.get("sport"):
        low = a["sport"].lower()
        sport = next((k for k in cols if k in low or low in k), None)
        if not sport and any(w in low for w in ("box", "mma", "ufc", "wrest", "judo", "fight")):
            sport = "combat"
        if not sport and any(w in low for w in ("athlet", "swim", "skat", "gymn", "badminton", "table tennis", "volley")):
            sport = "olympic"
    return sport or "default"


def stale(a, lang) -> bool:
    """A translation older than the latest English correction is hidden until it is re-translated."""
    if lang == "en" or not a.get("updated_at"):
        return False
    ts = (a.get("lang_updated") or {}).get(lang) or a.get("translated_at") or ""
    return ts < a["updated_at"]


def columnist(cfg, a) -> dict:
    """The pen-name columnist for a story (by section)."""
    cols = cfg.get("columnists") or {}
    return cols.get(sport_key(cfg, a)) or cols.get("default") or {"en": cfg["site"]["author"]}


DESK = {"en": "{s} Desk", "zh": "{s}编辑组", "ru": "Отдел «{s}»"}
AUTH_NOTE = {
    "author": {"en": "AI-assisted · reviewed by the author", "zh": "AI 辅助写作 · 作者审核", "ru": "С помощью ИИ · проверено автором"},
    "desk": {"en": "AI-assisted · edited by {author}", "zh": "AI 辅助写作 · 主编 {author}", "ru": "С помощью ИИ · редактор {author}"},
}


def byline_mode(cfg) -> str:
    return cfg["site"].get("bylines", "author")


def byline_name(cfg, a, lang) -> str:
    mode = byline_mode(cfg)
    if mode == "pen_names":
        c = columnist(cfg, a)
        return c.get(lang) or c.get("en") or cfg["site"]["author"]
    if mode == "desk":
        return DESK[lang].format(s=section_name(cfg, sport_key(cfg, a), lang))
    return cfg["site"]["author"]


def byline_note(cfg, lang) -> str:
    mode = byline_mode(cfg)
    if mode == "pen_names":
        return UI[lang]["pen"].format(author=cfg["site"]["author"])
    return AUTH_NOTE[mode][lang].format(author=cfg["site"]["author"])


def note_link(cfg) -> str:
    return "about.html#columnists" if byline_mode(cfg) == "pen_names" else "editorial.html"


def section_name(cfg, key, lang) -> str:
    c = (cfg.get("columnists") or {}).get(key, {})
    if key == "athlete_story":
        return label("athlete_story", lang)
    if key == "history":
        return label("history", lang)
    return c.get(f"beat_{lang}") or key.title()


def section_file(key) -> str:
    return f"section-{key}.html"


def initials(name: str) -> str:
    parts = [p for p in re.split(r"[\s·\-]+", name) if p]
    if not parts:
        return "B"
    if re.search(r"[一-鿿]", name):
        return name[0]
    return (parts[0][0] + (parts[-1][0] if len(parts) > 1 else "")).upper()


def _img(a, i=0, cls="ph", size="") -> str:
    imgs = a.get("images") or []
    if i < len(imgs):
        im = imgs[i]
        return (f'<img class="{cls}" src="{E(im.get("local") or im["url"])}"{_srcset(im, cls)}{_dims(im)} alt="{E(im.get("subject", ""))}" '
                f'loading="lazy" decoding="async" referrerpolicy="no-referrer">')
    return ""


_DIMS: dict = {}


def _dims(im) -> str:
    """ width="..." height="..." for photos on our own site, so the browser keeps their space while they load
    (no page jump = better Core Web Vitals / CLS)."""
    path = im.get("local") or im.get("url") or ""
    if not path.startswith("../"):
        return ""
    if path not in _DIMS:
        try:
            from PIL import Image
            with Image.open(DOCS / path[3:]) as img:
                _DIMS[path] = img.size
        except Exception:  # noqa: BLE001
            _DIMS[path] = None
    wh = _DIMS[path]
    return f' width="{wh[0]}" height="{wh[1]}"' if wh else ""


_SMALL: dict = {}


def _own_small(path: str) -> tuple[str, int] | None:
    """640px phone copy of an editor's own photo (docs/photos/*.jpg, e.g. combined covers), made at build time.
    29 Dec 2026: these covers were 200-250 KB each and made the home page the slowest page on phones."""
    if path in _SMALL:
        return _SMALL[path]
    _SMALL[path] = None
    if not re.match(r"^\.\./photos/[^/]+\.(jpe?g|png)$", path, re.I) or re.search(r"-640\.jpe?g$", path):
        return None
    try:
        from PIL import Image
        src = DOCS / path[3:]
        small = src.with_name(src.stem + "-640.jpg")
        with Image.open(src) as img:
            w = img.width
            if w <= 700:
                return None
            if not small.exists() or small.stat().st_mtime < src.stat().st_mtime:
                sm = img.convert("RGB")
                sm.thumbnail((640, 640 * img.height // w + 1), Image.LANCZOS)
                sm.save(small, "JPEG", quality=78, optimize=True, progressive=True)
        _SMALL[path] = (f"../photos/{small.name}", w)
    except Exception:  # noqa: BLE001  (a missing small copy only costs speed)
        _SMALL[path] = None
    return _SMALL[path]


def _srcset(im, cls="") -> str:
    """Phones get the 640px copy, larger screens the full one (photos copied to our own site, and the editor's
    own photos in docs/photos/)."""
    sizes = "(max-width: 900px) 100vw, 760px" if cls == "heroimg" else "(max-width: 700px) 100vw, 50vw"
    if not im.get("local_sm"):
        own = _own_small(im.get("local") or im.get("url") or "")
        if not own:
            return ""
        return f' srcset="{E(own[0])} 640w, {E(im.get("local") or im["url"])} {own[1]}w" sizes="{sizes}"'
    return f' srcset="{E(im["local_sm"])} 640w, {E(im["local"])} 1200w" sizes="{sizes}"'


def _cover(cfg, a, lang, cls="ph") -> str:
    """Photo if we have one, otherwise a designed cover in the section colour."""
    im = _img(a, 0, cls)
    if im:
        return im
    key = sport_key(cfg, a)
    return f'<div class="{cls} cover k-{key}" aria-hidden="true"><span>{E(section_name(cfg, key, lang))}</span></div>'


def _credit(im, lang) -> str:
    if im.get("parts"):             # combined photo: each part keeps its own author and licence
        bits = []
        for c in im["parts"]:
            lic = (f'<a href="{E(c["license_url"])}" rel="noopener nofollow" target="_blank">{E(c["license"])}</a>'
                   if c.get("license_url") else E(c["license"]))
            who = (f'<a href="{E(c["page"])}" rel="noopener nofollow" target="_blank">{E(c["artist"])}</a>'
                   if c.get("page") else E(c["artist"]))
            bits.append(f'{E(c.get("label", ""))}: {who} / {lic}')
        subj = f'{E(im["subject"])} · ' if im.get("subject") else ""
        return f'{subj}{UI2[lang]["photo"]}: {"; ".join(bits)} {UI2[lang]["via"]}'.rstrip()
    lic = f'<a href="{E(im["license_url"])}" rel="noopener nofollow" target="_blank">{E(im["license"])}</a>' if im.get("license_url") else E(im["license"])
    who = (f'<a href="{E(im["page"])}" rel="noopener nofollow" target="_blank">{E(im["artist"])}</a>'
           if im.get("page") else E(im["artist"]))
    via = E(im["via"]) if im.get("via") else ("" if im.get("url", "").startswith("../photos/") else UI2[lang]["via"])
    subj = f'{E(im["subject"])} · ' if im.get("subject") else ""
    return f'{subj}{UI2[lang]["photo"]}: {who} / {lic} {via}'.rstrip()


def _kicker(cfg, a, lang) -> str:
    key = sport_key(cfg, a)
    return f'<span class="kick k-{key}">{E(section_name(cfg, key, lang))}</span>'


def _css_ver() -> str:
    """Short fingerprint of the stylesheet: a changed style gets a new address, so browsers and Cloudflare
    cannot keep showing the old one (21 Nov 2026: embed boxes showed unstyled from a cached style.css)."""
    import hashlib
    return hashlib.sha1((TEMPLATE_DIR / "site.css").read_bytes()).hexdigest()[:8]


def article_noindex(cfg, a: dict, now=None) -> bool:
    """A story kept on the site but out of Google (editor, 1 Dec 2026): listed in seo.noindex_articles, or global /
    Russian news older than seo.old_news.after_days (published on or after old_news.from), unless in keep_indexed."""
    from datetime import datetime, timedelta, timezone
    seo = cfg.get("seo") or {}
    if a.get("id") in (seo.get("noindex_articles") or []):
        return True
    rule = seo.get("old_news") or {}
    if not rule or a.get("id") in (seo.get("keep_indexed") or []) or a.get("type") != "news":
        return False
    if a.get("region") not in (rule.get("regions") or []):
        return False
    try:
        pub = datetime.fromisoformat(a.get("published_at") or "")
    except ValueError:
        return False
    if pub.date().isoformat() < str(rule.get("from", "")):
        return False
    now = now or datetime.now(timezone.utc)
    return now - pub > timedelta(days=int(rule.get("after_days", 14)))


def _seo_noindex(cfg, path: str) -> bool:
    """True for a page kept out of Google (seo.* in config.yaml), e.g. "zh/contact.html" or a story's page."""
    lang, _, name = path.partition("/")
    seo = cfg.get("seo") or {}
    name = name.removesuffix(".html")
    return (lang in (seo.get("noindex_langs") or []) or name in (seo.get("noindex") or {}).get(lang, [])
            or name in cfg.get("_noindex_slugs", ()))


# 25 Dec 2026 (editor): Bing Webmaster Tools warned that these pages had almost no meta description (the tennis page's
# was just "Tennis"). English only: the Chinese and Russian pages are out of search. 120-160 characters each, and
# only what the page really holds.
META_DESC = {
    "home": "Independent sport news from Phnom Penh: Cambodian and Southeast Asian football, Kun Khmer, badminton and tennis, plus the biggest events in world sport.",
    "football": "Football news and analysis with a Southeast Asian focus: the Cambodian Premier League, Shopee Cup, AFC competitions, national teams and major world stories.",
    "basketball": "Basketball news from Asia and beyond: Gilas Pilipinas, China and the FIBA World Cup qualifiers, plus selected NBA stories, with sources on every report.",
    "tennis": "Tennis news with an Asian angle: Alex Eala, Janice Tjen and the region's rising players, plus the Grand Slams, the Davis Cup and the stories behind them.",
    "combat": "Kun Khmer, Muay Thai, kickboxing, boxing and MMA news: Cambodian and Southeast Asian fighters, K-1, ONE Championship, UFC results and what comes next.",
    "motorsport": "Formula 1 and MotoGP news and analysis: race results, driver moves, the calendar and what the big decisions in motorsport mean for fans in Southeast Asia.",
    "olympic": "Badminton, table tennis, swimming, squash, athletics and more: Olympic sport news with a focus on Southeast Asian and Asian athletes and their road to 2028.",
    "hockey": "Ice hockey news from the NHL and Russia's KHL: results, trades and milestones, told clearly for readers in Asia and around the world, with sources listed.",
    "cricket": "Cricket news from around the world, from international tournaments and host decisions to the players who shape the game, with sources listed on every story.",
    "history": "On this day in sport: the matches, records and turning points that changed football, boxing, Formula 1, chess and more, retold with sources on every story.",
    "athlete_story": "Life stories of athletes from Cambodia, Southeast Asia and the world: where they came from, the setbacks they faced and how they reached the top of sport.",
    "about": "About Bang Sport Daily: who runs this sport news site from Phnom Penh, Cambodia, how stories are written with AI assistance, and how each one is reviewed.",
    "editorial": "How Bang Sport Daily works: our rules on sources, fact-checking, AI-assisted writing, human review, photos and corrections, and the things we never publish.",
    "privacy": "How Bang Sport Daily handles your data: no accounts, no cookies of our own, cookie-free visit counts, and embedded posts that load only when you click them.",
    "terms": "Terms of use for Bang Sport Daily: how you may quote and link to our stories, who owns the photos, and why nothing on this site is betting advice.",
    "contact": "Contact Bang Sport Daily in Phnom Penh, Cambodia, by email for corrections, questions, photo credits or takedown requests. We reply within a few working days.",
}


def meta_desc(key: str, lang: str, fallback: str) -> str:
    return META_DESC.get(key, fallback) if lang == "en" else fallback


def _page(cfg, lang, title, desc, body, alternates: dict[str, str], canonical: str, extra_head: str = "",
          ticker: list | None = None, og_image: str = "", active: str = "", noindex: bool = False,
          og_type: str = "website") -> str:
    base = _base(cfg)
    desc = _cap(desc)
    hidden = (cfg.get("seo") or {}).get("noindex_langs") or []
    alt = "".join(f'<link rel="alternate" hreflang="{HTML_LANG[l]}" href="{base}/{pretty_path(p)}">'
                  for l, p in alternates.items() if l not in hidden) if base else ""      # no hreflang to no-index pages
    if base and "en" in alternates:
        alt += f'<link rel="alternate" hreflang="x-default" href="{base}/{pretty_path(alternates["en"])}">'
    # max-image-preview:large lets Google Discover show our 1200px+ cover photos as large cards
    # Editor, 1 Dec 2026: pages listed under seo.noindex in config.yaml stay on the site but out of Google (e.g. the
    # Chinese and Russian about/contact/privacy pages). Reversible: remove them from the list and Google re-indexes.
    noindex = noindex or _seo_noindex(cfg, f'{lang}/{canonical.rsplit("/", 1)[-1]}')
    robots = ('\n<meta name="robots" content="noindex,follow">' if noindex
              else '\n<meta name="robots" content="max-image-preview:large">')
    # No Google ads on pages that are mostly other outlets' headlines (AdSense "replicated content" policy):
    # the Talking Points pages never load the ad code. See COMPLIANCE.md.
    ads_id = "" if active in NO_ADS else (cfg["site"].get("adsense_client") or "")
    adsense = (f'\n<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={E(ads_id)}" crossorigin="anonymous"></script>'
               if ads_id else "")
    switch = "".join(f'<a href="../{p}" class="{"on" if l == lang else ""}" hreflang="{HTML_LANG[l]}">{LANG_LABEL[l]}</a>'
                     for l, p in alternates.items())
    tg = cfg["site"].get(f"telegram_{lang}") or ""
    from .talking import T as TP_T
    nav = (f'<a href="index.html" class="{"on" if active == "home" else ""}">{UI2[lang]["home"]}</a>'
           + (f'<a href="talking-points.html" class="tp-nav {"on" if active == "talking" else ""}">{TP_T[lang]["nav"]}</a>'
              if _tp_has(lang) or active == "talking" else "")) + "".join(
        f'<a href="{section_file(k)}" class="k-{k} {"on" if active == k else ""}">{E(section_name(cfg, k, lang))}</a>'
        for k in NAV_ORDER if k in (cfg.get("columnists") or {}))
    tick = ""
    if ticker:
        items = "".join(f'<a href="{t["slug"]}.html">{E(t[lang]["headline"])}</a>' for t in ticker[:8])
        tick = (f'<div class="ticker"><div class="wrap"><span class="tlabel">{UI2[lang]["latest_lbl"]}</span>'
                f'<div class="tviewport"><div class="ttrack">{items}{items}</div></div></div></div>')
    cols = cfg.get("columnists") or {}
    foot_sections = "".join(f'<li><a href="{section_file(k)}">{E(section_name(cfg, k, lang))}</a></li>' for k in NAV_ORDER if k in cols)
    og = f'<meta property="og:image" content="{E(_abs(cfg, og_image))}">' if og_image else ""
    # 2 Dec 2026: Flipboard/Facebook show og:title as the card headline; the " — Bang Sport Daily" suffix only
    # belongs in the browser tab (og:site_name names the site on the card instead)
    suffix = f" — {_site_name(cfg, lang)}"
    og_title = title[:-len(suffix)] if title.endswith(suffix) and len(title) > len(suffix) else title
    return f"""<!doctype html>
<html lang="{HTML_LANG[lang]}">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{E(title)}</title>
<meta name="description" content="{E(desc)}">
{f'<link rel="canonical" href="{base}/{pretty_path(canonical)}">' if base else ''}{alt}
<meta property="og:title" content="{E(og_title)}"><meta property="og:site_name" content="{E(_site_name(cfg, lang))}"><meta property="og:description" content="{E(desc)}"><meta property="og:type" content="{og_type}">{f'<meta property="og:url" content="{base}/{pretty_path(canonical)}">' if base else ''}{og}
<meta name="twitter:card" content="summary_large_image">
<link rel="alternate" type="application/rss+xml" href="feed.xml" title="RSS">
<link rel="preload" href="../fonts/oswald-latin-wght-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="icon" href="../favicon.ico" sizes="32x32"><link rel="icon" href="../favicon.svg" type="image/svg+xml"><link rel="apple-touch-icon" href="../apple-touch-icon.png">
<link rel="stylesheet" href="../style.css?v={_css_ver()}">{robots}{adsense}
{extra_head}
</head>
<body class="l-{lang}">
<a class="skip" href="#main">Skip to content</a>
<div class="topbar"><div class="wrap">
  <span class="today" data-lang="{lang}"></span>
  <nav class="langs" aria-label="Language">{switch}</nav>
  {f'<a class="tg" href="https://t.me/{E(tg)}" target="_blank" rel="noopener">Telegram</a>' if tg else ''}{f' <a class="fb" href="{E(cfg["site"]["facebook_url"])}" target="_blank" rel="noopener">Facebook</a>' if cfg["site"].get("facebook_url") else ''}{f' <a class="wa" href="{E(cfg["site"]["whatsapp_url"])}" target="_blank" rel="noopener">WhatsApp</a>' if cfg["site"].get("whatsapp_url") else ''}
</div></div>
<header class="masthead"><div class="wrap">
  <a class="brand" href="index.html"><b>BANG</b><span>SPORT</span><i>DAILY</i></a>
  <p class="tagline">{E(_tagline(cfg, lang))}</p>
</div></header>
<nav class="sportnav" aria-label="{UI2[lang]['sections']}"><div class="wrap">{nav}</div></nav>
{tick}
<main id="main">{body}</main>
<footer class="foot"><div class="wrap fgrid">
  <div><a class="brand light" href="index.html"><b>BANG</b><span>SPORT</span><i>DAILY</i></a>
       <p>{E(_tagline(cfg, lang))}</p></div>
  <div><h4>{UI2[lang]['sections']}</h4><ul>{foot_sections}</ul></div>
  <div><h4>{E(_site_name(cfg, lang))}</h4><ul><li><a href="about.html">{UI[lang]['about']}</a></li>{f'<li><a href="author.html">{AUTHOR_T[lang]}</a></li>' if byline_mode(cfg) != "pen_names" else ""}
       <li><a href="editorial.html">{LEGAL_T["editorial"][lang]}</a></li><li><a href="contact.html">{LEGAL_T["contact"][lang]}</a></li>
       <li><a href="privacy.html">{LEGAL_T["privacy"][lang]}</a></li><li><a href="terms.html">{LEGAL_T["terms"][lang]}</a></li>
       <li><a href="feed.xml">RSS</a></li>
       {f'<li><a href="https://t.me/{E(tg)}" target="_blank" rel="noopener">Telegram</a></li>' if tg else ''}</ul></div>
  <div><h4>Language</h4><ul>{"".join(f'<li><a href="../{p}">{LANG_LABEL[l]}</a></li>' for l, p in alternates.items())}</ul></div>
</div><div class="wrap small">© {datetime.now().year} {E(_site_name(cfg, lang))} · {E(SMALL[byline_mode(cfg) == "pen_names"][lang].format(author=cfg['site']['author']))}</div></footer>
<script>
(function(){{var el=document.querySelector('.today');if(!el)return;var l=el.dataset.lang,loc={{en:'en-GB',zh:'zh-CN',ru:'ru-RU'}}[l];
try{{el.textContent=new Date().toLocaleDateString(loc,{{weekday:'long',year:'numeric',month:'long',day:'numeric'}})}}catch(e){{}}}})();
document.querySelectorAll('[data-copy]').forEach(function(b){{b.addEventListener('click',function(){{var u=location.href;
(navigator.clipboard?navigator.clipboard.writeText(u):Promise.reject()).then(function(){{b.textContent=b.dataset.done}}).catch(function(){{prompt('',u)}})}})}});
</script>
</body></html>"""


def _card(cfg, a, lang, size="std") -> str:
    L = a[lang]
    dek = L.get("subheadline") or _plain(L.get("body_markdown", ""), 140)
    return (f'<a class="card {size}" href="{a["slug"]}.html">'
            f'<div class="media">{_cover(cfg, a, lang)}</div>'
            f'<div class="txt">{_kicker(cfg, a, lang)}<h3>{E(L["headline"])}</h3>'
            + (f'<p>{E(dek)}</p>' if size != "mini" else "")
            + f'<span class="meta"><time>{fmt_date(a["date"], lang)}</time></span></div></a>')


def _fresh_wire(items: list, max_hours: int = 48) -> list:
    """Only headlines from the last 2 days: an out-of-date box is hidden instead of shown."""
    from datetime import datetime, timedelta, timezone
    cut = datetime.now(timezone.utc) - timedelta(hours=max_hours)
    out = []
    for x in items:
        try:
            if datetime.fromisoformat(str(x.get("published"))) >= cut:
                out.append(x)
        except (TypeError, ValueError):
            continue
    return out


def _rail(cfg, lang, wire, latest=None, tp: str = "") -> str:
    parts = [tp] if tp else []
    if latest:
        parts.append(f'<section class="box"><h4 class="boxh">{UI2[lang]["latest_side"]}</h4><ol class="latest">'
                     + "".join(f'<li><a href="{a["slug"]}.html">{_kicker(cfg, a, lang)}<span>{E(a[lang]["headline"])}</span></a></li>' for a in latest)
                     + "</ol></section>")
    w = _fresh_wire((wire or {}).get(lang) or []) if cfg["site"].get("wire_box", True) else []
    if w:
        parts.append(f'<section class="box"><h4 class="boxh">{UI2[lang]["world"]}</h4><p class="note">{UI2[lang]["world_note"]}</p><ol class="wire">'
                     + "".join(f'<li><a href="{E(x["link"])}" target="_blank" rel="noopener nofollow"><span>{E(x["title"])}</span>'
                               f'<em>{E(x["source"])} ↗</em></a></li>' for x in w[:10]) + "</ol></section>")
    tg = cfg["site"].get(f"telegram_{lang}")
    if tg:
        fbu = cfg["site"].get("facebook_url") or ""
        fbb = f' <a class="btn fbbtn" href="{E(fbu)}" target="_blank" rel="noopener">Facebook →</a>' if fbu else ""
        wau = cfg["site"].get("whatsapp_url") or ""
        fbb += f' <a class="btn wabtn" href="{E(wau)}" target="_blank" rel="noopener">WhatsApp →</a>' if wau else ""
        dom = (cfg["site"].get("custom_domain") or "").strip()
        if dom:                                     # Google "preferred source" (Top Stories); plain link, no Google script
            fbb += (f' <a class="btn gbtn" href="https://www.google.com/preferences/source?q={E(dom)}" target="_blank" '
                    f'rel="noopener">{PREFERRED_T[lang]} →</a>')
        parts.append(f'<section class="box cta"><h4>{UI2[lang]["follow"]}</h4><a class="btn" href="https://t.me/{E(tg)}" target="_blank" rel="noopener">{UI2[lang]["follow_btn"]} →</a>{fbb}</section>')
    if byline_mode(cfg) != "pen_names":
        bio = cfg["site"].get(f"author_bio_{lang}") or cfg["site"].get("author_bio_en", "")
        parts.append(f'<section class="box"><h4 class="boxh">{AUTHOR_T[lang]}</h4><div class="authorbox">'
                     f'<span class="mono">{E(initials(cfg["site"]["author"]))}</span><div><b>{E(cfg["site"]["author"])}</b>'
                     f'<p>{E(bio)}</p><a class="pen" href="author.html">{MORE_AUTHOR[lang]}</a> · '
                     f'<a class="pen" href="editorial.html">{LEGAL_T["editorial"][lang]}</a></div></div></section>')
        return '<aside class="rail">' + "".join(parts) + "</aside>"
    cols = cfg.get("columnists") or {}
    parts.append(f'<section class="box"><h4 class="boxh">{UI2[lang]["cols"]}</h4><ul class="cols">'
                 + "".join(f'<li><span class="mono k-{k}">{E(initials(c.get(lang) or c.get("en", "")))}</span>'
                           f'<a href="{section_file(k)}"><b>{E(c.get(lang) or c.get("en", ""))}</b><small>{E(c.get("beat_" + lang, ""))}</small></a></li>'
                           for k, c in cols.items() if k != "default")
                 + f'</ul><a class="pen" href="about.html#columnists">{E(UI[lang]["pen"].format(author=cfg["site"]["author"]))}</a></section>')
    return '<aside class="rail">' + "".join(parts) + "</aside>"


def _share(cfg, a, lang) -> str:
    url = f"{_base(cfg)}/{lang}/{a['slug']}" if _base(cfg) else ""
    if not url:
        return ""
    u, t = urllib.parse.quote(url, safe=""), urllib.parse.quote(a[lang]["headline"], safe="")
    nets = [("Telegram", f"https://t.me/share/url?url={u}&text={t}"),
            ("Facebook", f"https://www.facebook.com/sharer/sharer.php?u={u}"),
            ("X", f"https://twitter.com/intent/tweet?url={u}&text={t}"),
            ("WhatsApp", f"https://wa.me/?text={t}%20{u}")]
    if lang == "ru":
        nets.insert(1, ("VK", f"https://vk.com/share.php?url={u}"))
    if lang == "zh":
        nets.insert(1, ("Weibo", f"https://service.weibo.com/share/share.php?url={u}&title={t}"))
    links = "".join(f'<a href="{h}" target="_blank" rel="noopener">{n}</a>' for n, h in nets)
    return (f'<div class="share"><span>{UI2[lang]["share"]}</span>{links}'
            f'<button type="button" data-copy data-done="{UI2[lang]["copied"]}">{UI2[lang]["copy"]}</button></div>')


def _figure(im, lang) -> str:
    return (f'<figure class="inline"><img src="{E(im.get("local") or im["url"])}"{_srcset(im)}{_dims(im)} alt="{E(im.get("subject", ""))}" '
            f'loading="lazy" referrerpolicy="no-referrer"><figcaption>{_credit(im, lang)}</figcaption></figure>')


def _body_photos(a, lang) -> str:
    html_body = md_to_html(a[lang].get("body_markdown", ""))
    all_imgs = a.get("images") or []
    if "[[img:" in html_body:          # editor placed photos/charts: [[img:2]] = the 2nd photo of the story
        def put(m):
            key = m.group(1)
            im = next((x for x in all_imgs if x.get("ref") == key), None)
            if im is None and key.isdigit() and 0 < int(key) <= len(all_imgs):
                im = all_imgs[int(key) - 1]
            if im is None or (all_imgs and im is all_imgs[0]):
                return ""                                # missing photo, or already shown as the top photo
            return _figure(im, lang)
        return re.sub(r"<p>\[\[img:([\w-]+)\]\]</p>", put, html_body)
    imgs = all_imgs[1:3]
    if not imgs:
        return html_body
    paras = html_body.split("\n")
    slots = [3, 7]
    for im, pos in reversed(list(zip(imgs, slots))):
        if pos < len(paras):
            fig = (f'<figure class="inline"><img src="{E(im.get("local") or im["url"])}"{_srcset(im)}{_dims(im)} alt="{E(im.get("subject", ""))}" loading="lazy" '
                   f'referrerpolicy="no-referrer"><figcaption>{_credit(im, lang)}</figcaption></figure>')
            paras.insert(pos, fig)
    return "\n".join(paras)


EMBED_UI = {
    "en": {"show_video": "Show the video", "watch_yt": "Watch on YouTube", "show_photo": "Show the photo", "by_photo": "Photo: {who}", "show": "Show the post", "note": "Loads {p}. {p} may set cookies.", "by": "Post by {who} on {p}",
           "kept": "embedded from the original post, not copied"},
    "zh": {"show_video": "显示视频", "watch_yt": "在 YouTube 观看", "show_photo": "显示图片", "by_photo": "图片：{who}", "show": "显示该帖子", "note": "将加载 {p}，{p} 可能会设置 Cookie。", "by": "{who} 在 {p} 上发布",
           "kept": "嵌入原帖，未复制图片"},
    "ru": {"show_video": "Показать видео", "watch_yt": "Смотреть на YouTube", "show_photo": "Показать фото", "by_photo": "Фото: {who}", "show": "Показать публикацию", "note": "Загрузится {p}; {p} может установить cookie.", "by": "Публикация {who} в {p}",
           "kept": "встроено из оригинальной публикации, не скопировано"},
}
_EMBED_JS = ("var f=this.parentNode,i=document.createElement('iframe');i.src=f.dataset.src;i.height=f.dataset.h;"
             "i.loading='lazy';i.title=f.dataset.t;i.setAttribute('scrolling','no');i.setAttribute('allowfullscreen','');"
             "this.replaceWith(i);return false")


def _embed(e: dict, lang: str) -> str:
    """Click-to-load box for an official Instagram/Facebook post. Nothing is requested from Meta (no cookies)
    until the reader clicks; then the post loads from Meta in an iframe. The picture is never copied to our site."""
    U = EMBED_UI.get(lang, EMBED_UI["en"])
    p, who = e.get("platform", ""), e.get("account") or e.get("platform", "")
    photo = p == "Getty Images"                        # a single photo, not a social post
    show = U["show_photo"] if photo else U["show"]
    by = U["by_photo"].format(who=who if "getty" in who.lower() else f"{who} / Getty Images") if photo \
        else U["by"].format(who=who, p=p)
    if p == "YouTube":                                 # a video: "Show the video", credit the channel when known
        show = U["show_video"]
        by = U["by"].format(who=e["account"], p=p) if e.get("account") else U["watch_yt"]
    cap = e.get("caption") or ""
    if isinstance(cap, dict):
        cap = cap.get(lang) or cap.get("en") or ""
    return (f'<figure class="embed embed-{E(re.sub(r"[^a-z]+", "-", p.lower()))}{" embed-vertical" if e.get("vertical") else ""}" data-src="{E(e["src"])}" data-h="{int(e.get("height", 700))}" data-t="{E(who)} · {E(p)}">'
            f'<button type="button" class="embed-load" onclick="{_EMBED_JS}">'
            f'<span class="embed-plat">{E(p)}</span>' + (f'<b>{E(who)}</b>' if who != p else '') +
            f''
            + (f'<span class="embed-cap">{E(cap)}</span>' if cap else "")
            + f'<span class="embed-cta">▶ {E(show)}</span><small>{E(U["note"].format(p=p))}</small></button>'
            f'<figcaption><a href="{E(e["url"])}" rel="noopener nofollow" target="_blank">{E(by)}</a>'
            f' · {E(U["kept"])}</figcaption></figure>')


def _body_with_images(a, lang) -> str:
    html_body = _body_photos(a, lang)
    embeds = a.get("embeds") or []
    if not embeds:
        return html_body
    if "[[embed:" in html_body:        # editor placed the post: [[embed:1]] = the first embedded post
        def put(m):
            k = int(m.group(1))
            return _embed(embeds[k - 1], lang) if 0 < k <= len(embeds) else ""
        return re.sub(r"<p>\[\[embed:(\d+)\]\]</p>", put, html_body)
    paras = html_body.split("\n")
    for n, e in reversed(list(enumerate(embeds))):
        paras.insert(min(len(paras), 5 + 4 * n), _embed(e, lang))
    return "\n".join(paras)


def _is_google_stub(url) -> bool:
    return "news.google.com/" in (url or "") or "vertexaisearch.cloud.google.com/" in (url or "")


def _shown_sources(sources: list[dict]) -> list[dict]:
    """Sources as readers see them: an unresolved Google redirect whose outlet is already listed with a real link
    is left out, and the same outlet without a link is shown once."""
    from urllib.parse import urlparse
    real = {urlparse(s.get("url") or "").netloc.removeprefix("www.") for s in sources if not _is_google_stub(s.get("url"))}
    out, seen = [], set()
    for s in sources:
        if _is_google_stub(s.get("url")):
            name = (s.get("title") or "").strip().lower().removeprefix("www.")
            if name in seen or any(r == name or r.endswith("." + name) for r in real):
                continue
            seen.add(name)
        out.append(s)
    return out


PREFERRED_T = {"en": "Add us on Google", "zh": "在 Google 上关注我们", "ru": "Добавить в Google"}
RELATED_T = {"en": ("Read also", "Related stories"), "zh": ("延伸阅读", "相关文章"), "ru": ("Читайте также", "Похожие материалы")}


def _entities(a) -> set[str]:
    return {str(x).strip().lower() for x in (a.get("tags") or []) + (a.get("athletes") or []) if str(x).strip()}


def related_stories(cfg, a, items, n: int = 6) -> list[tuple[int, dict]]:
    """Stories about the same teams/people first (shared tags or athletes), then the same sport, then the same
    region; newest first within a score (items are newest first). Editor, 27 Nov 2026: related links help readers
    and help Google find and value our stories. Returns [(score, story)]; score 0 = only a recent story."""
    ents, key, reg = _entities(a), sport_key(cfg, a), a.get("region")
    scored = []
    for i, r in enumerate(items):
        if r is a or r.get("id") == a.get("id"):
            continue
        sc = 4 * len(ents & _entities(r)) + (2 if sport_key(cfg, r) == key else 0) + (1 if reg and r.get("region") == reg else 0)
        scored.append((-sc, i, sc, r))
    scored.sort(key=lambda t: (t[0], t[1]))
    return [(sc, r) for _, _, sc, r in scored[:n]]


def _article_page(cfg, a, lang, related, latest, wire):
    L = a[lang]
    key = sport_key(cfg, a)
    alternates = {l: f"{l}/{a['slug']}.html" for l in LANGS if a.get(l) and not stale(a, l)}
    src = "".join((f'<li>{E(s["title"])}</li>' if _is_google_stub(s.get("url"))   # never show Google redirect links
                   else f'<li><a href="{E(s["url"])}" rel="noopener nofollow" target="_blank">{E(s["title"])}</a></li>')
                  for s in _shown_sources(a.get("sources", [])))
    strong = [r for sc, r in related if sc >= 4][:3]               # same team / person: links inside the story
    grid = [r for sc, r in related if r not in strong][:3]
    rel = "".join(_card(cfg, r, lang) for r in grid)
    also = "".join(f'<li><a href="{E(r["slug"])}.html">{E(r[lang]["headline"])}</a></li>' for r in strong)
    grid_title = RELATED_T[lang][1] if any(sc >= 2 for sc, r in related if r in grid) else UI[lang]["more"]
    name = byline_name(cfg, a, lang)
    imgs = a.get("images") or []
    hero = (f'<figure class="hero-fig">{_img(a, 0, "heroimg")}<figcaption>{_credit(imgs[0], lang)}</figcaption></figure>'
            if imgs else f'<figure class="hero-fig">{_cover(cfg, a, lang, "heroimg")}</figure>')
    ld = json.dumps({"@context": "https://schema.org", "@type": "NewsArticle", "headline": L["headline"][:110],
                     "datePublished": a.get("published_at") or a["created"], "inLanguage": HTML_LANG[lang],
                     "image": [_own_img(cfg, imgs[0])] if imgs else [],
                     "dateModified": max(a.get("updated_at") or "", a.get("published_at") or a["created"]),
                     "author": ({"@type": "Person", "name": cfg["site"]["author"], "url": f"{_base(cfg)}/{lang}/author"}
                                if byline_mode(cfg) != "pen_names" else
                                {"@type": "Person", "name": name, "description": "Pen name, edited by " + cfg["site"]["author"]}),
                     "publisher": {"@type": "Organization", "name": cfg["site"]["name"], "url": _base(cfg) or None,
                                   "logo": {"@type": "ImageObject", "url": f"{_base(cfg)}/icon-512.png",
                                            "width": 512, "height": 512}},
                     "mainEntityOfPage": f"{_base(cfg)}/{pretty_path(lang + '/' + a['slug'] + '.html')}",
                     "description": _cap(L.get("subheadline") or _plain(L.get("body_markdown", "")))},
                    ensure_ascii=False)
    crumbs_ld = json.dumps({"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": 1, "name": UI2[lang]["home"], "item": f"{_base(cfg)}/{lang}/"},
        {"@type": "ListItem", "position": 2, "name": section_name(cfg, key, lang),
         "item": f"{_base(cfg)}/{pretty_path(lang + '/' + section_file(key))}"},
        {"@type": "ListItem", "position": 3, "name": L["headline"][:110]}]}, ensure_ascii=False)
    # 29 Dec 2026: Google shows about 60 characters; the brand suffix pushed 180 of 199 titles past that, so it
    # is dropped when the title would get too long (og:site_name and the WebSite schema still name the site).
    head = L.get("seo_title") or L["headline"]
    suffix = f" — {_site_name(cfg, lang)}"
    title = head + suffix if lang != "en" or len(head + suffix) <= 65 else head
    pub_time = a.get("published_at") or a["created"]
    body = f"""<div class="wrap crumbs"><a href="index.html">{UI2[lang]['home']}</a> › <a href="{section_file(key)}">{E(section_name(cfg, key, lang))}</a></div>
<div class="wrap artgrid">
<article class="story">
  {_kicker(cfg, a, lang)}
  <h1>{E(L['headline'])}</h1>
  {f'<p class="dek">{E(L["subheadline"])}</p>' if L.get('subheadline') else ''}
  <div class="byline">
    <span class="mono k-{key}">{E(initials(name))}</span>
    <div><b>{f'<a href="author.html">{E(name)}</a>' if byline_mode(cfg) != "pen_names" else E(name)}</b> · {E(columnist(cfg, a).get('beat_' + lang, ''))}<br>
      <small><time datetime="{E(a.get('published_at') or a['created'])}">{fmt_date((a.get('published_at') or a['date'])[:10], lang)}{', ' + (a.get('published_at') or '')[11:16] + ' (GMT+7)' if a.get('published_at') else ''}</time>{updated_note(a, lang)} · {read_minutes(L, lang)} {UI2[lang]['read']} ·
      <a href="{note_link(cfg)}">{E(byline_note(cfg, lang))}</a></small></div>
  </div>
  {_share(cfg, a, lang)}
  {hero}
  <div class="prose">{_body_with_images(a, lang)}</div>
  {f'<aside class="readalso"><h4>{RELATED_T[lang][0]}</h4><ul>{also}</ul></aside>' if also else ''}
  <aside class="sources"><h4>{UI[lang]['sources']}</h4><ul>{src}</ul>
  <p class="ai">{E(UI[lang]['ai'].format(author=name))}</p></aside>
  {_share(cfg, a, lang)}
</article>
{_rail(cfg, lang, wire, latest)}
</div>
{f'<section class="wrap more"><h2 class="sech"><span>{grid_title}</span></h2><div class="grid g3">{rel}</div></section>' if rel else ''}"""
    return _page(cfg, lang, title, L.get("subheadline") or _plain(L.get("body_markdown", "")),
                 body, alternates, f"{lang}/{a['slug']}.html",
                 f'<meta property="article:published_time" content="{E(pub_time)}">'
                 f'<script type="application/ld+json">{ld}</script><script type="application/ld+json">{crumbs_ld}</script>',
                 og_image=_og_img(cfg, imgs[0]) if imgs else "", active=key, og_type="article")


def _website_ld(cfg, lang) -> str:
    """WebSite schema: tells Google the site's name (shown in Search and Google News)."""
    ld = {"@context": "https://schema.org", "@type": "WebSite", "name": cfg["site"]["name"],
          "alternateName": [x for x in {cfg["site"].get("name_zh"), "Bang Sport"} if x],
          "url": (_base(cfg) or "") + "/", "inLanguage": HTML_LANG[lang]}
    return f'<script type="application/ld+json">{json.dumps(ld, ensure_ascii=False)}</script>'


def _home_page(cfg, lang, items, wire):
    alternates = {l: f"{l}/index.html" for l in LANGS}
    if not items:
        body = f'<div class="wrap"><p class="empty">{UI[lang]["empty"]}</p></div>'
        return _page(cfg, lang, _site_name(cfg, lang), meta_desc("home", lang, _tagline(cfg, lang)), body, alternates, f"{lang}/index.html",
                     _website_ld(cfg, lang), active="home")
    news = [a for a in items if a["type"] == "news"] or items
    lead = news[0]
    side = [a for a in items if a is not lead][:4]
    L = lead[lang]
    used = {id(lead)} | {id(a) for a in side}
    top = [a for a in items if id(a) not in used][:6]
    athlete = next((a for a in items if a["type"] == "athlete_story"), None)
    history = next((a for a in items if a["type"] == "history"), None)
    feat = ""
    if athlete or history:
        def fcard(a):
            return (f'<a class="fcard" href="{a["slug"]}.html"><div class="media">{_cover(cfg, a, lang)}</div>'
                    f'<div class="txt">{_kicker(cfg, a, lang)}<h3>{E(a[lang]["headline"])}</h3>'
                    f'<p>{E(a[lang].get("subheadline") or _plain(a[lang].get("body_markdown", ""), 160))}</p>'
                    f'<span class="meta"><time>{fmt_date(a["date"], lang)}</time></span></div></a>')
        feat = (f'<section class="band"><div class="wrap"><h2 class="sech light"><span>{UI2[lang]["features"]}</span></h2>'
                f'<div class="fgrid2">{"".join(fcard(a) for a in (athlete, history) if a)}</div></div></section>')
    by_sec: dict[str, list] = {}
    for a in items:
        by_sec.setdefault(sport_key(cfg, a), []).append(a)
    secs = ""
    for k in NAV_ORDER:
        if k in ("history", "athlete_story") or not by_sec.get(k):
            continue
        secs += (f'<section class="sec"><h2 class="sech k-{k}"><span>{E(section_name(cfg, k, lang))}</span>'
                 f'<a href="{section_file(k)}">{UI2[lang]["more_in"]} →</a></h2>'
                 f'<div class="grid g3">{"".join(_card(cfg, a, lang, "mini") for a in by_sec[k][:3])}</div></section>')
    body = f"""<section class="wrap hero">
  <a class="lead" href="{lead['slug']}.html">
    <div class="media">{_cover(cfg, lead, lang, "ph")}</div>
    <div class="txt">{_kicker(cfg, lead, lang)}<h1>{E(L['headline'])}</h1>
      <p>{E(L.get('subheadline') or _plain(L.get('body_markdown', ''), 220))}</p>
      <span class="meta"><time>{fmt_date(lead['date'], lang)}</time> · {read_minutes(L, lang)} {UI2[lang]['read']}</span></div>
  </a>
  <div class="side">{"".join(_card(cfg, a, lang, "row") for a in side)}</div>
</section>
<div class="wrap homegrid">
  <div class="maincol">
    {f'<section class="sec first"><h2 class="sech"><span>{UI2[lang]["top"]}</span></h2><div class="grid g3">{"".join(_card(cfg, a, lang) for a in top)}</div></section>' if top else ''}
    {secs}
  </div>
  {_rail(cfg, lang, wire, tp=_tp_box(cfg, lang))}
</div>
{feat}"""
    return _page(cfg, lang, f"{_site_name(cfg, lang)} — {_tagline(cfg, lang)}", meta_desc("home", lang, _tagline(cfg, lang)), body, alternates,
                 f"{lang}/index.html", _website_ld(cfg, lang), ticker=items,
                 og_image=_og_img(cfg, (lead.get("images") or [None])[0]), active="home")


_TP: dict = {}


def _tp_box(cfg, lang) -> str:
    from .talking import home_box, SCRIPT
    box = home_box(cfg, lang, _TP.get("data") or {}, _TP.get("articles") or [])
    return box + SCRIPT if box else ""


NO_ADS = {"talking"}


def _tp_has(lang) -> bool:
    """Show the Talking Points menu link only in editions that have talking points right now."""
    d = _TP.get("data")
    return d is None or bool((d.get("board") or {}).get(lang))


def _talking_page(cfg, lang, data, articles) -> str:
    from .talking import page_body, T as TP_T
    alternates = {l: f"{l}/talking-points.html" for l in LANGS}
    body = page_body(cfg, lang, data, articles, _base(cfg))
    s = TP_T[lang]
    return _page(cfg, lang, f'{s["title"]} — {_site_name(cfg, lang)}', s["desc"], body, alternates,
                 f"{lang}/talking-points.html", active="talking", noindex=True)   # not indexed: see COMPLIANCE.md


def _section_page(cfg, lang, key, items, wire):
    alternates = {l: f"{l}/{section_file(key)}" for l in LANGS}
    name = section_name(cfg, key, lang)
    c = (cfg.get("columnists") or {}).get(key, {})
    col = c.get(lang) or c.get("en") or ""
    grid = "".join(_card(cfg, a, lang) for a in items) or f'<p class="empty">{UI2[lang]["nostories"]}</p>'
    body = f"""<div class="wrap sechero k-{key}"><h1>{E(name)}</h1>
{f'<p><span class="mono k-{key}">{E(initials(col))}</span> {E(col)} · <a href="about.html#columnists">{E(byline_note(cfg, lang))}</a></p>' if col and byline_mode(cfg) == "pen_names" else ''}</div>
<div class="wrap homegrid"><div class="maincol"><div class="grid g3">{grid}</div></div>{_rail(cfg, lang, wire)}</div>"""
    return _page(cfg, lang, f"{name} — {_site_name(cfg, lang)}", meta_desc(key, lang, name), body, alternates, f"{lang}/{section_file(key)}", active=key,
                 noindex=not items)


ABOUT = {
    "en": ("About Bang Sport Daily", """<p>Bang Sport Daily tells the stories of world sport — the news, the history and the people — in English, Chinese and Russian.</p>
<h2>How our stories are written</h2>
<p>Every story is drafted with the help of artificial intelligence, using reports from established news outlets as sources of facts. Each story lists its sources. Nothing is published until our editor, {author}, has reviewed and approved it.</p>
<h2 id="columnists">Our columnists are pen names</h2>
<p>Stories are signed with <strong>pen names</strong>, one for each sport. They are not real people: they are the voices of our AI-assisted writing, each focused on one beat, and all edited by {author}.</p>
<table>{rows}</table>
<h2>Photos</h2><p>Photos come from Wikimedia Commons and are used under their free licences; each photo shows its author and licence. When no free photo exists we use a designed section cover instead.</p>
<h2>Corrections</h2><p>If you find a mistake, please tell us and we will correct it.</p>"""),
    "zh": ("关于棒体育日报", """<p>棒体育日报用中文、英文和俄文讲述世界体育——新闻、历史与人物。</p>
<h2>我们的文章如何写成</h2>
<p>每篇文章都在人工智能协助下起草，事实来自权威新闻媒体，并在文末列出来源。所有文章均经主编 {author} 审核批准后才会发布。</p>
<h2 id="columnists">我们的专栏作者是笔名</h2>
<p>文章以<strong>笔名</strong>署名，每个运动项目一位。他们不是真实人物，而是我们 AI 辅助写作的不同声音，全部由 {author} 编辑。</p>
<table>{rows}</table>
<h2>图片</h2><p>图片来自维基共享资源，按其自由授权协议使用，每张图片均注明作者与授权。若无可用的自由图片，则使用栏目设计封面。</p>
<h2>更正</h2><p>如发现错误，请告诉我们，我们会及时更正。</p>"""),
    "ru": ("О проекте Bang Sport Daily", """<p>Bang Sport Daily рассказывает о мировом спорте — новости, история и люди — на русском, английском и китайском языках.</p>
<h2>Как пишутся наши материалы</h2>
<p>Каждый материал готовится с помощью искусственного интеллекта на основе сообщений авторитетных СМИ; источники указаны в конце. Ничего не публикуется без проверки и одобрения редактора — {author}.</p>
<h2 id="columnists">Наши колумнисты — псевдонимы</h2>
<p>Материалы подписаны <strong>псевдонимами</strong> — по одному на каждый вид спорта. Это не реальные люди, а голоса нашего текста, созданного с помощью ИИ; всё редактирует {author}.</p>
<table>{rows}</table>
<h2>Фотографии</h2><p>Фотографии взяты с Викисклада и используются по свободным лицензиям; у каждой указаны автор и лицензия. Если свободного фото нет, используется оформленная обложка раздела.</p>
<h2>Исправления</h2><p>Если вы нашли ошибку, сообщите нам — мы её исправим.</p>"""),
}


def _about_page(cfg, lang):
    title, body = ABOUT[lang]
    if byline_mode(cfg) != "pen_names":
        body = re.sub(r'<h2 id="columnists">.*?</table>\n', ABOUT_AUTHOR[lang], body, flags=re.S)
    cols = cfg.get("columnists") or {}
    rows = "".join(f"<tr><td><strong>{E(c.get(lang) or c.get('en', ''))}</strong></td><td>{E(c.get('beat_' + lang, ''))}</td></tr>"
                   for k, c in cols.items() if k != "default")
    html_body = (f'<div class="wrap"><article class="story narrow"><h1>{E(title)}</h1><div class="prose about">'
                 + body.format(author=E(cfg["site"]["author"]), rows=rows) + "</div></article></div>")
    return _page(cfg, lang, f"{title} — {_site_name(cfg, lang)}", meta_desc("about", lang, title), html_body,
                 {l: f"{l}/about.html" for l in LANGS}, f"{lang}/about.html")


LEGAL_T = {"editorial": {"en": "Editorial policy", "zh": "编辑方针", "ru": "Редакционная политика"},
           "privacy": {"en": "Privacy policy", "zh": "隐私政策", "ru": "Конфиденциальность"},
           "terms": {"en": "Terms of use", "zh": "使用条款", "ru": "Условия использования"},
           "contact": {"en": "Contact", "zh": "联系我们", "ru": "Контакты"}}
AUTHOR_T = {"en": "About the author", "zh": "关于作者", "ru": "Об авторе"}
MORE_AUTHOR = {"en": "All stories", "zh": "全部文章", "ru": "Все материалы"}
SMALL = {
    False: {"en": "Stories are written with AI assistance and reviewed by {author} before publication. Photos: Wikimedia Commons contributors, under their licences.",
            "zh": "本站文章在 AI 协助下撰写，发布前由 {author} 审核。图片来自维基共享资源贡献者，遵循其授权协议。",
            "ru": "Материалы готовятся с помощью ИИ и проверяются автором {author} перед публикацией. Фото — авторы Викисклада, по их лицензиям."},
    True: {l: UI2[l]["small"] for l in ("en", "zh", "ru")},
}
ABOUT_AUTHOR = {
    "en": '<h2 id="author">Who writes Bang Sport Daily</h2>\n<p>Every story is published under the name of its editor, {author}, who reviews and approves it. Read more on the <a href="author.html">author page</a> and in our <a href="editorial.html">editorial policy</a>.</p>\n',
    "zh": '<h2 id="author">谁在写棒体育日报</h2>\n<p>每篇文章均以审核并批准它的主编 {author} 署名。详见<a href="author.html">作者页面</a>和<a href="editorial.html">编辑方针</a>。</p>\n',
    "ru": '<h2 id="author">Кто пишет Bang Sport Daily</h2>\n<p>Каждый материал публикуется под именем редактора — {author}, который его проверяет и одобряет. Подробнее на <a href="author.html">странице автора</a> и в <a href="editorial.html">редакционной политике</a>.</p>\n',
}


def _legal_page(cfg, lang, key, store, **extra):
    from . import legal
    title, body = store[lang]
    ai_name = "Google Gemini" if cfg["ai"].get("provider", "gemini") == "gemini" else "Anthropic Claude"
    host = "GitHub Pages (GitHub, Inc.)" if not cfg["site"].get("custom_domain") else "our hosting provider"
    text = body.format(author=E(cfg["site"]["author"]), updated=legal.UPDATED, year=datetime.now().year,
                       ai_name=ai_name, host=host, **extra)
    html_body = f'<div class="wrap"><article class="story narrow"><h1>{E(title)}</h1><div class="prose about">{text}</div></article></div>'
    return _page(cfg, lang, f"{title} — {_site_name(cfg, lang)}", meta_desc(key, lang, title), html_body,
                 {l: f"{l}/{key}.html" for l in LANGS}, f"{lang}/{key}.html")


AUTHOR_PAGE = {   # editor, 27 Nov 2026: a clear "who is behind this site and how it works" page (Google trust signal)
    "en": {"role": "Founder and editor, Phnom Penh", "how": "How every story is made",
           "steps": ["Facts come from at least two independent outlets, credited with links under each story. Betting and tipster sites are never used.",
                     "The text is written in our own words with AI assistance, then checked automatically for copied sentences, filler, sources and photos.",
                     "{author} reads, corrects and approves every story before it is published. Nothing goes online without his OK.",
                     "Photos come from Wikimedia Commons with a free licence and a credit, or are our own graphics. Clubs' official videos are shown as click-to-load embeds.",
                     "Mistakes are corrected and noted at the end of the story."],
           "cover": "What we cover", "cover_text": "World sport in English, Chinese and Russian, with a special focus on Cambodia and Southeast Asia: Cambodian clubs in Asia, the Cambodian Premier League, Kun Khmer and the region's athletes.",
           "count": "{n} stories published", "follow": "Contact and follow", "stories": "Stories by {author}"},
    "zh": {"role": "创办人兼主编 · 金边", "how": "每篇文章如何产生",
           "steps": ["事实至少来自两家独立媒体，并在文末注明来源和链接；从不使用博彩或竞猜网站。",
                     "文章在 AI 协助下用我们自己的语言撰写，随后自动检查是否抄袭、空话、来源和图片。",
                     "每篇文章发布前都由 {author} 阅读、修改并批准，未经他同意不会上线。",
                     "图片来自维基共享资源（自由授权并署名），或为本站自制图表；俱乐部官方视频以点击加载的方式嵌入。",
                     "如有错误，我们会更正并在文末注明。"],
           "cover": "报道范围", "cover_text": "以英文、中文和俄文报道世界体育，并特别关注柬埔寨和东南亚：亚洲赛场上的柬埔寨俱乐部、柬埔寨足球超级联赛、高棉拳以及本地区的运动员。",
           "count": "已发布 {n} 篇文章", "follow": "联系与关注", "stories": "{author} 的文章"},
    "ru": {"role": "Основатель и редактор, Пномпень", "how": "Как готовится каждый материал",
           "steps": ["Факты берутся минимум из двух независимых изданий; они указаны со ссылками под каждым материалом. Букмекерские и прогнозные сайты не используются никогда.",
                     "Текст пишется своими словами с помощью ИИ, затем автоматически проверяется на заимствования, «воду», источники и фото.",
                     "{author} читает, правит и одобряет каждый материал перед публикацией. Без его согласия ничего не выходит.",
                     "Фото — с Викисклада под свободной лицензией и с указанием автора, или наша собственная графика. Официальные видео клубов встраиваются и загружаются по клику.",
                     "Ошибки исправляются, а исправление отмечается в конце материала."],
           "cover": "О чём мы пишем", "cover_text": "Мировой спорт на английском, китайском и русском с особым вниманием к Камбодже и Юго-Восточной Азии: камбоджийские клубы в Азии, Премьер-лига Камбоджи, кун-кхмер и спортсмены региона.",
           "count": "Опубликовано материалов: {n}", "follow": "Связь и подписка", "stories": "Материалы автора {author}"},
}


def _author_page(cfg, lang, items):
    name = cfg["site"]["author"]
    site = cfg["site"]
    T = AUTHOR_PAGE[lang]
    bio = site.get(f"author_bio_{lang}") or site.get("author_bio_en", "")
    extra = site.get(f"author_more_{lang}") or ""                  # optional: more lines from the editor
    grid = "".join(_card(cfg, a, lang) for a in items[:30])
    steps = "".join(f"<li>{E(x.format(author=name))}</li>" for x in T["steps"])
    links = [(f"mailto:{site['contact_email']}", site["contact_email"])] if site.get("contact_email") else []
    if site.get("facebook_url"):
        links.append((site["facebook_url"], "Facebook"))
    tg = site.get(f"telegram_{lang}") or site.get("telegram_en")
    if tg:
        links.append((f"https://t.me/{tg}", "Telegram"))
    if site.get("whatsapp_url"):
        links.append((site["whatsapp_url"], "WhatsApp"))
    follow = " · ".join(f'<a href="{E(u)}" rel="noopener">{E(t)}</a>' for u, t in links)
    body = (f'<div class="wrap sechero"><h1>{E(name)}</h1><p class="role">{E(T["role"])}</p>'
            f'<p><span class="mono">{E(initials(name))}</span>{E(bio)}</p>'
            + (f'<p>{E(extra)}</p>' if extra else "")
            + f'<p class="pen">{E(T["count"].format(n=len(items)))}</p></div>'
            f'<div class="wrap"><article class="story narrow"><div class="prose about">'
            f'<h2>{E(T["how"])}</h2><ol>{steps}</ol>'
            f'<p><a href="editorial.html">{LEGAL_T["editorial"][lang]}</a> · <a href="contact.html">{LEGAL_T["contact"][lang]}</a></p>'
            f'<h2>{E(T["cover"])}</h2><p>{E(T["cover_text"])}</p>'
            + (f'<h2>{E(T["follow"])}</h2><p>{follow}</p>' if follow else "")
            + f'</div></article></div>'
            f'<div class="wrap"><h2 class="sech"><span>{E(T["stories"].format(author=name))}</span></h2><div class="grid g3">{grid}</div></div>')
    same = [u for u, t in links if u.startswith("http")]
    ld = json.dumps({"@context": "https://schema.org", "@type": "ProfilePage",
                     "mainEntity": {"@type": "Person", "name": name, "description": bio, "jobTitle": "Founder and editor",
                                    "homeLocation": {"@type": "Place", "name": "Phnom Penh, Cambodia"},
                                    "worksFor": {"@type": "NewsMediaOrganization", "name": site["name"], "url": _base(cfg) or None},
                                    "sameAs": same}}, ensure_ascii=False)
    return _page(cfg, lang, f"{name} — {_site_name(cfg, lang)}", bio, body, {l: f"{l}/author.html" for l in LANGS},
                 f"{lang}/author.html", f'<script type="application/ld+json">{ld}</script>')


def _rss(cfg, lang, items):
    """RSS 2.0 feed per language: full text, cover image (media:content, at least 1200 px wide) with credit, author
    and section. Flipboard asks for full feeds with images and at least 30 items (editor, 28 Nov 2026)."""
    base = _base(cfg) or "."
    out = []
    for a in items[:40]:
        L = a[lang]
        url = f"{base}/{lang}/{a['slug']}"
        imgs = [i for i in a.get("images") or [] if i.get("url")]
        media = ""
        if imgs:
            im = imgs[0]
            credit = " · ".join(x for x in [im.get("artist", ""), im.get("license", "")] if x) or _site_name(cfg, lang)
            media = (f'<media:content url="{E(_own_img(cfg, im))}" medium="image" width="{int(im.get("width") or 1200)}"'
                     + (f' height="{int(im["height"])}"' if im.get("height") else "")
                     + f'><media:credit>{E(credit)}</media:credit></media:content>')
        body = md_to_html(L.get("body_markdown", ""))
        body = re.sub(r"\[\[(embed|img):[^\]]*\]\]", "", body)          # our placement markers, not for feeds
        note = f'<p><em>{E(UI[lang]["ai"].format(author=byline_name(cfg, a, lang)))}</em></p>'
        out.append(
            f"<item><title>{E(L['headline'])}</title><link>{url}</link><guid isPermaLink=\"true\">{url}</guid>"
            f"<description>{E(_feed_excerpt(L))}</description>"
            f"<content:encoded><![CDATA[{body.replace(']]>', ']]&gt;')}{note}<p><a href=\"{url}\">{E(_site_name(cfg, lang))}</a></p>]]></content:encoded>"
            f"<dc:creator>{E(byline_name(cfg, a, lang))}</dc:creator><category>{E(section_name(cfg, sport_key(cfg, a), lang))}</category>"
            f"<pubDate>{format_datetime(datetime.fromisoformat(a.get('published_at') or a['created']))}</pubDate>{media}</item>")
    return ('<?xml version="1.0" encoding="UTF-8"?><rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/" '
            'xmlns:content="http://purl.org/rss/1.0/modules/content/" xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:atom="http://www.w3.org/2005/Atom"><channel>'
            f"<title>{E(_site_name(cfg, lang))}</title><link>{base}/{lang}/</link>"
            f'<atom:link href="{base}/{lang}/feed.xml" rel="self" type="application/rss+xml"/>'
            f"<description>{E(_tagline(cfg, lang))}</description><language>{HTML_LANG[lang]}</language>"
            f"<image><url>{base}/icon-512.png</url><title>{E(_site_name(cfg, lang))}</title><link>{base}/{lang}/</link></image>"
            f"{''.join(out)}</channel></rss>")


# Absolute links (/en/, not en/): Cloudflare Pages used to serve this page for unknown addresses, and relative
# links then built endless /en/en/en/... duplicates (21 Nov 2026). 404.html now stops that too.
ROOT_INDEX = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{name}</title><meta name="description" content="{desc}"><link rel="canonical" href="{base}/en/"><link rel="icon" href="/favicon.ico" sizes="32x32"><link rel="icon" href="/favicon.svg" type="image/svg+xml"><link rel="apple-touch-icon" href="/apple-touch-icon.png"><link rel="stylesheet" href="/style.css?v={ver}"></head><body class="pick">
<main class="wrap"><h1 class="brand big"><b>BANG</b><span>SPORT</span><i>DAILY</i></h1>
<div class="choose"><a href="/en/">English</a><a href="/zh/">中文</a><a href="/ru/">Русский</a></div></main>
<script>try{{var l=(navigator.language||'en').slice(0,2);var m={{zh:'zh',ru:'ru',uk:'ru',be:'ru',kk:'ru'}}[l]||'en';
if(!sessionStorage.getItem('picked')){{sessionStorage.setItem('picked','1');location.replace('/'+m+'/')}}}}catch(e){{}}</script></body></html>"""

# A real "not found" page: with it, Cloudflare Pages answers unknown addresses with status 404 (not the homepage
# with status 200, which Google reports as soft-404 / duplicate pages).
NOT_FOUND = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Page not found · {name}</title><meta name="robots" content="noindex"><link rel="icon" href="/favicon.ico" sizes="32x32">
<link rel="stylesheet" href="/style.css?v={ver}"></head><body class="pick">
<main class="wrap"><h1 class="brand big"><b>BANG</b><span>SPORT</span><i>DAILY</i></h1>
<p>Page not found · 找不到该页面 · Страница не найдена</p>
<div class="choose"><a href="/en/">English</a><a href="/zh/">中文</a><a href="/ru/">Русский</a></div></main></body></html>"""


def _redirect_page(slug: str) -> str:
    t = E(slug)
    return (f'<!doctype html><html><head><meta charset="utf-8"><title>Moved</title>'
            f'<link rel="canonical" href="{t}.html"><meta name="robots" content="noindex">'
            f'<meta http-equiv="refresh" content="0; url={t}.html"></head>'
            f'<body><p>This story has moved: <a href="{t}.html">continue reading</a>.</p></body></html>')


def build_site(cfg: dict) -> None:
    if not cfg["publish"].get("website", True):
        return
    for l in LANGS:
        shutil.rmtree(DOCS / l, ignore_errors=True)
    DOCS.mkdir(parents=True, exist_ok=True)
    shutil.copy(TEMPLATE_DIR / "site.css", DOCS / "style.css")
    shutil.copytree(TEMPLATE_DIR / "fonts", DOCS / "fonts", dirs_exist_ok=True)
    for icon in (TEMPLATE_DIR / "brand").glob("*"):                 # tab icon (favicon) and phone home-screen icons
        shutil.copy(icon, DOCS / icon.name)
    from .common import ROOT
    if (ROOT / "photos").is_dir():          # your own photos (see photos.yaml)
        shutil.copytree(ROOT / "photos", DOCS / "photos", dirs_exist_ok=True)
    (DOCS / ".nojekyll").write_text("")
    dom = (cfg["site"].get("custom_domain") or "").strip()
    if dom:
        (DOCS / "CNAME").write_text(dom + "\n")
    else:
        (DOCS / "CNAME").unlink(missing_ok=True)
    ads = (cfg["site"].get("adsense_client") or "").strip()
    if ads:
        (DOCS / "ads.txt").write_text(f"google.com, {ads.replace('ca-', '')}, DIRECT, f08c47fec0942fa0\n")
    else:
        (DOCS / "ads.txt").unlink(missing_ok=True)
    all_articles = load_articles()
    cfg["_noindex_slugs"] = {a["slug"] for a in all_articles if a.get("slug") and article_noindex(cfg, a)}
    log.info("Stories kept out of Google: %d", len(cfg["_noindex_slugs"]))
    try:
        from .indexnow import run as indexnow
        indexnow(cfg, all_articles)                 # tell Bing about stories published in an earlier run
    except Exception as e:  # noqa: BLE001
        log.warning("IndexNow step skipped: %s", str(e)[:200])
    from .common import DATA, read_json
    wire = read_json(DATA / "wire.json", {})
    pub = [a for a in all_articles if a["status"] == "published"]
    try:                                            # our own copy of each photo (works where Wikimedia is blocked)
        from .images import local_copies
        local_copies(pub)
    except Exception as e:  # noqa: BLE001
        log.warning("Photo copies skipped: %s", str(e)[:200])
    pub.sort(key=lambda a: a.get("published_at") or a["created"], reverse=True)
    from .talking import load as tp_load
    _TP.update(data=tp_load(), articles=all_articles)
    urls = []
    lastmod: dict[str, str] = {}                    # 29 Dec 2026: <lastmod> helps Google recrawl updated stories
    for lang in LANGS:
        d = DOCS / lang
        d.mkdir(parents=True, exist_ok=True)
        items = [a for a in pub if a.get(lang) and not stale(a, lang)]
        for a in items:
            rel = related_stories(cfg, a, items, 6)
            latest = [r for r in items if r is not a][:5]
            (d / f"{a['slug']}.html").write_text(_article_page(cfg, a, lang, rel, latest, wire), encoding="utf-8")
            urls.append(f"{lang}/{a['slug']}.html")
            lastmod[f"{lang}/{a['slug']}.html"] = max(a.get("updated_at") or "", a.get("published_at") or a["created"])[:10]
            for o in a.get("old_slugs") or []:          # renamed story: old links (Telegram, shares) still work
                if o != a["slug"]:
                    (d / f"{o}.html").write_text(_redirect_page(a["slug"]), encoding="utf-8")
        (d / "index.html").write_text(_home_page(cfg, lang, items[:60], wire), encoding="utf-8")
        for k in NAV_ORDER:
            if k in (cfg.get("columnists") or {}):
                sec_items = [a for a in items if sport_key(cfg, a) == k]
                (d / section_file(k)).write_text(_section_page(cfg, lang, k, sec_items[:60], wire), encoding="utf-8")
                if sec_items:
                    urls.append(f"{lang}/{section_file(k)}")
        (d / "talking-points.html").write_text(_talking_page(cfg, lang, _TP["data"], all_articles), encoding="utf-8")
        (d / "feed.xml").write_text(_rss(cfg, lang, items), encoding="utf-8")
        (d / "about.html").write_text(_about_page(cfg, lang), encoding="utf-8")
        urls.append(f"{lang}/about.html")
        from . import legal
        email = (cfg["site"].get("contact_email") or "").strip()
        how = (f'<a href="mailto:{E(email)}">{E(email)}</a>' if email else
               (f'<a href="https://t.me/{E(cfg["site"]["telegram_" + lang])}">Telegram</a>' if cfg["site"].get("telegram_" + lang)
                else legal.NO_CONTACT[lang]))
        for key, store, extra in (("editorial", legal.EDITORIAL, {}), ("privacy", legal.PRIVACY, {}),
                                  ("terms", legal.TERMS, {}), ("contact", legal.CONTACT, {"how": how})):
            (d / f"{key}.html").write_text(_legal_page(cfg, lang, key, store, **extra), encoding="utf-8")
            urls.append(f"{lang}/{key}.html")
        if byline_mode(cfg) != "pen_names":
            (d / "author.html").write_text(_author_page(cfg, lang, items), encoding="utf-8")
            urls.append(f"{lang}/author.html")
        urls.append(f"{lang}/index.html")
    (DOCS / "index.html").write_text(ROOT_INDEX.format(name=E(cfg["site"]["name"]), ver=_css_ver(), desc=E(META_DESC["home"]),
                                                       base=E(_base(cfg))), encoding="utf-8")
    (DOCS / "404.html").write_text(NOT_FOUND.format(name=E(cfg["site"]["name"]), ver=_css_ver()), encoding="utf-8")
    base = _base(cfg)
    if base:
        (DOCS / "sitemap.xml").write_text('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                                          + "".join(f"<url><loc>{base}/{pretty_path(u)}</loc>"
                                                            + (f"<lastmod>{lastmod[u]}</lastmod>" if lastmod.get(u) else "")
                                                            + "</url>" for u in urls
                                                    if not _seo_noindex(cfg, u)) + "</urlset>", encoding="utf-8")
        (DOCS / "news-sitemap.xml").write_text(_news_sitemap(cfg, pub, base), encoding="utf-8")
        (DOCS / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {base}/sitemap.xml\n"
                                         f"Sitemap: {base}/news-sitemap.xml\n")
        try:                                      # editor, 2 Dec 2026: alert on big sitemap changes
            from .sitemapwatch import check as sitemap_check
            sitemap_check()
        except Exception as e:  # noqa: BLE001
            log.warning("Sitemap watch skipped: %s", str(e)[:200])
    # Review page with drafts — OFF by default because a GitHub Pages site is public.
    if cfg["publish"].get("drafts_on_site", False):
        shutil.copy(TEMPLATE_DIR / "dashboard.html", DOCS / "review.html")
        repo = os.environ.get("GITHUB_REPOSITORY", "")
        write_json(DOCS / "articles.json", {"site": cfg["site"], "repo": repo,
                                            "publish_workflow": f"https://github.com/{repo}/actions/workflows/publish.yml" if repo else "",
                                            "articles": all_articles[:300]})
    else:
        for f in ("review.html", "articles.json"):
            (DOCS / f).unlink(missing_ok=True)
    _clean_links()
    from .photocheck import write_review
    write_review(cfg, all_articles)                 # data/photo-review.md: every photo of drafts + recent stories
    log.info("Website built: %d published stories, %d pages", len(pub), len(urls))


NEWS_LANG = {"en": "en", "zh": "zh-cn", "ru": "ru"}


def _news_sitemap(cfg, pub: list[dict], base: str, hours: int = 48) -> str:
    """Google News sitemap: news stories published in the last 48 hours, in every language they exist in."""
    from datetime import timedelta, timezone
    now = datetime.now(timezone.utc)
    rows = []
    for a in pub:
        if a.get("type", "news") != "news":
            continue
        try:
            when = datetime.fromisoformat(a.get("published_at") or a["created"])
        except (ValueError, KeyError):
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        if now - when > timedelta(hours=hours):
            continue
        for lang in LANGS:
            if not a.get(lang) or stale(a, lang) or _seo_noindex(cfg, f"{lang}/{a['slug']}.html"):
                continue
            rows.append(f"<url><loc>{base}/{lang}/{a['slug']}</loc><news:news><news:publication>"
                        f"<news:name>{E(_site_name(cfg, lang))}</news:name><news:language>{NEWS_LANG[lang]}</news:language>"
                        f"</news:publication><news:publication_date>{when.isoformat(timespec='seconds')}</news:publication_date>"
                        f"<news:title>{E(a[lang]['headline'])}</news:title></news:news></url>")
    return ('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
            'xmlns:news="http://www.google.com/schemas/sitemap-news/0.9">' + "".join(rows[:1000]) + "</urlset>")


_LOCAL_HTML = re.compile(r'(href|url)=("?)(?![a-z]+:|#|//)([^"\s>]*?)\.html(#[^"\s>]*)?(["\s>])')


def _clean_links() -> None:
    """Links between our own pages use the clean addresses Cloudflare serves ('story', not 'story.html'),
    so a reader's click does not go through a redirect first."""
    def fix(m):
        path = m.group(3)
        if path == "index" or path.endswith("/index"):
            path = path[: -len("index")] or "./"
        return f"{m.group(1)}={m.group(2)}{path}{m.group(4) or ''}{m.group(5)}"
    for f in [DOCS / "index.html"] + [p for l in LANGS for p in (DOCS / l).glob("*.html")]:
        if f.exists():
            t = f.read_text(encoding="utf-8")
            n = _LOCAL_HTML.sub(fix, t)
            # the first photo on a page is what readers see first: load it at once, with high priority
            n = re.sub(r'(<img class="(?:heroimg|ph)"[^>]*?) loading="lazy"', r'\1 loading="eager" fetchpriority="high"', n, count=1)
            if n != t:
                f.write_text(n, encoding="utf-8")
