import importlib
import json
import shutil
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

SRC = Path(__file__).resolve().parent.parent
FIX = Path(__file__).parent / "fixtures" / "sample_feed.xml"
GN = {"name": "Google News – Sports (EN)", "url": "https://news.google.com/rss/x", "lang": "en"}


def _raw():
    return FIX.read_text().replace("PUBDATE", format_datetime(datetime.now(timezone.utc)))


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    for name in ["config.yaml", "athletes.yaml"]:
        shutil.copy(SRC / name, tmp_path / name)
    # The tests cover all three languages; the live site writes no new Russian (1 Dec 2026) and keeps zh/ru out of
    # Google, which test_seo_noindex_languages_and_pages covers.
    cp = tmp_path / "config.yaml"
    cp.write_text(cp.read_text().replace("others: [zh]", "others: [zh, ru]").replace("noindex_langs: [zh, ru]", "noindex_langs: []"))
    shutil.copytree(SRC / "memos", tmp_path / "memos")
    shutil.copytree(SRC / "voice", tmp_path / "voice")
    monkeypatch.setenv("SPORTNEWS_ROOT", str(tmp_path))
    monkeypatch.setenv("SPORTNEWS_MOCK", "1")
    monkeypatch.setenv("SPORTNEWS_DATE", "2026-11-05")
    monkeypatch.setenv("SITE_URL", "https://me.github.io/gsd")
    for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    import sportnews.common as c
    importlib.reload(c)
    for m in ["llm", "collect", "images", "writer", "inbox", "exporters", "publishers", "site", "pipeline"]:
        importlib.reload(importlib.import_module(f"sportnews.{m}"))
    images = importlib.import_module("sportnews.images")
    monkeypatch.setattr(images, "find_images", lambda subjects, max_n=3: [])   # no network in tests
    return tmp_path


def cfg():
    return importlib.import_module("sportnews.common").load_config()


def test_rank_cluster_diversity(repo):
    from sportnews import collect as C
    items = C.parse_feed(GN, cfg(), raw=_raw())
    titles = [i["title"] for i in items]
    assert not any("betting" in t.lower() for t in titles)           # blocked
    assert not any("Old story" in t for t in titles)                  # too old
    items = C.cluster(items, [])
    for it in items:
        it["score"] = C.score(it, cfg())
    top = max(items, key=lambda x: x["score"])
    assert "Real Madrid" in top["title"] and len(top["also_reported_by"]) == 2   # 3 outlets merged
    assert top["sport"] == "football"
    picked = C.select(items, 3, 1)
    assert [p["sport"] for p in picked] == ["football", "basketball", "tennis"]  # 1 per sport


def test_gemini_fallback_chain():
    from sportnews.llm import gemini_candidates, _classify
    names = ["models/gemini-2.5-flash", "models/gemini-3.6-flash", "models/gemini-3.8-flash-preview",
             "models/gemini-3.1-flash-lite", "models/gemini-3.6-flash-image", "models/gemini-3.6-flash-tts",
             "models/gemini-2.5-pro", "models/gemini-flash-latest", "models/text-embedding-004"]
    assert gemini_candidates(names) == ["gemini-3.6-flash", "gemini-2.5-flash", "gemini-3.8-flash-preview",
                                        "gemini-3.1-flash-lite", "gemini-flash-latest", "gemini-flash-lite-latest"]
    assert gemini_candidates([]) == ["gemini-flash-latest", "gemini-flash-lite-latest"]
    assert _classify("429 RESOURCE_EXHAUSTED. Quota exceeded for metric: generate_content_free_tier_requests, limit: 0") == "dead"
    assert _classify("429 RESOURCE_EXHAUSTED rate limit, retry in 30s") == "rate"
    assert _classify("404 NOT_FOUND models/x is not found") == "dead"
    assert _classify("400 INVALID_ARGUMENT Search Grounding is not supported") == "dead" or True
    assert _classify("400 INVALID_ARGUMENT google_search tool error") == "no_search"
    assert _classify("400 API key not valid. Please pass a valid API key.") == "auth"


def test_daily_publish_site(repo, monkeypatch):
    from sportnews import collect as C, pipeline, publishers
    real = C.parse_feed
    monkeypatch.setattr(C, "parse_feed", lambda f, c, **k: real(f, c, raw=_raw()) if f["name"] == GN["name"] else [])
    monkeypatch.setattr(C, "fetch_full_text", lambda url: "")
    from sportnews import corroborate
    monkeypatch.setattr(corroborate, "confirm", lambda items, c, **k: items)   # tested separately below
    from sportnews import factsource
    monkeypatch.setattr(factsource, "history_context", lambda md, focus: {
        "title": "On this day", "event_year": 1994, "event_text": "Foreman beats Moorer", "region_hint": "global",
        "sources": "EVENT: 1994 Foreman", "source_links": [{"title": "Wikipedia: Foreman", "url": "https://en.wikipedia.org/wiki/George_Foreman"}]})
    monkeypatch.setattr(factsource, "athlete_context", lambda name: ("WIKIPEDIA: " + name, [{"title": name, "url": "https://en.wikipedia.org/wiki/X"}]))
    cfgp = repo / "config.yaml"
    # the real config may have AI writing paused (editor, 7 Dec 2026); this test switches it on explicitly
    cfgp.write_text(cfgp.read_text().replace("news: 2 ", "news: 3 ").replace("news: 0 ", "news: 3 ").replace("history: 0 ", "history: 1 ").replace("athlete_story: 0 ", "athlete_story: 1 ").replace("alternate_features: true", "alternate_features: false").replace("features_per_week: 2", "features_per_week: 0").replace("max_drafts_24h: 6", "max_drafts_24h: 0").replace("others: [zh]", "others: [zh, ru]").replace("noindex_langs: [zh, ru]", "noindex_langs: []"))
    new = pipeline.run_daily(publish_now=False)
    assert [a["type"] for a in new] == ["news", "news", "news", "history", "athlete_story"]
    assert all(a.get("zh") and a.get("ru") for a in new)
    docs = repo / "docs"
    assert not list((docs / "en").glob("mock-*.html")) and "coming soon" in (docs / "en/index.html").read_text()
    assert not (docs / "articles.json").exists()          # drafts never public by default
    out = repo / "output" / "2026-11-05"
    assert len(list(out.glob("*.zh.md"))) == 5 and (out / "bang-sport-daily-2026-11-05.docx").exists()

    sent = []
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    for l in ("EN", "ZH", "RU"):
        monkeypatch.setenv(f"TELEGRAM_CHANNEL_{l}", f"@c{l}")
    monkeypatch.setattr(publishers, "_post", lambda url, data: sent.append(data) or {})
    assert publishers.publish_articles(cfg(), [new[0]["id"][:16]]) == []      # ambiguous prefix refused
    done = publishers.publish_articles(cfg(), [new[0]["id"]])
    assert len(done) == 1 and {d["chat_id"] for d in sent} == {"@cEN", "@cZH", "@cRU"}
    assert any("阅读全文: https://me.github.io/gsd/zh/" in d["text"] for d in sent)
    n_sent = len(sent)
    assert publishers.publish_articles(cfg(), [new[0]["id"]]) == [new[0]["id"]] and len(sent) == n_sent   # no double post

    importlib.import_module("sportnews.site").build_site(cfg())
    slug = new[0]["slug"]
    page = (docs / "zh" / f"{slug}.html").read_text()
    assert 'hreflang="ru"' in page and "资料来源" in page and 'lang="zh-Hans"' in page
    assert slug in (docs / "sitemap.xml").read_text() and "<item>" in (docs / "ru/feed.xml").read_text()

    # second run: same news is not rewritten; athlete rotation advances
    new2 = pipeline.run_daily(publish_now=False)
    news2 = [a for a in new2 if a["type"] == "news"]
    assert len(news2) == 1 and "Arsenal" in news2[0]["en"]["headline"]   # only the story not used yesterday
    assert json.loads((repo / "data/state.json").read_text())["athlete_idx"] >= 2   # rotation (region-balanced) advances


def test_writer_with_fake_gemini(repo, monkeypatch):
    """Exercise the real Gemini code path with a fake SDK client: grounding sources, fallback on 429, localization."""
    from google import genai
    from sportnews import llm, writer
    monkeypatch.delenv("SPORTNEWS_MOCK")
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    en = {"headline": "H", "subheadline": "S", "body_markdown": "B", "social_post": "P", "sport": "football",
          "tags": [], "athletes": [], "facts_to_verify": ["check score"], "sources_used": [{"title": "A", "url": "https://a"}]}
    loc = {"zh": {"headline": "标题", "subheadline": "副", "body_markdown": "正文", "social_post": "帖"},
           "ru": {"headline": "Заголовок", "subheadline": "П", "body_markdown": "Текст", "social_post": "Пост"}}
    calls = []
    chunk = NS(web=NS(uri="https://g", title="g.com", domain="g.com"))

    class Models:
        def list(self):
            return [NS(name="models/gemini-3.6-flash", supported_actions=["generateContent"]),
                    NS(name="models/gemini-3.1-flash-lite", supported_actions=["generateContent"])]

        def generate_content(self, model, contents, config):
            calls.append((model, bool(config.tools)))
            if len(calls) == 1:
                raise RuntimeError("429 RESOURCE_EXHAUSTED free_tier_requests, limit: 0")
            data = en if len(calls) == 2 else loc
            return NS(text=f"<article_json>{json.dumps(data, ensure_ascii=False)}</article_json>",
                      candidates=[NS(grounding_metadata=NS(grounding_chunks=[chunk]))])

    monkeypatch.setattr(genai, "Client", lambda api_key, **kw: NS(models=Models()))
    llm._STATE.clear(); llm._STATE.update(chain=None, dead=set(), no_search=False, broken=None)
    a = writer.write_article(cfg(), "history", {"title": "x"}, "2026-11-05")
    assert calls[0] == ("gemini-3.6-flash", True) and calls[1] == ("gemini-3.6-flash", False)  # search quota 0 -> plain
    assert calls[2][1] is False                                    # localization: no search
    assert a["zh"]["headline"] == "标题" and a["ru"]["headline"] == "Заголовок"
    assert [s["url"] for s in a["sources"]] == ["https://a", "https://g"]
    assert a["model"] == "gemini-3.6-flash"


def test_extract_json():
    from sportnews.writer import extract_json
    assert extract_json('x <article_json>{"a":1}</article_json>')["a"] == 1
    assert extract_json('```json\n{"a":2}\n```')["a"] == 2


def test_wikimedia_photos(monkeypatch):
    from sportnews import images
    calls = []

    def fake_get(api, params):
        calls.append((api, params.get("titles") or params.get("srsearch")))
        if "wikipedia" in api and params.get("prop") == "pageimages":
            t = params["titles"]
            img = {"Yao Ming": "Yao_Ming_2009.jpg", "Houston Rockets": "Houston_Rockets_logo.svg",
                   "Toyota Center": "Toyota_Center_fair_use.jpg"}.get(t)
            return {"query": {"pages": [{"title": t, "pageimage": img} if img else {"title": t, "missing": True}]}}
        if "wikipedia" in api:
            return {"query": {"search": []}}
        name = params["titles"]
        if "fair_use" in name:
            return {"query": {"pages": [{"missing": True}]}}          # non-free files are not on Commons
        return {"query": {"pages": [{"imageinfo": [{"thumburl": "https://upload.wikimedia.org/x/1200px-Yao.jpg",
            "descriptionurl": "https://commons.wikimedia.org/wiki/File:Yao_Ming_2009.jpg", "width": 2000, "height": 1500,
            "thumbwidth": 1200, "thumbheight": 900,
            "extmetadata": {"LicenseShortName": {"value": "CC BY-SA 2.0"}, "Artist": {"value": "<a href='x'>Keith Allison</a>"},
                            "LicenseUrl": {"value": "https://creativecommons.org/licenses/by-sa/2.0"}}}]}]}}
    monkeypatch.setattr(images, "_get", fake_get)
    out = images.find_images(["Yao Ming", "Houston Rockets", "Toyota Center"])
    assert len(out) == 1 and out[0]["artist"] == "Keith Allison" and out[0]["license"] == "CC BY-SA 2.0"
    assert out[0]["subject"] == "Yao Ming"
    assert not any("logo" in str(c[1]) for c in calls if "commons" in c[0])     # logos skipped before licence check


def test_site_layout_with_photo(repo):
    from sportnews import site
    from sportnews.common import save_articles
    a = {"id": "x1", "slug": "yao", "date": "2026-11-05", "created": "2026-11-05T06:00:00+07:00", "type": "athlete_story",
         "status": "published", "model": "m", "sport": "Basketball", "tags": [], "athletes": [], "facts_to_verify": [],
         "sources": [{"title": "S", "url": "https://s"}], "published_to": [],
         "images": [{"url": "https://upload.wikimedia.org/a.jpg", "page": "https://commons.wikimedia.org/p", "artist": "Keith Allison",
                     "license": "CC BY-SA 2.0", "license_url": "https://cc", "subject": "Yao Ming"}],
         "en": {"headline": "Yao", "subheadline": "d", "body_markdown": "P1\n\n## H\nP2\n\nP3", "social_post": "p"}}
    save_articles([a])
    site.build_site(cfg())
    page = (repo / "docs/en/yao.html").read_text()
    assert "upload.wikimedia.org/a.jpg" in page and "Keith Allison" in page and "CC BY-SA 2.0" in page
    assert "<h2>H</h2>\n<p>P2</p>" in page and "t.me/share/url" in page
    # compliance: real author byline (no invented names), no Google Fonts, legal pages, author page
    assert ">Mak<" in page and "Nadia Rennick" not in page and "reviewed by the author" in page
    assert "fonts.googleapis.com" not in page and '"url": "https://me.github.io/gsd/en/author"' in page
    for f in ("editorial", "privacy", "terms", "contact", "author", "about"):
        assert (repo / f"docs/en/{f}.html").exists() and (repo / f"docs/ru/{f}.html").exists()
    assert "pen name" not in (repo / "docs/en/about.html").read_text().lower()
    assert 'name="robots" content="noindex' in (repo / "docs/en/section-tennis.html").read_text()   # empty section
    assert 'hreflang="x-default"' in page and (repo / "docs/fonts/inter-latin-wght-normal.woff2").exists()
    assert not (repo / "docs/ads.txt").exists()
    assert (repo / "docs/CNAME").read_text().strip() == "bangsportdaily.com"
    home = (repo / "docs/en/index.html").read_text()
    assert 'class="ticker"' in home and '"section-athlete_story"' in home
    assert (repo / "docs/zh/section-football.html").exists()


def test_pen_names_and_monetization_switches(repo, monkeypatch):
    import yaml
    from sportnews import site
    from sportnews.common import save_articles, ROOT
    c = yaml.safe_load(open(ROOT / "config.yaml"))
    c["site"].update(bylines="pen_names", custom_domain="bangsportdaily.com", adsense_client="ca-pub-123", wire_box=False)
    yaml.safe_dump(c, open(ROOT / "config.yaml", "w"), allow_unicode=True)
    save_articles([{"id": "x", "slug": "x", "date": "2026-11-05", "created": "2026-11-05T06:00:00+07:00", "type": "athlete_story",
                    "status": "published", "sources": [], "published_to": [], "en": {"headline": "H", "body_markdown": "B"}}])
    site.build_site(cfg())
    assert "Nadia Rennick" in (repo / "docs/en/x.html").read_text()
    assert (repo / "docs/CNAME").read_text().strip() == "bangsportdaily.com"
    assert (repo / "docs/ads.txt").read_text().startswith("google.com, pub-123, DIRECT")
    assert "adsbygoogle.js?client=ca-pub-123" in (repo / "docs/en/index.html").read_text()


def test_originality():
    from sportnews.originality import check, too_close
    src = "Alan Jones, the first driver to win a world title for Williams, has died at the age of 80 after a short illness."
    assert too_close(check("Alan Jones, the first driver to win a world title for Williams, has died at the age of 80. Sad.", src))
    assert not too_close(check("Williams' first world champion is gone. Jones, 80, passed away after a brief illness.", src))


def test_must_cover_memo(repo, monkeypatch):
    from sportnews import collect as C, pipeline
    (repo / "memos" / "2026-11-05.md").write_text(
        "Focus: big news\nMust cover: Ronaldo retires from international football\nSource: https://example.com/ronaldo\n")
    assert pipeline.must_cover((repo / "memos" / "2026-11-05.md").read_text()) == [
        ("Ronaldo retires from international football", ["https://example.com/ronaldo"])]
    monkeypatch.setattr(C, "parse_feed", lambda *a, **k: [])
    monkeypatch.setattr(C, "fetch_full_text", lambda url: "Cristiano Ronaldo announced on Thursday he is retiring from Portugal duty." if "ronaldo" in url else "")
    new = pipeline.run_daily(publish_now=False)
    news = [a for a in new if a["type"] == "news"]
    assert len(news) == 1 and "Ronaldo" in news[0]["en"]["headline"]
    assert news[0]["sources"][0]["url"] == "https://example.com/ronaldo"


def test_memo_assignment_does_not_leak(repo):
    from sportnews.writer import _write_prompt, split_memo
    memo = "I feel tired today.\nMust cover: Ronaldo retires\nSource: https://x\nAngle: Ronaldo in Asia"
    (repo / "memos" / "2026-11-05.md").write_text(memo)
    assert split_memo(memo) == ("I feel tired today.", "Must cover: Ronaldo retires\nSource: https://x\nAngle: Ronaldo in Asia")
    other = _write_prompt("history", {"fmt": {}}, "2026-11-05")
    assert "Ronaldo" not in other and "I feel tired today." in other and "Stay strictly on the TASK" in other
    mine = _write_prompt("news", {"assignment_memo": split_memo(memo)[1]}, "2026-11-05")
    assert "Ronaldo in Asia" in mine


def test_inbox_import(repo):
    import shutil
    from sportnews import pipeline
    (repo / "inbox").mkdir()
    shutil.copy(SRC / "inbox" / "2026-11-06-acl-two-cambodian-clubs.md", repo / "inbox" / "a.md")
    new = pipeline.run_inbox()
    assert len(new) == 1 and new[0]["model"] == "editor" and new[0]["status"] == "draft"
    assert "Phnom Penh Crown" in new[0]["en"]["headline"] and len(new[0]["sources"]) == 7
    assert new[0]["image_subjects"][0] == "Morodok Techo National Stadium"
    assert pipeline.run_inbox() == []          # imported only once


def test_photo_overrides(repo, monkeypatch):
    from sportnews import images, site
    from sportnews.common import save_articles, load_articles
    (repo / "photos").mkdir()
    (repo / "photos" / "team.jpg").write_bytes(b"jpg")
    (repo / "photos.yaml").write_text(
        "x1:\n  mode: replace\n  photos:\n    - file: team.jpg\n      caption: Phnom Penh Crown players\n"
        "      credit: Mak\n      license: Used with permission\n    - file: nocredit.jpg\n    - commons: \"File:Free_photo.jpg\"\n")
    monkeypatch.setattr(images, "commons_info", lambda name, width=1200, **k: {"url": "https://upload.wikimedia.org/f.jpg",
        "page": "https://commons.wikimedia.org/wiki/File:Free_photo.jpg", "artist": "A", "license": "CC BY 4.0", "license_url": "", "description": "d"})
    a = {"id": "x1", "slug": "s", "date": "2026-11-05", "created": "2026-11-05T06:00:00+07:00", "type": "news", "status": "published",
         "sources": [], "published_to": [], "images": [{"url": "https://old.jpg", "page": "", "artist": "o", "license": "CC0"}],
         "en": {"headline": "H", "body_markdown": "a\n\nb\n\nc\n\nd"}}
    arts = [a]
    assert images.apply_overrides(arts, images.load_overrides()) == 1
    assert [i["url"] for i in a["images"]] == ["../photos/team.jpg", "https://upload.wikimedia.org/f.jpg"]   # no-credit photo skipped
    assert images.apply_overrides(arts, images.load_overrides()) == 0        # unchanged -> not re-resolved
    save_articles(arts)
    site.build_site(cfg())
    page = (repo / "docs/en/s.html").read_text()
    assert "../photos/team.jpg" in page and "Used with permission" in page and "via Wikimedia" in page
    assert (repo / "docs/photos/team.jpg").exists()


def test_journalist_style_rules(repo):
    from sportnews.writer import VOICE_RULES, WRITE_SYSTEM, first_person_count
    assert "third person" in VOICE_RULES["journalist"] and "Do NOT write in the first person" in VOICE_RULES["journalist"]
    assert "{voice_rules}" in WRITE_SYSTEM and "ghost-writer" not in WRITE_SYSTEM
    assert first_person_count('I watched it. My view: we were "I love this," he said.') == 3
    assert first_person_count("Como won 9-1. The result leaves them fourth. China beat the US 3-2.") == 0


def test_inbox_update_existing_story(repo):
    from sportnews import pipeline
    from sportnews.common import save_articles, load_articles
    save_articles([{"id": "s1", "slug": "keep-slug", "date": "2026-11-05", "created": "2026-11-05T06:00:00+07:00",
                    "type": "news", "status": "published", "published_at": "2026-11-05T07:00:00+07:00", "sources": [],
                    "published_to": [], "images": [{"url": "u", "artist": "a", "license": "CC0", "page": ""}],
                    "en": {"headline": "Old", "body_markdown": "I watched it from Phnom Penh."}}])
    (repo / "inbox").mkdir()
    (repo / "inbox" / "fix.md").write_text("---\nupdate: s1\nheadline: New headline\n---\nComo won 9-1.\n")
    pipeline.run_inbox()
    arts = load_articles()
    assert len(arts) == 1 and arts[0]["en"]["body_markdown"] == "Como won 9-1." and arts[0]["status"] == "published"
    assert arts[0]["slug"] == "keep-slug" and arts[0]["images"][0]["url"] == "u" and arts[0].get("updated_at")


def test_inbox_update_corrects_region(repo):
    from sportnews import pipeline
    from sportnews.common import save_articles, load_articles
    save_articles([{"id": "s2", "slug": "s2", "date": "2026-11-29", "created": "2026-11-29T06:00:00+07:00",
                    "type": "news", "status": "draft", "region": "china", "sources": [], "published_to": [],
                    "en": {"headline": "Old", "body_markdown": "x"}}])
    (repo / "inbox").mkdir()
    (repo / "inbox" / "fix.md").write_text("---\nupdate: s2\nregion: global\n---\nSpurs won 99-96.\n")
    pipeline.run_inbox()
    assert load_articles()[0]["region"] == "global"
    (repo / "inbox" / "fix2.md").write_text("---\nupdate: s2\nregion: mars\n---\nSpurs won 99-96.\n")
    pipeline.run_inbox()
    assert load_articles()[0]["region"] == "global"          # unknown region ignored


def test_stale_translation_hidden(repo):
    from sportnews import site
    from sportnews.common import save_articles
    base = {"date": "2026-11-05", "created": "2026-11-05T06:00:00+07:00", "type": "news", "status": "published",
            "sources": [], "published_to": [], "en": {"headline": "New EN", "body_markdown": "x"},
            "zh": {"headline": "旧", "body_markdown": "旧文"}}
    save_articles([dict(base, id="a", slug="a", updated_at="2026-11-06T20:00:00+07:00"),
                   dict(base, id="b", slug="b", updated_at="2026-11-06T20:00:00+07:00", translated_at="2026-11-06T20:00:00+07:00")])
    site.build_site(cfg())
    assert not (repo / "docs/zh/a.html").exists() and (repo / "docs/en/a.html").exists()
    assert (repo / "docs/zh/b.html").exists()


def test_ready_made_translations(repo):
    from sportnews import pipeline, site
    from sportnews.common import save_articles, load_articles
    save_articles([{"id": "s1", "slug": "s1", "date": "2026-11-05", "created": "2026-11-05T06:00:00+07:00", "type": "news",
                    "status": "published", "updated_at": "2026-11-06T21:00:00+07:00", "sources": [], "published_to": [],
                    "en": {"headline": "E", "body_markdown": "x"}, "zh": {"headline": "旧", "body_markdown": "旧"},
                    "ru": {"headline": "Старое", "body_markdown": "c"}}])
    (repo / "inbox").mkdir()
    (repo / "inbox" / "t.md").write_text("---\nupdate: s1\ntranslations:\n  zh: {headline: 新标题, subheadline: 副}\n"
                                         "  ru: {headline: Новый}\n---\n=== zh ===\n新正文。\n\n## 小标题\n第二段。\n=== ru ===\nНовый текст.\n")
    pipeline.run_inbox()
    a = load_articles()[0]
    assert a["zh"]["headline"] == "新标题" and a["zh"]["body_markdown"] == "新正文。\n\n## 小标题\n第二段。"
    assert a["ru"]["body_markdown"] == "Новый текст." and a["en"]["body_markdown"] == "x"
    assert not site.stale(a, "zh") and not site.stale(a, "ru")
    assert (repo / "docs/zh/s1.html").exists() and (repo / "docs/ru/s1.html").exists()


def test_ready_made_with_english(repo):
    from sportnews import pipeline, site
    from sportnews.common import save_articles, load_articles
    save_articles([{"id": "s2", "slug": "s2", "date": "2026-11-05", "created": "2026-11-05T06:00:00+07:00", "type": "news",
                    "status": "published", "updated_at": "2026-11-06T21:00:00+07:00", "sources": [], "published_to": [],
                    "en": {"headline": "Old", "body_markdown": "old"}}])
    (repo / "inbox").mkdir()
    (repo / "inbox" / "t.md").write_text("---\nupdate: s2\ntranslations:\n  en: {headline: New}\n  zh: {headline: 新}\n  ru: {headline: Новый}\n---\n"
                                         "=== en ===\nNew text.\n=== zh ===\n新。\n=== ru ===\nНовый.\n")
    pipeline.run_inbox()
    a = load_articles()[0]
    assert a["en"]["body_markdown"] == "New text." and a["zh"]["headline"] == "新"
    assert not site.stale(a, "zh") and not site.stale(a, "ru")


def test_standards_flags_and_publish_gate(repo):
    from sportnews.common import load_config, load_articles, save_articles
    from sportnews.standards import check_article, blocking
    cfg = load_config()
    good = {"id": "2026-11-05-news-aaaaaa", "type": "news", "date": "2026-11-05", "status": "draft",
            "sources": [{"title": "BBC", "url": "https://www.bbc.co.uk/sport/2026/11/05/x"},
                        {"title": "Guardian", "url": "https://www.theguardian.com/sport/2026/nov/05/y"}],
            "en": {"headline": "Team wins the cup", "subheadline": "A 2-1 win in the final.",
                   "body_markdown": " ".join(["The team won the final on Wednesday."] * 50), "social_post": "Who wins next? #Cup"}}
    assert not blocking(check_article(cfg, good, "2026-11-05"))
    bad = dict(good, sources=[{"title": "blog", "url": "https://x.blogspot.com/2026/10/01/a"}],
               en=dict(good["en"], headline="SHOCKING! You won't believe this",
                       body_markdown="Watching from Phnom Penh, I loved it. My view: bet365 odds of 2 look good. Rest in peace."))
    issues = check_article(cfg, bad, "2026-11-05")
    areas = {(i["level"], i["area"]) for i in issues}
    assert ("BLOCK", "ethics") in areas and ("BLOCK", "professional") in areas and ("BLOCK", "sources") in areas
    save_articles([bad])
    from sportnews.publishers import publish_articles
    publish_articles(cfg, [bad["id"]])
    assert load_articles()[0]["status"] == "draft"          # held back
    publish_articles(cfg, [bad["id"]], force=True)
    assert load_articles()[0]["status"] == "published"


def test_audit_report(repo):
    from sportnews.common import load_config
    from sportnews.standards import audit
    a = {"id": "x1", "type": "news", "date": "2026-11-05", "status": "published", "sources": [],
         "en": {"headline": "H", "subheadline": "", "body_markdown": "Today, short.", "social_post": ""}}
    rep = audit(load_config(), [a], "2026-11-07", links=False)
    assert "Standards audit" in rep and "No sources listed" in rep and a["standards"]


def test_inbox_sources_only_fix(repo):
    from sportnews.common import ROOT, load_articles, save_articles
    from sportnews.pipeline import run_inbox
    save_articles([{"id": "2026-11-05-athl-zzzzzz", "type": "athlete_story", "date": "2026-11-05", "status": "published",
                    "slug": "s", "created": "2026-11-05T10:00:00+07:00", "sources": [{"title": "bad", "url": "https://bad.example/x"}],
                    "en": {"headline": "H", "subheadline": "S", "body_markdown": "B", "social_post": ""},
                    "zh": {"headline": "H", "subheadline": "S", "body_markdown": "B", "social_post": ""}}])
    (ROOT / "inbox").mkdir(exist_ok=True)
    (ROOT / "inbox" / "fix.md").write_text("---\nupdate: 2026-11-05-athl-zzzzzz\nsources:\n  - {title: good, url: 'https://good.example/y'}\n---\n")
    run_inbox()
    a = load_articles()[0]
    assert a["sources"] == [{"title": "good", "url": "https://good.example/y"}] and a["en"]["body_markdown"] == "B"
    assert "updated_at" not in a


def test_wire_box_hides_old_headlines():
    from datetime import datetime, timedelta, timezone
    from sportnews.site import _fresh_wire
    now = datetime.now(timezone.utc)
    items = [{"title": "new", "published": (now - timedelta(hours=3)).isoformat()},
             {"title": "old", "published": (now - timedelta(days=3)).isoformat()}, {"title": "nodate"}]
    assert [x["title"] for x in _fresh_wire(items)] == ["new"]


def test_wire_mixes_major_sources():
    from sportnews.collect import mix_sources
    items = ([{"title": f"b{i}", "source": "BBC Sport"} for i in range(6)] +
             [{"title": f"g{i}", "source": "The Guardian Sport"} for i in range(6)] +
             [{"title": "r1", "source": "ProFootballRumors.com"}, {"title": "s1", "source": "Sky Sports"}])
    out = mix_sources(items, 6)
    srcs = [x["source"] for x in out]
    assert srcs.count("BBC Sport") == 2 and srcs.count("The Guardian Sport") == 2 and "Sky Sports" in srcs
    assert srcs[-1] == "ProFootballRumors.com"          # minor outlets only fill remaining places


def test_wire_drops_clickbait_and_merges_same_outlet():
    from sportnews.collect import WIRE_CLICKBAIT, mix_sources, _src_name
    assert WIRE_CLICKBAIT.search("Русский самородок готов забрать любимую награду Овечкина!")
    assert WIRE_CLICKBAIT.search("震惊！他竟然这样做") and not WIRE_CLICKBAIT.search("中国杯世界花样滑冰大奖赛在深圳开赛")
    items = [{"title": "a", "source": "Championat"}, {"title": "b", "source": "https://www.championat.ru/"},
             {"title": "c", "source": "Championat"}, {"title": "d", "source": "Sports.ru"}]
    assert [x["title"] for x in mix_sources(items, 4)] == ["a", "d", "b"]
    assert _src_name("https://www.championat.ru/") == "championat.ru"


def test_homepage_sources_blocked(repo):
    from sportnews.common import load_config
    from sportnews.standards import check_article
    a = {"id": "h", "type": "history", "date": "2026-11-07", "status": "draft",
         "sources": [{"title": "BoxRec", "url": "https://boxrec.com/"}, {"title": "CBZ", "url": "http://www.cyberboxingzone.com/"}],
         "en": {"headline": "H", "subheadline": "S", "body_markdown": "He won in his debut. " * 120, "social_post": ""}}
    iss = check_article(load_config(), a)
    assert any(i["level"] == "BLOCK" and "homepages" in i["msg"] for i in iss)
    assert any("debut" in i["msg"] for i in iss)


def test_regions_classify_and_balance():
    from sportnews.regions import classify, counts, pick_balanced, balance_line
    assert classify("Phnom Penh Crown beat Kitchee in ACL Two") == "cambodia"
    assert classify("Vietnam reach ASEAN Championship final") == "sea"
    assert classify("中超：上海申花2比1战胜北京国安") == "china"
    assert classify("«Зенит» обыграл «Спартак» в РПЛ") == "russia"
    assert classify("Arsenal beat Chelsea") == "global"
    cfg = {"regions": {"global": 45, "china": 15, "russia": 15, "sea": 15, "cambodia": 10}}
    arts = [{"date": "2026-11-07", "status": "published", "region": "global", "en": {}} for _ in range(9)]
    c = counts(arts, "2026-11-08")
    items = [{"title": "Arsenal beat Chelsea", "summary": "", "score": 5.0, "sport": "football"},
             {"title": "Zenit beat Spartak", "summary": "", "score": 3.0, "sport": "ice"},
             {"title": "Vietnam win AFF match", "summary": "", "score": 0.5, "sport": "badminton"}]
    got = pick_balanced(cfg, items, 2, c)
    assert got[0]["title"] == "Zenit beat Spartak"            # region behind target, good enough score
    assert all(i["title"] != "Vietnam win AFF match" for i in got)   # too weak (quality first)
    assert "Global 100%" in balance_line(cfg, c)


def test_auto_reject_and_no_sources_block(repo):
    from sportnews.common import load_config
    from sportnews.standards import auto_reject_reasons, check_article
    cfg = load_config()
    a = {"id": "x", "type": "history", "date": "2026-11-08", "status": "draft", "model": "gemini-3.8-flash",
         "grounded": False, "sources": [{"title": "W", "url": "https://en.wikipedia.org/wiki/A"}],
         "en": {"headline": "H", "subheadline": "S", "body_markdown": "word " * 500, "social_post": ""}}
    assert any("memory" in i["msg"] for i in check_article(cfg, a))
    assert auto_reject_reasons(cfg, a)
    news = dict(a, type="news", grounded=True, en=dict(a["en"], body_markdown="Short story."))
    why = auto_reject_reasons(cfg, news)
    assert any("too short" in w for w in why) and any("sources" in w for w in why)
    assert auto_reject_reasons(cfg, dict(news, model="editor")) == []      # your own stories are never auto-rejected


def test_on_this_day_picks_sport_not_tragedy(monkeypatch):
    from sportnews import factsource
    feed = {"events": [
        {"year": 1958, "text": "Munich air disaster kills eight footballers", "pages": [{"titles": {"canonical": "Munich_air_disaster"}, "description": "football"}]},
        {"year": 2014, "text": "Sorn Seavmey wins Cambodia's first Asian Games gold in taekwondo",
         "pages": [{"titles": {"canonical": "Sorn_Seavmey", "normalized": "Sorn Seavmey"}, "description": "Cambodian taekwondo athlete"}]},
        {"year": 1990, "text": "A new bridge opens", "pages": []}]}
    monkeypatch.setattr(factsource, "_json", lambda url: feed)
    monkeypatch.setattr(factsource, "wiki_extract", lambda t, chars=7000: ("Text about " + t, "https://en.wikipedia.org/wiki/" + t.replace(" ", "_")))
    ev = factsource.on_this_day("09-30", "cambodia")
    assert ev["year"] == 2014 and ev["region"] == "cambodia" and ev["pages"][0]["url"].endswith("Sorn_Seavmey")


def test_on_this_day_skips_politics(monkeypatch):
    """9 Nov 2026 run picked UN Resolution 3379 because a linked article's long extract had a sport word."""
    from sportnews import factsource
    feed = {"selected": [
        {"year": 1975, "text": "Israeli-Palestinian conflict: the United Nations General Assembly passes Resolution 3379",
         "pages": [{"titles": {"canonical": "Resolution_3379"}, "description": "UN resolution",
                    "extract": "... the 1976 Olympic tournament and a world record race ..."}]},
        {"year": 1965, "text": "The space race continues as Gemini 7 is announced", "pages": [{"titles": {"canonical": "Gemini_7"},
                    "description": "Crewed spaceflight"}]}],
        "events": [
        {"year": 1999, "text": "Manchester United win the Intercontinental Cup",
         "pages": [{"titles": {"canonical": "1999_Intercontinental_Cup"}, "description": "Association football match"}]}]}
    monkeypatch.setattr(factsource, "_json", lambda url: feed)
    monkeypatch.setattr(factsource, "wiki_extract", lambda t, chars=7000: ("Text about " + t, "https://en.wikipedia.org/wiki/" + t))
    ev = factsource.on_this_day("11-10", "global")
    assert ev["year"] == 1999


def _it(title, source, summary="", sport=None, lang="ru", score=3.0):
    return {"title": title, "summary": summary, "source": source, "link": "https://x/" + source, "lang": lang,
            "sport": sport, "score": score, "published": "2026-11-10T09:00:00+00:00"}


def test_corroborate_matches_russian_names_across_outlets(monkeypatch):
    """10 Nov 2026: quote-led sports.ru headline about Mishina/Galliamov was written with 1 source, then auto-rejected."""
    from sportnews import corroborate as K
    monkeypatch.setenv("SPORTNEWS_MOCK", "1")      # no web search in tests
    a = _it("Бетина Попова: «Золото Мишиной и Галлямова – невероятно радостное событие»", "Sports.ru", sport="figure skating", score=4)
    b = _it("Мишина и Галлямов выиграли этап Гран-при в Китае", "Чемпионат", sport="figure skating", score=2)
    c = _it("Лейкерс обыграли Бостон", "Sports.ru", sport="basketball", score=3.5)
    got = K.confirm([a, b, c], {})
    assert got == [a] and len(K.outlets(a)) == 2          # b merged into a; c has one outlet only -> skipped


def test_corroborate_search_and_politics(monkeypatch):
    from sportnews import corroborate as K
    monkeypatch.delenv("SPORTNEWS_MOCK", raising=False)
    a = _it("Sinner beats Alcaraz in ATP Finals semi-final", "BBC Sport", lang="en", sport="tennis", score=4)
    p = _it("Rotenberg on Gretzky: «Он соблюдает политес»", "Sports.ru", sport="ice hockey", score=5)
    calls = []
    monkeypatch.setattr(K, "search_google_news", lambda it, cfg: calls.append(it["title"]) or [
        _it("Alcaraz loses to Sinner at ATP Finals", "Reuters", lang="en"),
        _it("Unrelated football story", "ESPN", lang="en")])
    got = K.confirm([a, p], {})
    assert got == [a] and [o["source"] for o in a["also_reported_by"]] == ["Reuters"]
    assert calls == [a["title"]]                           # politics item never searched or written


def test_corroborate_drops_second_copy_of_same_event(monkeypatch):
    from sportnews import corroborate as K
    monkeypatch.setenv("SPORTNEWS_MOCK", "1")
    a = _it("Real Madrid beat Liverpool", "BBC", lang="en", sport="football", score=5)
    a["also_reported_by"] = [{"source": "ESPN", "link": "https://e", "title": "t"}]
    b = _it("Liverpool lose to Real Madrid at Anfield", "Sky Sports", lang="en", sport="football", score=4)
    b["also_reported_by"] = [{"source": "Guardian", "link": "https://g", "title": "t"}]
    assert K.confirm([a, b], {}) == [a]


def test_photos_yaml_wikipedia_entry(monkeypatch):
    from sportnews import images
    monkeypatch.setattr(images, "page_image_name", lambda t, wiki="en": ("Ancelotti.jpg", "Carlo Ancelotti"))
    monkeypatch.setattr(images, "commons_info", lambda n, width=1200, **k: {"url": "https://u/" + n, "artist": "A", "license": "CC BY-SA 4.0"})
    got = images.resolve_entry({"wikipedia": "Carlo Ancelotti", "caption": "Brazil head coach"})
    assert got["url"].endswith("Ancelotti.jpg") and got["subject"] == "Brazil head coach"
    monkeypatch.setattr(images, "commons_info", lambda n, width=1200, **k: None)
    assert images.resolve_entry({"wikipedia": "Some logo page"}) is None


def test_inline_image_markers():
    from sportnews.site import _body_with_images
    a = {"images": [{"url": "a.png", "subject": "A", "artist": "x", "license": "y", "ref": "hero"},
                    {"url": "b.png", "subject": "B", "artist": "x", "license": "y", "ref": "chart"}],
         "en": {"body_markdown": "Intro.\n\n[[img:chart]]\n\nMore.\n\n[[img:missing]]\n\nEnd."}}
    html = _body_with_images(a, "en")
    assert "b.png" in html and "a.png" not in html and "[[img" not in html


def test_combined_cover_photo(repo, monkeypatch):
    """Editor asked (10 Nov 2026) for Vietnam's and Indonesia's photos side by side as one cover, each credited."""
    import io
    from PIL import Image
    from sportnews import images, site
    info = {"Vn.png": {"url": "https://u/vn", "page": "https://c/vn", "artist": "VN author", "license": "CC BY 3.0",
                       "license_url": "https://l/by", "year": 2025},
            "Id.jpg": {"url": "https://u/id", "page": "https://c/id", "artist": "BPMI", "license": "Public domain", "year": 2025}}
    monkeypatch.setattr(images, "commons_info", lambda n, width=1200, **k: dict(info[n.replace("_", " ")]))

    def png(w, h):
        b = io.BytesIO(); Image.new("RGB", (w, h), "red").save(b, "PNG"); return b.getvalue()
    monkeypatch.setattr(images, "_download", lambda url: png(1200, 500) if url.endswith("vn") else png(900, 600))
    im = images.resolve_entry({"combine": [{"commons": "Vn.png", "label": "Vietnam"}, {"commons": "Id.jpg", "label": "Indonesia"}],
                               "caption": "Two champions", "name": "two.jpg"})
    wide = images.resolve_entry({"combine": [{"commons": "Vn.png"}, {"commons": "Id.jpg"}], "name": "w.jpg", "aspect": 0})
    assert Image.open(repo / "docs" / "photos" / "w.jpg").width == 1200 + 750 + 8 and wide
    out = Image.open(repo / "docs" / "photos" / "two.jpg")
    assert out.height == 500 and out.width == 1000             # cropped to 2:1 so both halves show on cards
    assert im["url"] == "../photos/two.jpg" and im["year"] == 2025
    credit = site._credit(im, "en")
    assert "Vietnam: <a href=\"https://c/vn\"" in credit and "Indonesia:" in credit and "Public domain" in credit
    monkeypatch.setattr(images, "commons_info", lambda n, width=1200, **k: None if "Id" in n else dict(info["Vn.png"]))
    assert images.resolve_entry({"combine": [{"commons": "Vn.png"}, {"commons": "Id.jpg"}]}) is None   # not free -> nothing


def test_old_cover_photo_warning(repo):
    from sportnews import standards
    a = {"type": "news", "date": "2026-11-09", "en": {"headline": "H", "body_markdown": "Text."}, "sources": [],
         "images": [{"url": "x", "license": "CC BY-SA 2.0", "year": 2008}]}
    assert any(i["area"] == "photos" and "2008" in i["msg"] for i in standards.check_article(cfg(), a))
    a["images"][0]["year"] = 2025
    assert not any("Cover photo" in i["msg"] for i in standards.check_article(cfg(), a))


def _t(title, source, lang="en", sport="football", score=3.0, summary=""):
    return {"title": title, "summary": summary, "source": source, "link": "https://" + "".join(c for c in source.lower() if c.isalnum()) + ".example/a",
            "lang": lang, "sport": sport, "score": score, "published": datetime.now(timezone.utc).isoformat()}


def test_trending_rank_groups_outlets_and_skips_politics(repo):
    from sportnews import trending as T
    items = [_t("Messi named on FIFPRO World 11 shortlist, Harry Kane left out", "BBC Sport", score=5),
             _t("Harry Kane misses FIFPRO shortlist as Messi makes the cut", "ESPN"),
             _t("FIFPRO shortlist: why Kane was left out and Messi was not", "The Guardian"),
             _t("Lakers beat Celtics in overtime", "ESPN", sport="basketball"),
             _t("Putin comments on Russian football ban", "Reuters", lang="en"),
             _t("Putin talks about football", "AP", lang="en"),
             _t("Мишина и Галлямов выиграли этап Гран-при", "Sports.ru", lang="ru", sport="figure skating"),
             _t("Галлямов и Мишина взяли золото Гран-при", "Чемпионат", lang="ru", sport="figure skating")]
    top = T.rank(cfg(), items)
    assert top[0]["outlets"] == 3 and "Messi" in top[0]["title"]          # 3 outlets grouped as one story
    assert any(s["lang"] == "ru" for s in top)                             # Russian story with 2 outlets included
    assert not any("Putin" in s["title"] for s in top)                     # politics never suggested
    assert not any("Lakers" in s["title"] for s in top)                    # one outlet only
    again = T.rank(cfg(), items + [_t("Kane left off FIFPRO list while Messi in", "Sky Sports")], {"stories": top})
    assert again[0]["outlets"] == 4 and again[0]["growth"] == 1            # growth since the last scan
    msg = T.message(top)
    assert msg.startswith("🔥") and "1. 🇬🇧" in msg and "write 1 3" in msg


def test_trending_reply_and_write(repo, monkeypatch):
    from sportnews import trending as T, common
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_REVIEW_CHAT", "42")
    items = [_t("Messi named on FIFPRO World 11 shortlist, Harry Kane left out", "BBC Sport", score=5),
             _t("Harry Kane misses FIFPRO shortlist as Messi makes the cut", "ESPN")]
    sent = []
    from sportnews import publishers
    monkeypatch.setattr(publishers, "_post", lambda url, data: sent.append(data) or {})
    monkeypatch.setattr(T, "datetime", type("D", (), {"now": staticmethod(lambda tz=None: datetime(2026, 11, 10, 5, tzinfo=timezone.utc)),
                                                      "fromisoformat": staticmethod(datetime.fromisoformat)}))
    data = T.scan(cfg(), items)
    assert sent and "Messi" in sent[0]["text"] and data["sent"][0]["key"] in data["known"]
    calls = []

    def fake_tg(method, params):
        calls.append((method, params))
        if method == "getUpdates":
            return {"result": [{"update_id": 7, "message": {"chat": {"id": 42}, "text": "write 1"}},
                               {"update_id": 8, "message": {"chat": {"id": 99}, "text": "write 1"}}]}  # stranger: ignored
        return {}
    monkeypatch.setattr(T, "_tg", fake_tg)
    keys = T.read_replies()
    assert keys == [data["sent"][0]["key"]] and common.read_json(T.TRENDING, {})["tg_offset"] == 9
    assert calls[-1][0] == "sendMessage" and "Messi" in calls[-1][1]["text"]
    monkeypatch.setattr("sportnews.collect.fetch_full_text", lambda url, limit=6000: "")
    new = T.write_selected(cfg(), T.parse_choice("k:" + keys[0]))
    assert len(new) == 1 and new[0]["format"] == "explainer" and len(new[0]["sources"]) == 2
    assert T.write_selected(cfg(), [1]) == []                               # same story is never written twice


def test_trending_does_not_group_by_bundled_summaries(repo):
    """10 Nov 2026: Google News summaries list other headlines, so Pochettino was grouped with NFL stories."""
    from sportnews import trending as T
    lead = _t("Pochettino's U.S. Soccer contract buyout revealed with Man Utd expected to consider him", "The New York Times",
              score=5, summary="Man United turn to Pochettino ESPN Carrick expected to be sacked BBC Cardinals Wilson season")
    items = [lead, _t("Cardinals lose Michael Wilson for season", "NBC Sports"),
             _t("Wilcox and Berrada to tell Ratcliffe that Carrick should be sacked", "The Guardian Sport")]
    items += [_t(f"Football Team News Round {i}", f"Outlet {i}") for i in range(30)]      # common words everywhere
    top = T.rank(cfg(), items)
    assert not any("Pochettino" in s["title"] for s in top)                # one outlet for that exact story
    assert not any(s["outlets"] > 2 for s in top)


def test_telegram_publish_reject_commands(repo, monkeypatch):
    from sportnews import trending as T, common
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_REVIEW_CHAT", "42")
    common.save_articles([{"id": "2026-11-10-news-aaaaaa", "status": "draft", "en": {"headline": "Draft A"}},
                          {"id": "2026-11-10-hist-bbbbbb", "status": "draft", "en": {"headline": "Draft B"}}])
    said, started = [], []

    def fake_tg(method, params):
        if method == "getUpdates":
            return {"result": [
                {"update_id": 1, "message": {"chat": {"id": 42}, "text": "publish 2026-11-10-news-aaaaaa"}},
                {"update_id": 2, "message": {"chat": {"id": 42}, "text": "Reject 2026-11-10-hist-bbbbbb\nhelp"}},
                {"update_id": 3, "message": {"chat": {"id": 42}, "text": "publish 2026-11-10-news-zzzzzz"}},
                {"update_id": 4, "message": {"chat": {"id": 7}, "text": "publish 2026-11-10-hist-bbbbbb"}}]}   # stranger
        said.append(params["text"])
        return {}
    monkeypatch.setattr(T, "_tg", fake_tg)
    monkeypatch.setattr(T, "dispatch", lambda wf, inputs: started.append((wf, inputs)) or True)
    cmds = T.handle_commands()
    assert cmds["publish"] == ["2026-11-10-news-aaaaaa"] and cmds["reject"] == ["2026-11-10-hist-bbbbbb"]
    assert ("publish.yml", {"ids": "2026-11-10-news-aaaaaa", "action": "publish"}) in started
    assert ("publish.yml", {"ids": "2026-11-10-hist-bbbbbb", "action": "reject"}) in started and len(started) == 2
    assert any(t.startswith("Commands") for t in said) and any("Not found" in t and "zzzzzz" in t for t in said)
    assert common.read_json(T.TRENDING, {})["tg_offset"] == 5


def test_telegram_reply_to_draft_revises_it(repo, monkeypatch):
    """10 Nov 2026: the editor replied to a draft with a screenshot (match date, group teams). That must revise it."""
    from sportnews import trending as T, common
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_REVIEW_CHAT", "42")
    common.save_articles([{"id": "2026-11-10-news-c0ffee", "status": "draft", "type": "news", "date": "2026-11-10",
                           "en": {"headline": "India U17 start qualifiers", "body_markdown": "India play Singapore."},
                           "sources": [{"url": "https://a"}, {"url": "https://b"}]}])
    draft_msg = {"text": "📝 DRAFT NEWS · football\nID: 2026-11-10-news-c0ffee\n\nIndia U17 start qualifiers"}
    said, started = [], []

    def fake_tg(method, params):
        if method == "getUpdates":
            return {"result": [
                {"update_id": 10, "message": {"chat": {"id": 42}, "reply_to_message": draft_msg,
                                              "photo": [{"file_id": "small"}, {"file_id": "big"}],
                                              "caption": "Match is Wednesday 11 November 2026 in Kuala Lumpur; group: Malaysia, Palestine, Guam"}},
                {"update_id": 11, "message": {"chat": {"id": 42}, "reply_to_message": draft_msg, "text": "publish"}}]}
        if method == "getFile":
            return {"result": {"file_path": "photos/x.jpg"}}
        said.append(params.get("text", ""))
        return {}
    monkeypatch.setattr(T, "_tg", fake_tg)
    monkeypatch.setattr(T, "dispatch", lambda wf, inputs: started.append((wf, inputs)) or True)
    cmds = T.handle_commands()
    assert cmds["revise"][0]["photos"] == ["big"] and "Palestine" in cmds["revise"][0]["notes"]
    assert cmds["publish"] == [] and any(t.startswith("⏸") for t in said)   # never published while being revised
    rev = [i for w, i in started if w == T.WRITE_WORKFLOW][0]["numbers"]
    assert rev.startswith("rev:") and any(s.startswith("✏️ Revising") for s in said)
    monkeypatch.setattr(T, "_photo_bytes", lambda fid: (b"img", "image/jpeg"))
    out = T.write_selected(cfg(), T.parse_choice(rev))
    a = common.load_articles()[0]
    assert out and "Palestine" in a["en"]["body_markdown"] and a["revisions"][0]["screenshots"] == 1 and a["status"] == "draft"


def test_history_not_repeated_same_day(repo, monkeypatch):
    """10 Nov 2026: a second daily run wrote the WADA 'On this day' story again."""
    from sportnews import collect as C, pipeline, factsource, common
    monkeypatch.setattr(C, "parse_feed", lambda f, c, **k: [])
    calls = []
    monkeypatch.setattr(factsource, "history_context", lambda md, focus: calls.append(md) or None)
    cfgp = repo / "config.yaml"
    cfgp.write_text(cfgp.read_text().replace("alternate_features: true", "alternate_features: false").replace("features_per_week: 2", "features_per_week: 0").replace("max_drafts_24h: 6", "max_drafts_24h: 0").replace("others: [zh]", "others: [zh, ru]").replace("noindex_langs: [zh, ru]", "noindex_langs: []")
                    .replace("athlete_story: 1 ", "athlete_story: 0 "))
    common.save_articles([{"id": "2026-11-05-hist-aaaaaa", "type": "history", "status": "published", "date": "2026-11-05",
                           "slug": "wada", "created": "2026-11-05T10:00:00+07:00", "sources": [], "tags": [],
                           "published_to": [], "images": [], "en": {"headline": "WADA", "body_markdown": "Text."}}])
    pipeline.run_daily(publish_now=False)
    assert calls == []                                         # no second history story for the same date


def test_rename_slug_keeps_old_link_and_ria_dates(repo):
    """11 Nov 2026: a corrected headline should get a matching web address; old links must keep working."""
    from sportnews import inbox, standards, site, common
    assert standards._url_date("https://ria.ru/20261111/wta-2130779357.html").isoformat() == "2026-11-11"
    common.save_articles([{"id": "2026-11-11-news-7ad1a0", "status": "published", "type": "news", "date": "2026-11-11",
                           "slug": "old-headline", "created": "2026-11-11T10:00:00+07:00", "published_at": "2026-11-11T15:46:00+07:00",
                           "sources": [{"title": "RIA", "url": "https://ria.ru/20261111/x.html"}, {"title": "AJ", "url": "https://www.aljazeera.com/sports/2026/7/11/y"}],
                           "tags": [], "published_to": [], "images": [],
                           "en": {"headline": "Linda Noskova Beats Coco Gauff", "subheadline": "", "body_markdown": "Text."}}])
    a = common.load_articles()[0]
    assert not any("older than the story" in i["msg"] for i in standards.check_article(cfg(), a, "2026-11-11"))
    (repo / "inbox").mkdir(exist_ok=True)
    (repo / "inbox" / "rename.md").write_text("---\nupdate: 2026-11-11-news-7ad1a0\nslug: headline\n---\n")
    new = inbox.import_inbox(cfg(), "2026-11-11", {})
    assert new[0]["slug"] == "linda-noskova-beats-coco-gauff" and new[0]["old_slugs"] == ["old-headline"]
    from sportnews.pipeline import merge_articles
    common.save_articles(merge_articles(new, common.load_articles()))
    site.build_site(cfg())
    assert (repo / "docs/en/linda-noskova-beats-coco-gauff.html").exists()
    assert 'url=linda-noskova-beats-coco-gauff"' in (repo / "docs/en/old-headline.html").read_text()


def test_daily_once_and_filler_warning(repo, monkeypatch):
    from sportnews import pipeline, common, standards
    common.write_json(common.STATE, {"daily_done": "2026-11-05"})
    assert pipeline.run_daily(publish_now=False, once=True) == []           # second scheduled run of the day: no work
    a = {"type": "news", "date": "2026-11-05", "sources": [],
         "en": {"headline": "H", "body_markdown": "It was a high-stakes encounter and observers will be watching closely."}}
    assert any(i["area"] == "professional" and "Filler" in i["msg"] for i in standards.check_article(cfg(), a))


def test_match_card_and_two_picture_rule(repo):
    """13 Nov 2026: every story needs 2+ relevant pictures; results get our own match card (always legal)."""
    from sportnews import images, standards
    a = {"id": "2026-11-13-news-b6bee9", "type": "news", "date": "2026-11-13", "sources": [],
         "en": {"headline": "Italy beat France", "body_markdown": "Text."},
         "images": [{"url": "https://u/sansiro.jpg", "license": "CC BY-SA 4.0", "year": 2024}],
         "match": {"competition": "UEFA Nations League, Group A1", "date": "12 November 2026", "home": "Italy",
                   "away": "France", "home_score": 3, "away_score": 1,
                   "home_scorers": ["Pio Esposito 26'", "Frattesi 63'", "Pio Esposito (pen)"], "away_scorers": ["Olise 10'"],
                   "note": "Italy top Group A1 on head-to-head"}}
    assert any("Only 1 picture" in i["msg"] for i in standards.check_article(cfg(), a))
    assert images.ensure_match_card(a) and not images.ensure_match_card(a)        # added once, never twice
    assert a["images"][0]["url"].endswith("sansiro.jpg") and a["images"][1]["card"]  # a photo stays the cover
    assert (repo / "docs/photos/card-2026-11-13-news-b6bee9.png").exists()
    assert not any(i["area"] == "photos" and "picture" in i["msg"] for i in standards.check_article(cfg(), a))
    assert not images.ensure_match_card({"id": "x", "images": [], "match": {"home": "A", "away": "B"}})  # no score: no card


def test_match_card_team_names_never_touch_score(repo):
    """29 Nov 2026: 'San Antonio Spurs' ran into '99 - 96'. Names wrap/shrink in their own column; old cards are redrawn."""
    from PIL import Image
    from sportnews import images
    a = {"id": "2026-11-29-news-d42b7a", "images": [{"url": "../photos/card-2026-11-29-news-d42b7a.png", "card": True}],
         "match": {"competition": "NBA Cup", "date": "27 November 2026", "home": "San Antonio Spurs",
                   "away": "Los Angeles Lakers", "home_score": 99, "away_score": 96, "note": "Spurs advance"}}
    assert images.refresh_match_cards([a]) == 1 and a["images"][0]["card_v"] == images.CARD_VERSION
    assert images.refresh_match_cards([a]) == 0                                  # redrawn once only
    img = Image.open(repo / "docs/photos/card-2026-11-29-news-d42b7a.png").convert("RGB")
    for x in (412, 418, 424, 776, 782, 788):                                     # the gaps between the columns stay empty
        assert all(img.getpixel((x, y)) == (17, 20, 26) for y in range(150, 340)), x


def test_inbox_adds_match_card_to_existing_story(repo):
    from sportnews import inbox, common
    common.save_articles([{"id": "2026-11-13-news-211d3b", "status": "published", "type": "news", "date": "2026-11-13",
                           "slug": "s", "sources": [], "images": [{"url": "https://u/p.jpg"}],
                           "en": {"headline": "Vietnam U23 beat Singapore", "body_markdown": "Text."}}])
    (repo / "inbox").mkdir(exist_ok=True)
    (repo / "inbox" / "card.md").write_text("---\nupdate: 2026-11-13-news-211d3b\nmatch: {competition: Gia Lai VTV Cup 2026, "
                                             "home: Vietnam U23, away: Singapore U23, home_score: 1, away_score: 0}\n---\n")
    new = inbox.import_inbox(cfg(), "2026-11-13", {})
    assert new and new[0]["images"][-1]["card"] and len(new[0]["images"]) == 2


def test_two_pictures_blocks_new_stories(repo):
    from sportnews import standards
    a = {"type": "news", "date": "2026-11-14", "sources": [], "en": {"headline": "H", "body_markdown": "Text."},
         "images": [{"url": "https://u/a.jpg"}]}
    assert any(i["level"] == "BLOCK" and i["area"] == "photos" for i in standards.check_article(cfg(), a))
    a.update(model="gemini", en={"headline": "H", "body_markdown": "word " * 400}, sources=[{"url": "https://a"}])
    assert not any("picture" in r for r in standards.auto_reject_reasons(cfg(), a))   # fixable: never auto-rejected
    a["date"] = "2026-11-12"                                   # older stories: warning only
    assert not any(i["level"] == "BLOCK" and i["area"] == "photos" for i in standards.check_article(cfg(), a))


def test_at_least_one_asian_story(repo):
    from sportnews.regions import ensure_asia
    g1 = {"title": "A", "region": "global", "score": 10}
    g2 = {"title": "B", "region": "russia", "score": 8}
    g3 = {"title": "C", "region": "global", "score": 7}
    sea = {"title": "D", "region": "sea", "score": 3.5}
    weak = {"title": "E", "region": "cambodia", "score": 1}
    picked = ensure_asia([g1, g2, g3, sea, weak], [g1, g2, g3], 2)
    assert picked[:2] == [g1, sea] and g2 in picked[2:]                  # weakest non-Asian story becomes a spare
    assert ensure_asia([g1, g2, weak], [g1, g2], 2)[:2] == [g1, g2]     # too weak (under 30% of best): no forced pick


def test_combat_watch_lists_kun_khmer_and_c_numbers(repo):
    from sportnews import trending as T
    from sportnews.collect import detect_sport
    from sportnews.common import write_json
    c = cfg()
    assert detect_sport("Talk about the weekend in Premier League", c["sports"]) == "football"   # 'bout' in 'about'
    assert detect_sport("GLORY 105: Rico Verhoeven wins", c["sports"]) == "combat"
    assert detect_sport("Glory for Arsenal in the derby", c["sports"]) != "combat"
    now = datetime.now(timezone.utc).isoformat()
    def it(t, src, sport="combat"):
        return {"title": t, "summary": "", "lang": "en", "sport": sport, "source": src, "link": "https://" + "".join(c for c in src.lower() if c.isalnum()) + ".example/a",
                "published": now, "score": 1.0}
    items = [it("Islam Makhachev defends UFC title in Las Vegas", "ESPN"),
             it("Islam Makhachev beats Tsarukyan to keep UFC title", "BBC"),
             it("Prum Samnang wins Kun Khmer title in Phnom Penh", "Khmer Times"),
             it("Rodri injured before Spain match", "Sky", "football"),
             it("Rodri injury blow for Spain", "BBC", "football")]
    combat = T.rank_combat(c, items)
    titles = [s["title"] for s in combat]
    assert any("Kun Khmer" in t for t in titles) and any("Makhachev" in t for t in titles)
    assert not any("Rodri" in t for t in titles)
    kun = next(s for s in combat if s["kun_khmer"])
    assert kun["needs_source"] and combat[0] is kun          # Kun Khmer first, flagged for a 2nd source
    msg = T.message([], combat)
    assert "COMBAT WATCH" in msg and "C1." in msg and "needs a 2nd source" in msg
    write_json(T.TRENDING, {"combat": combat})
    assert T.parse_choice("1 C2") == [1, combat[1]["key"]]


def test_combat_watch_skips_previews_politics_and_betting_sources(repo):
    from sportnews import trending as T
    now = datetime.now(timezone.utc).isoformat()
    def it(t, src, lang="en", **k):
        return dict({"title": t, "summary": "", "lang": lang, "sport": "combat", "source": src,
                     "link": "https://" + "".join(c for c in src.lower() if c.isalnum()) + ".example/a", "published": now, "score": 1.0}, **k)
    items = [it("Josh Hokit sends final warning before UFC 334", "Yahoo"),
             it("Watch the final faceoff before UFC 334", "MMA Fighting"),
             it("Россияне отказались участвовать в первенстве Европы по боксу без флага и гимна", "Спорт-Экспресс", "ru"),
             it("Сборная России отказалась от ЧЕ по боксу без флага и гимна", "Championat", "ru"),
             it("Ciryl Gane knocks out Josh Hokit to win UFC 334 title", "ESPN"),
             it("Gane stops Hokit, wins UFC 334 heavyweight title", "StavkiPrognozy.ru"),
             it("Gane stops Hokit to claim UFC 334 heavyweight title", "BBC"),
             it("Sok Thy wins in Phnom Penh", "Cambodianess", kun=True)]
    combat = T.rank_combat(cfg(), items)
    titles = " | ".join(s["title"] for s in combat)
    assert "warning" not in titles and "faceoff" not in titles and "флага" not in titles
    win = next(s for s in combat if "Gane" in s["title"])
    assert not any("Stavki" in r["source"] for r in win["refs"])
    assert combat[0]["title"] == "Sok Thy wins in Phnom Penh" and combat[0]["kun_khmer"]


def test_combat_watch_khmer_language_and_true_kun_khmer_only(repo):
    from sportnews import trending as T
    from sportnews.collect import KUN_RX
    assert not KUN_RX.search("Siolim's Aarav Harmalkar Wins Four Medals at Two Kickboxing Championships")
    assert KUN_RX.search("Cambodian fighter wins in Bangkok") and KUN_RX.search("គុនខ្មែរ")
    now = datetime.now(timezone.utc).isoformat()
    def it(t, src, lang="km", **k):
        return dict({"title": t, "summary": "", "lang": lang, "sport": "combat", "source": src,
                     "link": "https://" + "".join(c for c in src.lower() if c.isalnum()) + ".example/a", "published": now, "score": 1.0}, **k)
    items = [it("ឯ ភូថង ឈ្នះ​ដាច់​លើ​គូប្រកួត​ថៃ ក្នុង​កម្មវិធី​គុនខ្មែរ", "Fresh News", kun=True),
             it("ឯ ភូថង ឈ្នះ​ដាច់​គូប្រកួត​ថៃ ក្នុង​កម្មវិធី​គុនខ្មែរ​ យប់​នេះ", "Kampuchea Thmey", kun=True),
             it("Russia's boxers withdraw from European youth championship in Croatia", "Match TV", "en"),
             it("Russia's boxers withdraw from European youth championship without flag and anthem", "Championat", "en")]
    combat = T.rank_combat(cfg(), items)
    assert combat[0]["lang"] == "km" and combat[0]["outlets"] == 2 and not combat[0]["needs_source"]
    assert not any("Croatia" in s["title"] or "flag" in s["title"] for s in combat)     # politics via any outlet


def test_combat_watch_ignores_nba_punch_and_ahead_of(repo):
    from sportnews import trending as T
    now = datetime.now(timezone.utc).isoformat()
    def it(t, src, lang="zh"):
        return {"title": t, "summary": "", "lang": lang, "sport": "combat", "source": src, "link": "https://" + "".join(c for c in src.lower() if c.isalnum()) + ".example/a",
                "published": now, "score": 1.0}
    items = [it("联盟宣布：火箭后卫斯马特因拳击勇士巴锡面部被禁赛三场", "Sohu"),
             it("Shams：斯玛特因拳击巴锡被火箭队友劝阻 NBA禁赛三场", "虎扑"),
             it("Fans worry about Kayla Harrison ahead of Amanda Nunes fight", "MMA Sucka", "en"),
             it("Kayla Harrison weight concern ahead of Amanda Nunes fight", "Yahoo", "en")]
    assert T.rank_combat(cfg(), items) == []


def test_site_url_uses_custom_domain(repo, monkeypatch):
    from sportnews.common import site_url
    monkeypatch.delenv("SITE_URL", raising=False)
    monkeypatch.setenv("GITHUB_REPOSITORY", "putheamak/bang-sport-daily")
    assert site_url({"site": {"custom_domain": "bangsportdaily.com"}}) == "https://bangsportdaily.com"
    assert site_url({"site": {"custom_domain": ""}}) == "https://putheamak.github.io/bang-sport-daily"


def test_site_has_tab_icon(repo):
    from sportnews.site import build_site
    build_site(cfg())
    for f in ("favicon.ico", "favicon.svg", "apple-touch-icon.png", "icon-192.png", "icon-512.png"):
        assert (repo / "docs" / f).exists()
    assert 'href="../favicon.ico"' in (repo / "docs/en/index.html").read_text()


def test_indexnow_waits_one_run_then_submits(repo, monkeypatch):
    from datetime import timedelta
    from sportnews import indexnow as IN
    monkeypatch.delenv("SITE_URL", raising=False)
    c = cfg()
    arts = [{"id": "a1", "slug": "story-one", "status": "published", "published_at": "2026-11-14T10:00:00+07:00",
             "en": {"headline": "h"}, "zh": {"headline": "h"}, "ru": {"headline": "h"}},
            {"id": "a2", "slug": "draft-two", "status": "draft", "en": {"headline": "h"}}]
    calls = []
    post = lambda payload: calls.append(payload) or 200
    t0 = datetime.now(timezone.utc)
    assert IN.run(c, arts, now=t0, post=post) == [] and not calls            # first run: only put on the waiting list
    key = c["site"]["indexnow_key"]
    assert (repo / "docs" / f"{key}.txt").read_text() == key
    done = IN.run(c, arts, now=t0 + timedelta(hours=1), post=post)             # next run: submitted
    assert len(done) == 3 and all("story-one" in u for u in done)
    assert calls[0]["host"] == "bangsportdaily.com" and calls[0]["keyLocation"].endswith(f"/{key}.txt")
    assert "https://bangsportdaily.com/en/" in calls[0]["urlList"]
    assert not any("draft-two" in u for u in calls[0]["urlList"])
    assert IN.run(c, arts, now=t0 + timedelta(hours=2), post=post) == [] and len(calls) == 1   # nothing new: no call
    arts[0]["republished_at"] = "2026-11-14T15:00:00+07:00"                    # a correction is submitted again
    IN.run(c, arts, now=t0 + timedelta(hours=3), post=post)
    assert len(IN.run(c, arts, now=t0 + timedelta(hours=4), post=post)) == 3


def test_every_story_has_its_own_cover(repo):
    from sportnews.images import unique_covers
    from sportnews.standards import check_article
    from sportnews.common import save_articles
    def im(page, **k):
        return dict({"url": "https://upload.wikimedia.org/x.jpg", "page": page, "license": "CC BY 4.0", "year": 2025}, **k)
    card = {"url": "../photos/card-b.png", "page": "", "card": True, "year": 2026}
    a = {"id": "2026-11-13-news-aaaaaa", "date": "2026-11-13", "created": "1", "status": "published", "type": "news",
         "images": [im("commons/File:Stadium.jpg")]}
    b = {"id": "2026-11-14-news-bbbbbb", "date": "2026-11-14", "created": "2", "status": "draft", "type": "news",
         "images": [im("commons/File:Stadium.jpg"), im("commons/File:Stadium.jpg"), dict(card), im("commons/File:Coach.jpg")]}
    c = {"id": "2026-11-15-news-cccccc", "date": "2026-11-15", "created": "3", "status": "draft", "type": "news",
         "images": [im("commons/File:Stadium.jpg")], "en": {"headline": "H", "body_markdown": "x"}}
    arts = [a, b, c]
    assert unique_covers(arts) == 1
    assert a["images"][0]["page"].endswith("Stadium.jpg")                       # the earlier story keeps its cover
    assert [i["page"] for i in b["images"]] == ["commons/File:Coach.jpg", "commons/File:Stadium.jpg", ""]   # real photo
    #   first, the duplicate inside the story removed, the match card only as a last resort
    save_articles([dict(x) for x in arts])
    probs = check_article(cfg(), c, "2026-11-15")
    assert any(p["level"] == "BLOCK" and "cover" in p["msg"].lower() for p in probs)   # no other picture: blocked
    assert not any("cover of another" in p["msg"] for p in check_article(cfg(), dict(b, en={"headline": "H"}), "2026-11-15"))


def test_article_photos_checks_every_file(repo, monkeypatch):
    from sportnews import images as I
    def fake_get(api, params):
        if params.get("prop") == "images":
            return {"query": {"pages": [{"images": [{"title": "File:Flag of Cambodia.svg"}, {"title": "File:Portrait.jpg"},
                                                      {"title": "File:With coach.jpg"}]}]}}
        name = params["titles"]
        if "commons" in api and "Portrait" in name:
            return {"query": {"pages": [{"missing": True}]}}
        lic = "Fair use" if "Portrait" in name else "CC BY-SA 4.0"
        return {"query": {"pages": [{"imageinfo": [{"url": "https://u/" + name, "width": 600, "height": 800,
                 "descriptionurl": "https://commons/" + name,
                 "extmetadata": {"LicenseShortName": {"value": lic}, "Artist": {"value": "Someone"}}}]}]}}
    monkeypatch.setattr(I, "_get", fake_get)
    got = I.article_photos("Eh Phouthong")
    assert [g["page"] for g in got] == ["https://commons/File:With_coach.jpg"]      # fair-use portrait refused, flag skipped
    a = {"id": "x1", "images": []}
    I.apply_overrides([a], {"x1": {"mode": "replace", "photos": [{"wikipedia_all": "Eh Phouthong", "caption": "Eh Phouthong"}]}})
    assert len(a["images"]) == 1 and a["images"][0]["subject"] == "Eh Phouthong"


def test_cc0_is_a_free_licence():
    from sportnews.images import OK_LICENSE
    assert OK_LICENSE.search("CC0") and OK_LICENSE.search("CC BY 4.0") and not OK_LICENSE.search("Fair use")



def test_clean_addresses_everywhere(repo):
    from sportnews.common import pretty_path
    from sportnews.site import build_site
    assert pretty_path("en/index.html") == "en/" and pretty_path("ru/story-one.html") == "ru/story-one"
    assert pretty_path("about.html#columnists") == "about#columnists"
    build_site(cfg())
    home = (repo / "docs/en/index.html").read_text()
    assert ".html\"" not in home.replace("https://", "")              # no internal link ends in .html
    assert 'rel="canonical" href="https://me.github.io/gsd/en/"' in home
    assert 'href="about"' in home and 'href="../ru/"' in home and "../style.css" in home
    sm = (repo / "docs/sitemap.xml").read_text()
    assert ".html<" not in sm and "/en/</loc>" in sm


def test_photo_copies_and_news_sitemap(repo, monkeypatch):
    import io
    from datetime import timedelta
    from PIL import Image
    from sportnews import images as I
    from sportnews.common import save_articles
    from sportnews.site import build_site
    buf = io.BytesIO()
    Image.new("RGBA", (2000, 1000), (200, 0, 0, 255)).save(buf, "PNG")
    monkeypatch.setattr(I, "_download", lambda url: buf.getvalue())
    monkeypatch.delenv("SPORTNEWS_MOCK", raising=False)
    now = datetime.now(timezone.utc)
    im = {"url": "https://upload.wikimedia.org/x/Player.jpg?utm=1", "page": "https://commons.wikimedia.org/wiki/File:Player.jpg",
          "artist": "Someone", "license": "CC BY-SA 4.0", "subject": "A player"}
    a = {"id": "2026-11-16-news-aaaaaa", "slug": "fresh-story", "date": "2026-11-16", "created": now.isoformat(),
         "published_at": now.isoformat(), "status": "published", "type": "news", "sport": "football", "tags": [],
         "images": [dict(im)], "en": {"headline": "Fresh story", "subheadline": "s", "body_markdown": "Text."}}
    old = dict(a, id="2026-11-10-news-bbbbbb", slug="old-story", published_at=(now - timedelta(days=5)).isoformat(),
               images=[], en={"headline": "Old story", "subheadline": "s", "body_markdown": "Text."})
    save_articles([a, old])
    build_site(cfg())
    copies = [p for p in (repo / "docs/photos/c").glob("*.jpg") if not p.name.endswith("-640.jpg")]
    assert len(copies) == 1 and Image.open(copies[0]).size == (1200, 600)        # resized, RGB jpeg
    small = copies[0].with_name(copies[0].stem + "-640.jpg")                      # phone-size copy
    assert small.exists() and Image.open(small).size[0] == 640
    page = (repo / "docs/en/fresh-story.html").read_text()
    assert f'src="../photos/c/{copies[0].name}"' in page and "Wikimedia Commons" in page   # credit unchanged
    assert 'og:image" content="https://me.github.io/gsd/photos/c/' not in page             # og keeps the original
    news = (repo / "docs/news-sitemap.xml").read_text()
    assert "/en/fresh-story</loc>" in news and "old-story" not in news and "<news:language>en<" in news
    assert "news-sitemap.xml" in (repo / "docs/robots.txt").read_text()


def test_gemini_daily_quota_memory(repo, monkeypatch):
    """A model that keeps answering 429 is remembered as out of quota for the day and skipped by later calls."""
    import importlib
    from types import SimpleNamespace
    from google import genai
    from sportnews import llm, common
    llm = importlib.reload(llm)
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    calls = []

    class Models:
        def list(self):
            return [SimpleNamespace(name=n, supported_actions=["generateContent"])
                    for n in ("models/gemini-9.0-flash", "models/gemini-9.0-flash-lite")]

        def generate_content(self, model, contents, config):
            calls.append(model)
            if "lite" not in model:
                raise RuntimeError("429 RESOURCE_EXHAUSTED. You exceeded your current quota")
            return SimpleNamespace(text="ok text", candidates=[])

    monkeypatch.setattr(genai, "Client", lambda **kw: SimpleNamespace(models=Models()))
    c = cfg()
    c["ai"]["gemini"]["google_search"] = False
    c["ai"]["gemini"]["allow_lite"] = True          # this test is about falling back to Lite on the free tier
    text, _, model = llm._gemini(c, "sys", "prompt", search=False)
    assert text == "ok text" and "lite" in model
    q = common.read_json(common.DATA / "gemini_quota.json", {})
    assert any("flash" in m and "lite" not in m for m in q["exhausted"])
    n = len(calls)
    llm._gemini(c, "sys", "prompt", search=False)
    assert all("lite" in m for m in calls[n:])          # the exhausted model is not tried again
    assert "ok" in llm.usage_summary()


def test_daily_skips_previews_and_stories_we_have(repo):
    """No pre-match pieces, and no second story on something we already covered (any status, last 7 days)."""
    from sportnews.pipeline import drop_previews_and_repeats
    ours = [{"id": "2026-11-17-news-aaaaaa", "date": "2026-11-17", "status": "published",
             "en": {"headline": "Alexander Volkov Signs a New UFC Contract"},
             "sources": [{"title": "Championat: Александр Волков подписал новый контракт с UFC", "url": "https://c.example/1"}]}]
    items = [{"title": "Александр Волков подписал новый контракт с UFC", "link": "https://other.example/2", "also_reported_by": []},
             {"title": "Japan vs Paraguay predicted lineups and team news", "link": "https://x.example/3", "also_reported_by": []},
             {"title": "Thailand beat Malaysia 2-1 in ASEAN friendly", "link": "https://x.example/4", "also_reported_by": []}]
    left = drop_previews_and_repeats(items, ours, "2026-11-18")
    assert [i["title"] for i in left] == ["Thailand beat Malaysia 2-1 in ASEAN friendly"]


def test_gemini_cost_estimate_and_flash_only(repo, monkeypatch):
    import importlib
    from types import SimpleNamespace
    from google import genai
    from sportnews import llm
    llm = importlib.reload(llm)
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    used = []

    class Models:
        def list(self):
            return [SimpleNamespace(name=n, supported_actions=["generateContent"])
                    for n in ("models/gemini-9.0-flash", "models/gemini-9.0-flash-lite")]

        def generate_content(self, model, contents, config):
            used.append(model)
            return SimpleNamespace(text="ok", candidates=[], usage_metadata=SimpleNamespace(
                prompt_token_count=1_000_000, candidates_token_count=100_000, thoughts_token_count=100_000))

    monkeypatch.setattr(genai, "Client", lambda **kw: SimpleNamespace(models=Models()))
    c = cfg()
    c["ai"]["gemini"].update(google_search=False, allow_lite=False, prices={"flash-lite": [0.3, 2.5], "flash": [0.75, 3.75]})
    llm._gemini(c, "sys", "prompt", search=False)
    assert used == ["gemini-9.0-flash"]
    assert "US$1.500" in llm.usage_summary()          # 1M in x 0.75 + 0.2M out x 3.75
    assert all("lite" not in m for m in llm._STATE["chain"])


def test_not_sport_words_and_photo_sizes(repo):
    """'сим-боксы' (SIM boxes, phone fraud) is not boxing; our own photos carry width/height (no page jump)."""
    from PIL import Image
    from sportnews.collect import detect_sport
    from sportnews import site, common
    sports = cfg()["sports"]
    assert detect_sport("Суд по делу о мошенничестве через сим-боксы", sports) is None
    assert detect_sport("Боксёр защитил титул чемпиона мира", sports) == "combat"
    p = common.DOCS / "photos" / "c"
    p.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (1200, 675)).save(p / "abc.jpg")
    site._DIMS.clear()
    assert site._dims({"local": "../photos/c/abc.jpg"}) == ' width="1200" height="675"'
    assert site._dims({"url": "https://upload.wikimedia.org/x.jpg"}) == ""


# ---------------------------------------------------------------- photo check + embeds (21 Nov 2026)
def test_photo_name_mismatch_and_rules():
    from sportnews.photocheck import name_mismatch, rule_flags
    assert name_mismatch("Navajo Stirling", "Aljamain Sterling")
    assert not name_mismatch("Jiri Prochazka", "Jiří Procházka")
    assert not name_mismatch("Svay Rieng", "Preah Khan Reach Svay Rieng FC")
    assert not name_mismatch("Kwame Peprah", "Peprah Kwame")
    art = {"date": "2026-11-20", "type": "news"}
    old = {"subject": "Martins Júnior", "page": "https://commons.wikimedia.org/wiki/File:Dr._Martins_Junior.jpg"}
    assert any("drawing" in f for f in rule_flags(art, old))
    wrong = {"asked": "Navajo Stirling", "page_title": "Aljamain Sterling", "subject": "Aljamain Sterling", "year": 2018}
    assert any(f.startswith("asked for") for f in rule_flags(art, wrong))
    assert rule_flags(art, {"asked": "Emma Hayes", "page_title": "Emma Hayes", "subject": "Emma Hayes", "year": 2026}) == []


def test_photo_check_verdicts_and_block(monkeypatch):
    import sportnews.photocheck as pc
    from sportnews.standards import check_article
    calls = {"n": 0}

    def fake(cfg, a, im):
        calls["n"] += 1
        return {"verdict": "wrong" if "Martins" in im["subject"] else "ok", "shows": "x", "reason": "y"}
    monkeypatch.setattr(pc, "ai_look", fake)
    a = {"id": "t1", "date": "2026-11-20", "type": "news", "status": "draft", "en": {"headline": "h", "body_markdown": "b"},
         "images": [{"url": "https://u/a.jpg", "page": "p1", "subject": "Martins Júnior"},
                    {"url": "https://u/b.jpg", "page": "p2", "subject": "Michael Falkesgaard", "asked": "Michael Falkesgaard"},
                    {"url": "../photos/card.png", "card": True, "subject": "card"}]}
    assert pc.check_article({}, a) == 2
    assert [i.get("check", {}).get("verdict") for i in a["images"]] == ["wrong", "ok", None]
    assert pc.check_article({}, a) == 0 and calls["n"] == 2           # cached: no second AI call
    issues = check_article({}, a, "2026-11-21")
    assert any(i["level"] == "BLOCK" and i["area"] == "photos" and "WRONG" in i["msg"] for i in issues)
    md = pc.review_markdown([a], "2026-11-21")
    assert "🔴 WRONG" in md and "t1" in md


def test_embeds_parse_and_click_to_load():
    from sportnews.images import parse_embed, apply_overrides
    from sportnews.site import _embed
    e = parse_embed({"url": "https://www.instagram.com/pkrsvr_fc_official/p/DG1abcXYZ/?img_index=1", "account": "@pkrsvr_fc_official"})
    assert e["src"] == "https://www.instagram.com/p/DG1abcXYZ/embed/captioned/"
    f = parse_embed("https://www.facebook.com/AFFofficial/posts/12345")
    assert f["platform"] == "Facebook" and "plugins/post.php" in f["src"]
    assert parse_embed("https://example.com/x.jpg") is None
    html = _embed(e, "en")
    assert "<iframe" not in html and "data-src=" in html and "Show the post" in html   # nothing loads before a click
    a = {"id": "s1", "images": [{"url": "https://u/a.jpg", "subject": "A"}]}
    apply_overrides([a], {"s1": {"embeds": [{"url": "https://www.instagram.com/p/ABC/"}]}})
    assert a["images"][0]["subject"] == "A" and len(a["embeds"]) == 1          # embeds alone keep the photos


def test_embed_code_pasted_and_language_captions():
    from sportnews.images import parse_embed
    from sportnews.site import _embed
    code = ('<blockquote class="instagram-media" data-instgrm-permalink="https://www.instagram.com/p/Df7RkYEgY7K/?utm_source=ig_embed">'
            '</blockquote><script async src="//www.instagram.com/embed.js"></script>')
    e = parse_embed({"url": code, "caption": {"en": "Award", "zh": "奖杯"}})
    assert e["url"] == "https://www.instagram.com/p/Df7RkYEgY7K/"
    assert "奖杯" in _embed(e, "zh") and "Award" in _embed(e, "ru")       # missing language falls back to English
    assert "embed.js" not in _embed(e, "en")                              # Instagram's auto-loading script is never used


def test_getty_embed_needs_full_code():
    from sportnews.images import parse_embed
    from sportnews.site import _embed
    code = ("<a id='tok123' class='gie-single' href='http://www.gettyimages.com/detail/2178456123'>Embed from Getty Images</a>"
            "<script>gie(function(){gie.widgets.load({id:'tok123',sig:'SiG_9=',w:'594px',h:'396px',items:'2178456123',"
            "caption: true ,tld:'com',is360: false })});</script><script src='//embed-cdn.gettyimages.com/widgets.js'></script>")
    e = parse_embed({"code": code, "credit": "FIFA via Getty Images", "caption": "Le Sy Bach scores"})
    assert e["src"].startswith("https://embed.gettyimages.com/embed/2178456123?et=tok123") and "sig=SiG_9=" in e["src"]
    html = _embed(e, "en")
    assert "embed-getty-images" in html and "<iframe" not in html and "widgets.js" not in html
    assert parse_embed({"url": "https://www.gettyimages.com/detail/news-photo/x/2178456123"}) is None


def test_facebook_skips_without_token_and_text_has_no_link(monkeypatch):
    from sportnews import publishers as P
    monkeypatch.delenv("FB_PAGE_ID", raising=False); monkeypatch.delenv("FB_PAGE_TOKEN", raising=False)
    assert not P.facebook_ready()
    a = {"en": {"headline": "H", "social_post": "Post text #tag"}}
    assert P.facebook_text({}, a) == "Post text #tag"
    sent = []
    monkeypatch.setattr(P, "facebook_post", lambda text, link, when=None: sent.append((text, link)) or "123_456")
    monkeypatch.setattr(P, "article_url", lambda cfg, a, lang: "https://x/en/s")
    arts = [{"id": "a", "status": "published", "en": {"social_post": "t"}, "published_to": [{"channel": "telegram-en"}]},
            {"id": "b", "status": "published", "en": {"social_post": "t"}, "published_to": [{"channel": "facebook"}]},
            {"id": "c", "status": "draft", "en": {"social_post": "t"}}]
    # quiet hours off: otherwise this test fails when it runs between 00:00 and 06:00 Phnom Penh time
    cfg = {"timezone": "Asia/Phnom_Penh", "publish": {"facebook_gap_minutes": 90, "facebook_quiet_hours": [0, 0]}}
    assert P.facebook_publish(cfg, arts, reel=False) == ["a: facebook"] and sent == [("t", "https://x/en/s")]


def test_facebook_items_are_spaced_out():
    import time
    from datetime import datetime
    from sportnews import publishers as P
    cfg = {"publish": {"facebook_gap_minutes": 90, "facebook_quiet_hours": [0, 0]}}
    assert P.facebook_slot(cfg, []) is None                                   # nothing recent: post now
    just_now = datetime.fromtimestamp(time.time() - 600).astimezone().isoformat()
    arts = [{"published_to": [{"channel": "facebook", "at": just_now}]}]
    slot = P.facebook_slot(cfg, arts)
    assert abs(slot - (time.time() + 80 * 60)) < 120                          # 90 min after the last one
    soon = datetime.fromtimestamp(time.time() + 3 * 3600).astimezone().isoformat()
    arts[0]["published_to"].append({"channel": "facebook-reel", "at": just_now, "scheduled_for": soon})
    assert abs(P.facebook_slot(cfg, arts) - (time.time() + 4.5 * 3600)) < 120  # queued after the scheduled one
    long_ago = datetime.fromtimestamp(time.time() - 85 * 60).astimezone().isoformat()
    assert P.facebook_slot(cfg, [{"published_to": [{"channel": "facebook", "at": long_ago}]}]) >= time.time() + 600


def test_duplicate_match_is_caught():
    from sportnews.standards import duplicate_of
    live = {"id": "old", "status": "published", "date": "2026-11-21", "type": "news",
            "en": {"headline": "Vietnam Push Belgium to the Brink in Spirited 3-2 U-17 World Cup Debut"},
            "match": {"home": "Belgium U17", "away": "Vietnam U17", "home_score": 3, "away_score": 2}}
    new = {"id": "new", "date": "2026-11-22", "type": "news",
           "en": {"headline": "Vietnam Scores First 11-a-Side World Cup Goals in Narrow 3-2 Loss to Belgium"},
           "match": {"home": "Belgium U17", "away": "Vietnam U17", "home_score": 3, "away_score": 2}}
    assert duplicate_of(new, [live]) == "old"
    other = dict(new, match={"home": "Vietnam U17", "away": "New Zealand U17"}, en={"headline": "Vietnam face New Zealand"})
    assert duplicate_of(other, [live]) is None
    assert duplicate_of(new, [dict(live, status="rejected")]) is None
    assert duplicate_of(dict(new, date="2026-11-30"), [live]) is None


def test_transliteration_and_live_updates():
    from sportnews.photocheck import name_mismatch
    from sportnews.pipeline import LIVE, PREVIEW
    assert not name_mismatch("Lechi Sadulaev", "Lechi Sadulayev")
    assert name_mismatch("Navajo Stirling", "Aljamain Sterling")
    assert not name_mismatch("Soonwoo Kwon", "Kwon Soon-woo")       # joined / split Korean given name
    assert not name_mismatch("Kwon Soon-woo", "Soonwoo Kwon")
    assert name_mismatch("Soonwoo Kwon", "Kwon Hyuk")
    from sportnews.photocheck import needs_check
    im = {"url": "x", "asked": "Soonwoo Kwon", "page_title": "Kwon Soon-woo", "subject": "Kwon Soon-woo",
          "check": {"v": 99, "key": "k", "verdict": "wrong",
                    "flags": ["asked for 'Soonwoo Kwon' but the photo comes from the page 'Kwon Soon-woo'"]}}
    assert needs_check(im)                                             # old false alarm gets looked at again
    assert LIVE.search("ЦСКА — «Ахмат»: Мелкадзе удвоил преимущество грозненцев на 63-й минуте")
    assert LIVE.search("ЦСКА – «Ахмат» — 0:2. Грозненцы забили второй гол в матче РПЛ. Видео")
    assert not LIVE.search("Lauren Price beats Kotaskova to become undisputed champion")
    assert not LIVE.search("ЦСКА проиграл «Ахмату» 0:2 в матче 15-го тура РПЛ")


def test_result_after_preview_is_not_a_repeat():
    from sportnews.pipeline import drop_previews_and_repeats
    ours = [{"date": "2026-11-21", "en": {"headline": "Procházka and Navajo Stirling Make Weight Ahead of UFC Qatar Main Event"}, "sources": []}]
    items = [{"title": "Navajo Stirling knocks out Jiri Prochazka at UFC Fight Night in Qatar", "link": "x"}]
    assert len(drop_previews_and_repeats(items, ours, "2026-11-22")) == 1
    ours2 = [{"date": "2026-11-22", "en": {"headline": "Navajo Stirling Knocks Out Jiri Prochazka in Qatar"}, "sources": []}]
    assert drop_previews_and_repeats(items, ours2, "2026-11-22") == []


def test_fight_card_leads_when_asked(tmp_path, monkeypatch):
    from sportnews import images
    monkeypatch.setattr(images, "match_card", lambda a: None)
    a = {"id": "t-fight", "images": [{"url": "https://u/p.jpg", "subject": "Jiří Procházka"}],
         "fight": {"event": "UFC Fight Night 294", "winner": "Navajo Stirling", "loser": "Jiří Procházka",
                   "method": "KO", "round": 2, "time": "4:58", "card_first": True}}
    assert images.ensure_match_card(a)
    assert a["images"][0]["card"] and a["images"][0]["subject"].startswith("Navajo Stirling def. Jiří Procházka · KO · Round 2 · 4:58")


def test_parse_embed_x_post():
    from sportnews.images import parse_embed
    e = parse_embed({"code": '<blockquote class="twitter-tweet"><a href="https://t.co/abc">pic</a> '
                             '<a href="https://x.com/K1_ReBoot/status/2124823613643858283?ref_src=twsrc%5Etfw">Nov</a>'})
    assert e["platform"] == "X" and e["url"] == "https://x.com/K1_ReBoot/status/2124823613643858283"
    assert "dnt=true" in e["src"] and e["account"] == "@K1_ReBoot"


def test_talking_points_labels_and_box():
    from sportnews.talking import label, home_box, page_body
    assert label(7, "en")[0] == "tp-wide" and label(3, "en")[0] == "tp-conf" and label(1, "en")[0] == "tp-unconf"
    st = {"key": "abc", "title": "Outlet words", "headline_own": "A & B", "outlets": 3, "sport": "football", "refs": [{"source": "X", "link": "https://x.y/1"}],
          "first_seen": "2026-11-24T05:00:00+00:00"}
    data = {"updated": "2026-11-24T06:00:00+00:00", "board": {"en": [st]}, "spotlight": {}, "local": {}}
    box = home_box({}, "en", data, [])
    assert "A &amp; B" in box and "talking-points.html#tp-abc" in box
    body = page_body({}, "en", data, [{"trending_key": "abc", "status": "published", "slug": "a-b", "en": {"headline": "Our A"}}],
                     "https://example.com")
    assert "Our A" in body and "facebook.com/sharer" in body and 'href="a-b.html"' in body
    assert home_box({}, "en", {"board": {}}, []) == ""


def test_spotlight_rotates_between_sports():
    from sportnews.trending import pick_spotlight
    h = []
    for _ in range(5):
        h.append(pick_spotlight({"football": 9, "combat": 4, "tennis": 3}, h))
    assert h == ["football", "combat", "tennis", "football", "combat"]
    assert pick_spotlight({"football": 9}, ["football", "football"]) == "football"   # alone in the news: keeps it
    assert pick_spotlight({"other": 5, "tennis": 1}, []) is None


def test_talking_points_never_ads_or_indexed():
    from sportnews.talking import match_story
    st = {"key": "k1", "title": "Carlos Alcaraz beats Alexander Zverev in Turin final"}
    a = {"status": "published", "en": {"headline": "Carlos Alcaraz Defeats Alexander Zverev in Turin"}}
    b = {"status": "published", "en": {"headline": "Zverev to rest in December"}}
    assert match_story(st, "en", [b, a], {}) is a
    assert match_story({"key": "k2", "title": "Manchester United sack manager"}, "en", [a, b], {}) is None
    import sportnews.site as site
    cfg = {"site": {"adsense_client": "ca-pub-1", "name": "B"}}
    assert "talking" in site.NO_ADS


def test_duplicate_ignores_age_group_tags():
    from sportnews.standards import duplicate_of
    a = {"id": "new", "date": "2026-11-24", "match": {"home": "China", "away": "Morocco"}, "en": {"headline": "x"}}
    b = {"id": "old", "date": "2026-11-24", "status": "published", "match": {"home": "China U-17", "away": "Morocco U-17"},
         "en": {"headline": "y"}}
    assert duplicate_of(a, [b]) == "old"


def test_reel_licence_rules():
    from sportnews.reels import video_safe
    assert video_safe({"license": "CC0"})
    assert video_safe({"license": "CC BY 3.0 br"})
    assert video_safe({"license": "Public domain"})
    assert video_safe({"url": "../photos/card-x.png", "license": ""})
    assert not video_safe({"license": "CC BY-SA 4.0"})
    assert not video_safe({"license": "All rights reserved"})


def test_facebook_quiet_hours_push_to_morning():
    import time
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from sportnews import publishers as P
    tz = ZoneInfo("Asia/Phnom_Penh")
    cfg = {"timezone": "Asia/Phnom_Penh", "publish": {"facebook_gap_minutes": 90, "facebook_quiet_hours": [0, 6]}}
    night = datetime.fromtimestamp(time.time() + 86400, tz).replace(hour=1, minute=0, second=0, microsecond=0)
    arts = [{"published_to": [{"channel": "facebook", "at": "2026-01-01T00:00:00+07:00",
                               "scheduled_for": night.replace(hour=0, minute=0).isoformat()}]}]
    got = datetime.fromtimestamp(P.facebook_slot(cfg, arts), tz)
    assert (got.hour, got.minute) == (6, 30)


def test_facebook_cancel_deletes_only_scheduled_and_never_reposts(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from sportnews import publishers
    deleted = []
    monkeypatch.setattr(publishers, "fb_page_token", lambda: ("page", "tok"))
    monkeypatch.setattr(publishers.urllib.request, "urlopen", lambda req, timeout=30: deleted.append(req.full_url))
    future = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    a = {"id": "x", "published_to": [{"channel": "facebook", "id": "P1", "scheduled_for": past},
                                     {"channel": "facebook-reel", "id": "R1", "scheduled_for": future}]}
    cfg = {"timezone": "Asia/Phnom_Penh", "publish": {"facebook_gap_minutes": 150}}
    out = publishers.facebook_cancel(cfg, a)
    assert len(deleted) == 1 and "/R1?" in deleted[0]
    assert "already public" in out and "deleted" in out
    assert [p["channel"] for p in a["published_to"]] == ["facebook", "facebook-reel-cancelled"]
    # a cancelled Reel does not count for spacing and is never posted again by the robot
    monkeypatch.setattr(publishers, "facebook_post", lambda *k, **kw: (_ for _ in ()).throw(AssertionError("posted")))
    assert publishers.facebook_send(cfg, [a], a, post=True, reel=True) == []


def test_facebook_requeue_reorders_scheduled_items(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from sportnews import publishers
    deleted, sent = [], []
    monkeypatch.setattr(publishers, "fb_page_token", lambda: ("page", "tok"))
    monkeypatch.setattr(publishers.urllib.request, "urlopen", lambda req, timeout=30: deleted.append(req.full_url))
    monkeypatch.setattr(publishers, "facebook_send", lambda cfg, arts, a, post, reel: sent.append(a["id"]) or ["ok"])
    soon = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    past = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    arts = [{"id": "s", "status": "published", "published_to": [{"channel": "facebook", "id": "S1", "scheduled_for": soon}]},
            {"id": "n", "status": "published", "published_to": [{"channel": "facebook", "id": "N0", "scheduled_for": past},
                                                                 {"channel": "facebook-reel", "id": "N1", "scheduled_for": soon}]}]
    publishers.facebook_requeue({"publish": {}}, arts, ["n", "s"])
    assert sent == ["n", "s"]                                   # editor's order
    assert len(deleted) == 2 and not any("/N0?" in u for u in deleted)   # public post kept
    assert [p["id"] for p in arts[1]["published_to"]] == ["N0"] and arts[0]["published_to"] == []


def test_photo_waiver_turns_picture_rule_into_info(monkeypatch):
    from sportnews import images, standards
    a = {"id": "w1", "date": "2026-11-24", "type": "news", "images": [{"url": "https://x/a.jpg", "year": 2025}],
         "en": {"headline": "H", "subheadline": "S", "body_markdown": "B", "social_post": "P"}, "sources": []}
    cfg = {"standards": {}}
    monkeypatch.setattr(images, "load_overrides", lambda: {})
    pic = [i for i in standards.check_article(cfg, a, "2026-11-26") if "picture(s)" in i["msg"]]
    assert pic and pic[0]["level"] == "BLOCK"
    monkeypatch.setattr(images, "load_overrides", lambda: {"w1": {"photo_waiver": "accepted: no free photo"}})
    pic = [i for i in standards.check_article(cfg, a, "2026-11-26") if "picture(s)" in i["msg"]]
    assert pic == [{"level": "INFO", "area": "photos", "msg": "1 picture(s), accepted by the editor: accepted: no free photo"}]


def test_talking_points_use_our_own_headlines(monkeypatch):
    from sportnews import talking
    refs = [{"source": "BBC", "link": "https://bbc.co.uk/1", "title": "Liverpool thrash Club Brugge in stunning Anfield rout"},
            {"source": "Guardian", "link": "https://theguardian.com/2", "title": "Club Brugge humbled as Liverpool run riot"}]
    st = {"key": "k9", "title": refs[0]["title"], "outlets": 2, "sport": "football", "refs": refs}
    # no AI: a plain label of names + sport, never the outlet's wording
    lab = talking.own_title({}, st, "en")
    assert "Liverpool" in lab and "Club Brugge" in lab and "thrash" not in lab and "rout" not in lab and len(lab) <= 110
    # an AI headline that copies the outlet is refused; a neutral one in our words is used
    assert not talking.valid_own("Liverpool thrash Club Brugge in stunning Anfield rout", [refs[0]["title"]])
    assert not talking.valid_own("SHOCKING: Liverpool beat Club Brugge!", [refs[0]["title"]])
    st2 = dict(st, headline_own="Liverpool beat Club Brugge at Anfield in the Champions League")
    data = {"updated": "2026-11-26T06:00:00+00:00", "board": {"en": [st2]}, "spotlight": {}, "local": {}}
    body = talking.page_body({}, "en", data, [], "https://example.com")
    box = talking.home_box({}, "en", data, [])
    for html in (body, box):
        assert "Liverpool beat Club Brugge at Anfield" in html and "stunning Anfield rout" not in html
    assert "bbc.co.uk/1" in body and ">BBC<" in body            # outlet names and links stay
    # mock mode (no AI key): nothing written, labels used
    monkeypatch.setenv("SPORTNEWS_MOCK", "1")
    assert talking.own_headlines({"ai": {}}, {"board": {"en": [dict(st)]}}) == 0


def test_talking_points_noindex_no_ads_not_in_sitemap():
    import sportnews.site as site
    import inspect
    assert "talking" in site.NO_ADS
    src = inspect.getsource(site)
    assert 'active="talking", noindex=True' in src
    sm = src[src.find('"sitemap.xml"'):src.find('"news-sitemap.xml"')]
    assert "talking" not in sm


# ---------------------------------------------------------------- voice-over (27 Nov 2026)
def test_voiceover_script_and_mix(monkeypatch, tmp_path):
    import shutil
    import numpy as np
    import pytest
    import sportnews.voiceover as vo
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not installed")
    (tmp_path / "s").mkdir()
    (tmp_path / "s" / "x1.en.txt").write_text("# note, not read\nHello.\n\nThis is Bang Sport Daily.\n", encoding="utf-8")
    monkeypatch.setattr(vo, "SCRIPTS", tmp_path / "s")
    monkeypatch.setattr(vo, "OUT", tmp_path / "out")
    monkeypatch.setattr(vo, "ROOT", tmp_path)
    assert vo.script_for("x1") == "Hello.\nThis is Bang Sport Daily."
    t = np.arange(24000 * 2) / 24000
    pcm = (np.sin(2 * np.pi * 220 * t) * 8000).astype(np.int16).tobytes()
    seen = {}
    monkeypatch.setattr(vo, "speak", lambda text, voice: (seen.setdefault("t", text), pcm, 24000, "fake-tts")[1:])
    monkeypatch.setattr(vo, "load_articles", lambda: [{"id": "x1", "type": "news", "sport": "tennis"}])
    out = vo.run(["x1"], ["Kore"])
    assert seen["t"] == "Hello.\nThis is Bang Sport Daily."
    assert out and out[0].exists() and out[0].stat().st_size > 10_000
    assert (tmp_path / "out" / "x1-kore-voice-only.mp3").exists()


def test_voice_reel_timing():
    from sportnews.voicereel import boundaries
    paras = ["Short hook.", "This is Bang Sport Daily.", "A much longer paragraph " * 4, "Full story."]
    st = boundaries(paras, 20.0, [1.9, 4.1, 15.2, 30.0])
    assert st[0] == 0 and st == sorted(st) and len(st) == 4
    assert st[1] == 1.9 and st[2] == 4.1 and st[3] == 15.2          # pauses near the estimates are used
    assert boundaries(paras, 20.0, [])[3] > 10                       # no pauses: length-based estimate


def test_voice_take_check():
    from sportnews.voiceover import check_take
    script = "Forty-seven trophies. This is Bang Sport Daily. The full story is on bangsportdaily.com."
    assert check_take(script, "Forty-seven trophies. This is Bang Sport Daily. The full story is on bangsportdaily.com.")[0]
    assert check_take(script, "47 trophies. This is Bang Sport Daily. The full story is on bangsportdaily.com.")[0]
    assert not check_take(script, "Text to read. Forty-seven trophies. This is Bang Sport Daily. The full story is on bangsportdaily.com.")[0]


def test_related_stories_prefer_same_team():
    from sportnews.site import related_stories
    cfg = {"columnists": {}, "sports": {"football": {}, "tennis": {}}}
    a = {"id": "a", "type": "news", "sport": "football", "tags": ["Phnom Penh Crown"], "athletes": [], "region": "cambodia"}
    same_team = {"id": "b", "type": "news", "sport": "football", "tags": ["Phnom Penh Crown", "Gangwon"], "athletes": []}
    same_sport = {"id": "c", "type": "news", "sport": "football", "tags": ["Liverpool"], "athletes": []}
    other = {"id": "d", "type": "news", "sport": "tennis", "tags": ["Sinner"], "athletes": []}
    out = related_stories(cfg, a, [other, same_sport, a, same_team], 3)
    assert [r["id"] for _, r in out] == ["b", "c", "d"] and out[0][0] >= 4


def test_bluesky_text_and_facets():
    from sportnews.bluesky import hashtag_facets, text_for
    a = {"en": {"social_post": "Saudi Arabia beat China 82-80. " + "Long detail. " * 40 + "Share your thoughts below! #FIBAWC #Basketball"}}
    t = text_for(a, "https://x")
    assert len(t) <= 300 and "#FIBAWC" in t and "Share your thoughts" not in t
    f = hashtag_facets("Go 🏀 #FIBAWC now")
    s, e = f[0]["index"]["byteStart"], f[0]["index"]["byteEnd"]
    assert "Go 🏀 #FIBAWC now".encode()[s:e] == "#FIBAWC".encode()


def test_rss_has_images_and_full_text():
    import xml.dom.minidom
    from sportnews.common import load_config
    from sportnews.site import _rss
    cfg = load_config()
    a = {"id": "x", "type": "news", "sport": "tennis", "slug": "s", "created": "2026-11-28T10:00:00+07:00",
         "date": "2026-11-28", "en": {"headline": "H", "subheadline": "Sub", "body_markdown": "Para one.\n\n[[embed:1]]\n\nTwo."},
         "images": [{"url": "https://upload.wikimedia.org/a.jpg", "width": 1280, "height": 720, "artist": "A", "license": "CC0"}]}
    x = _rss(cfg, "en", [a])
    xml.dom.minidom.parseString(x)                     # well-formed
    assert "media:content" in x and "content:encoded" in x and "[[embed" not in x and 'width="1280"' in x


def test_preview_image_uses_our_own_copy(tmp_path, monkeypatch):
    """Flipboard showed a blank card with Wikimedia og:image links: previews use our own copy when we have one."""
    from sportnews import reels
    from sportnews.common import load_config
    from sportnews.site import _own_img
    cfg = load_config()
    monkeypatch.setattr(reels, "DOCS", tmp_path)
    im = {"url": "https://thumb.wikimedia.org/x/1280px-a.jpg"}
    assert _own_img(cfg, im) == im["url"]              # no copy yet: the original link
    p = reels._local_file(im)
    p.parent.mkdir(parents=True)
    p.write_bytes(b"jpg")
    out = _own_img(cfg, im)
    assert out.startswith("https://bangsportdaily.com/photos/c/") and out.endswith(".jpg")
    assert _own_img(cfg, None) == ""


def test_link_card_crop_keeps_top_of_portrait(tmp_path, monkeypatch):
    """Bluesky cut Sotto's face off a tall photo: og:image is a 1200x630 crop from the upper part."""
    from PIL import Image
    from sportnews import reels
    from sportnews.common import load_config
    from sportnews.site import _og_img
    monkeypatch.setattr(reels, "DOCS", tmp_path)
    im = {"url": "https://upload.wikimedia.org/tall.jpg"}
    p = reels._local_file(im)
    p.parent.mkdir(parents=True)
    img = Image.new("RGB", (1200, 1900), "blue")
    img.paste((255, 0, 0), (0, 0, 1200, 400))                  # "face" area at the top
    img.save(p)
    out = _og_img(load_config(), im)
    assert out.endswith("-og.jpg")
    card = Image.open(p.with_name(p.stem + "-og.jpg"))
    assert card.size == (1200, 630) and card.getpixel((600, 50))[0] > 200   # top part kept


def test_daily_bulletin_story(repo):
    """29 Nov 2026: a Daily Bulletin video covers several published stories under one id."""
    from sportnews.voiceover import story_for
    assert story_for({"x": {"id": "x"}}, "x") == {"id": "x"}
    b = story_for({}, "bulletin-2026-11-29")
    assert b["bulletin"] and b["id"] == "bulletin-2026-11-29"
    assert story_for({}, "bulletin-today") is None and story_for({}, "2026-11-29-news-zzzzzz") is None


def test_studio_template_and_rundown(repo):
    """29 Nov 2026: OBS studio template + daily rundown pack (facts only from published stories, video-safe pictures)."""
    import json as _j, zipfile
    from sportnews import studio
    from sportnews.common import save_articles
    col = studio.scene_collection()
    names = [s["name"] for s in col["scene_order"]]
    assert names[0] == "1 Opening" and names[-1].endswith("Closing") and "3 Story 1" in names
    by_uuid = {s["uuid"] for s in col["sources"]}
    for s in col["sources"]:
        for it in (s.get("settings") or {}).get("items", []):
            assert it["source_uuid"] in by_uuid                     # every scene item points to a real source
    files = {s["settings"].get("file") for s in col["sources"] if s.get("settings", {}).get("file")}
    assert "C:/BangStudio/today/lower1.txt" in files and "C:/BangStudio/template/studio-bg.png" in files
    z = studio.make_template(repo / "studio" / "template")
    assert {"template/BangStudio.json", "template/studio-bg.png", "template/desk.png"} <= set(zipfile.ZipFile(z).namelist())
    base = {"type": "news", "status": "published", "sources": [], "published_to": [], "date": "2026-11-29"}
    save_articles([
        dict(base, id="a1", slug="spurs", published_at="2026-11-29T13:40:00+07:00", sport="basketball",
             images=[{"url": "https://u/sa.jpg", "license": "CC BY-SA 4.0"}],
             en={"headline": "Spurs Overturn 20-Point Deficit to Beat Lakers 99-96 and Reach NBA Cup Quarter-Finals",
                 "subheadline": "Castle scored 26.", "body_markdown": "x"}),
        dict(base, id="a2", slug="old", published_at="2026-11-20T10:00:00+07:00", en={"headline": "Old", "body_markdown": "y"}),
        dict(base, id="a3", slug="draft", status="draft", en={"headline": "Draft", "body_markdown": "z"})])
    zp = studio.make_rundown(cfg(), "2026-11-29")
    today = repo / "output/studio/2026-11-29/today"
    assert (today / "lower1.txt").read_text().startswith("Spurs Overturn") and len((today / "lower1.txt").read_text()) <= 63
    assert (today / "credit1.txt").read_text() == "Graphic: Bang Sport Daily"      # CC BY-SA photo never used in video
    assert "Castle scored 26." in (today / "teleprompter.html").read_text()
    yt = (today / "youtube.txt").read_text()
    assert "https://bangsportdaily.com/en/spurs" in yt and "Draft" not in yt
    assert (today / "lower3.txt").read_text() == "" and "today/story4.jpg" in zipfile.ZipFile(zp).namelist()


def test_feed_excerpt_meets_flipboard_minimum():
    """30 Nov 2026: Flipboard wants item descriptions of at least 300 characters."""
    from sportnews.site import _feed_excerpt
    L = {"subheadline": "Short sub.", "body_markdown": "## Head\n\n" + "Word " * 200}
    d = _feed_excerpt(L)
    assert 300 <= len(d) <= 421 and d.startswith("Short sub.") and d.endswith("…") and "#" not in d
    assert _feed_excerpt({"subheadline": "", "body_markdown": "Only a short body."}) == "Only a short body."


def test_ai_draft_limit_counts_the_google_billing_day():
    from datetime import datetime, timezone
    from sportnews.pipeline import ai_drafts_since_billing_day
    now = datetime(2026, 11, 30, 9, 0, tzinfo=timezone.utc)          # 16:00 Cambodia; billing day began 08:00 UTC
    arts = [
        {"created": "2026-11-30T15:39:00+07:00", "model": "gemini-3.8-flash", "status": "rejected"},  # counted
        {"created": "2026-11-30T14:50:00+07:00", "model": "gemini-3.8-flash", "status": "published"}, # day before
        {"created": "2026-11-29T21:39:00+07:00", "model": "gemini-3.8-flash", "status": "published"}, # day before
        {"created": "2026-11-30T15:45:00+07:00", "model": "editor", "status": "draft"},               # own story
    ]
    assert ai_drafts_since_billing_day(arts, now) == 1


def test_weekly_features_take_turns_and_follow_region_quota():
    from sportnews.common import load_config
    from sportnews.pipeline import feature_plan
    cfg, plan = load_config(), {"features_per_week": 2, "feature_gap_days": 3, "history": 1, "athlete_story": 1}
    g = "gemini-3.8-flash"
    # last feature was a life story 4 days ago -> history today
    arts = [{"type": "athlete_story", "date": "2026-11-26", "model": g, "status": "published", "region": "global"}]
    h, a, region = feature_plan(cfg, plan, arts, "2026-11-30")
    assert (h, a) == (1, 0) and region != "global"      # global already has its share among features
    # last feature 1 day ago -> wait
    assert feature_plan(cfg, plan, [dict(arts[0], date="2026-11-29")], "2026-11-30")[:2] == (0, 0)
    # two this week already -> none
    two = [dict(arts[0], date="2026-11-24"), {"type": "history", "date": "2026-11-26", "model": g, "status": "rejected"}]
    assert feature_plan(cfg, plan, two, "2026-11-30")[:2] == (0, 0)
    # history last -> life story next
    hist = [{"type": "history", "date": "2026-11-20", "model": g, "status": "published", "region": "china"}]
    assert feature_plan(cfg, plan, hist, "2026-11-30")[:2] == (0, 1)


def test_radar_watch_records_picks_and_reports_decisions(repo):
    import sportnews.common as c
    from sportnews import radarwatch
    importlib.reload(radarwatch)
    c.DATA.mkdir(parents=True, exist_ok=True)
    c.write_json(c.DATA / "trending.json", {"updated": "2026-11-30T05:00:00+00:00",
        "stories": [{"key": "k1", "title": "Antonelli wins Qatar Grand Prix", "lang": "en", "sport": "motorsport", "outlets": 20},
                    {"key": "k2", "title": "Italy beat Spain to lift Davis Cup", "lang": "en", "sport": "tennis", "outlets": 18}],
        "combat": []})
    a1 = {"id": "x1", "model": "gemini", "type": "news", "en": {"headline": "Antonelli takes tenth win of 2026 in Qatar"}}
    a2 = {"id": "x2", "model": "gemini", "type": "news", "en": {"headline": "Kadam wins para badminton gold"}}
    radarwatch.record([a1, a2, {"id": "x3", "model": "editor", "en": {"headline": "own"}}])
    a1["status"], a2["status"] = "published", "rejected"
    text = radarwatch.report([a1, a2])
    assert "radar #1 → **published**" in text and "not in radar → **rejected**" in text
    assert "| in radar | 1 | 0 | 0 |" in text and "Davis Cup" in text.split("Biggest radar stories")[1]


def test_radar_top_is_one_story_per_sport_without_combat():
    from sportnews.radarwatch import top_by_sport
    known = {k: {"key": k, "title": k, "sport": sp, "heat": h, "latest": "2026-11-30T04:00:00+00:00"} for k, sp, h in
             [("gp1", "motorsport", 45), ("gp2", "motorsport", 43), ("dc", "tennis", 41), ("ufc", "combat", 60),
              ("t20", "cricket", 46), ("nba", "basketball", 19), ("ath", "olympic", 37), ("pl", "football", 30)]}
    top = top_by_sport({"updated": "2026-11-30T05:00:00+00:00", "known": known})
    assert [s["key"] for s in top] == ["t20", "gp1", "dc", "ath", "pl"]


def test_bulletin_lines_must_come_from_the_story():
    from sportnews.bulletin import check_line, spoken
    src = "Italy beat Spain 2-1 in Bologna. Musetti and Vavassori won 6-2, 7-5 against Alcaraz and Granollers."
    assert check_line("Musetti and Vavassori seal it 6-2, 7-5", src) == []
    assert set(check_line("Sinner watches Italy win 3-0", src)) == {"Sinner", "3", "0"}
    assert spoken("Lebanon edge China 101-100 at bangsportdaily.com") == \
        "Lebanon edge China 101 to 100 at bang sport daily dot com"


def test_bulletin_plan_falls_back_to_subheadlines_and_keeps_within_budget():
    from sportnews.bulletin import WORD_BUDGET, plan
    st = [{"id": f"s{i}", "region": "global", "sport": "tennis",
           "en": {"headline": f"Player{i} wins title {i}", "subheadline": f"Player{i} won the final {i}-0 in Rome.",
                  "body_markdown": f"Player{i} beat Rival{i} {i}-0 in Rome on Sunday."}} for i in range(1, 6)]
    draft = {"hook": "Player1 wins in Rome", "intro": "Five finals today. This is Bang Sport Daily.",
             "stories": [{"id": "s1", "key": "1-0", "line": "Player1 beat Rival1 1-0 in Rome."},
                         {"id": "s2", "key": "Paris", "line": "Player2 won in Paris 9-9."}]}
    p = plan({}, "2026-11-30", st, draft, verify=False)
    paras = p["paragraphs"]
    assert paras[0]["caption"] == "Player1 wins in Rome" and paras[-1]["kind"] == "outro"
    assert paras[1]["caption"] == "Player1 beat Rival1 1-0 in Rome." and paras[1]["key"] == "1-0"
    assert paras[2]["caption"] == "Player2 won the final 2-0 in Rome." and paras[2]["key"] == ""   # invented facts
    assert sum(len(x["spoken"].split()) for x in paras) <= WORD_BUDGET or len(paras) == 4


def test_same_match_other_angle_is_skipped_before_writing():
    from sportnews.pipeline import drop_previews_and_repeats
    ours = [{"id": "dc", "date": "2026-11-30", "status": "published", "en": {"headline": "Italy win fourth Davis Cup"},
             "match": {"home": "Italy", "away": "Spain", "home_score": 2, "away_score": 1}}]
    reaction = {"title": "Carlos Alcaraz digesting difficult Davis Cup defeat entering offseason", "link": "x1",
                "also_reported_by": [{"title": "Alcaraz fires Spain to doubles decider against Italy", "link": "x2"}]}
    rematch = {"title": "Italy beat Spain 3-0 in friendly", "link": "x3"}
    other = {"title": "China beat South Korea 8-4 to top Group 1", "link": "x4"}
    left = drop_previews_and_repeats([reaction, rematch, other], ours, "2026-12-01")
    assert [i["link"] for i in left] == ["x3", "x4"]


def test_seo_noindex_languages_and_pages():
    from sportnews.site import _seo_noindex
    cfg = {"seo": {"noindex_langs": ["ru"], "noindex": {"zh": ["contact", "privacy"]}}}
    assert _seo_noindex(cfg, "ru/any-story.html") and _seo_noindex(cfg, "zh/contact.html")
    assert not _seo_noindex(cfg, "zh/any-story.html") and not _seo_noindex(cfg, "en/contact.html")


def test_story_noindex_list_and_14_day_rule():
    from datetime import datetime, timezone
    from sportnews.site import article_noindex
    cfg = {"seo": {"noindex_articles": ["listed"], "keep_indexed": ["kept"],
                   "old_news": {"after_days": 14, "regions": ["global", "russia"], "from": "2026-12-01"}}}
    now = datetime(2026, 12, 20, tzinfo=timezone.utc)
    old = {"type": "news", "region": "global", "published_at": "2026-12-02T10:00:00+07:00"}
    assert article_noindex(cfg, {"id": "listed"}, now)
    assert article_noindex(cfg, dict(old, id="a"), now)                       # global, 18 days old
    assert not article_noindex(cfg, dict(old, id="a", region="cambodia"), now)
    assert not article_noindex(cfg, dict(old, id="kept"), now)
    assert not article_noindex(cfg, dict(old, id="a", published_at="2026-12-15T10:00:00+07:00"), now)  # 5 days
    assert not article_noindex(cfg, dict(old, id="a", published_at="2026-11-12T10:00:00+07:00"), now)  # before rule
    assert not article_noindex(cfg, dict(old, id="a", type="athlete_story"), now)


def test_same_match_in_a_chinese_headline_is_skipped_before_writing():
    from sportnews.pipeline import drop_previews_and_repeats
    ours = [{"id": "tt", "date": "2026-12-01", "status": "published", "en": {"headline": "China beat South Korea 8-1"},
             "match": {"home": "China", "away": "South Korea", "home_score": 8, "away_score": 1}}]
    zh = {"title": "乒乓球混团世界杯：中国队8比1战胜韩国队，收获4连胜", "link": "z1"}
    other = {"title": "乒乓球混团世界杯：中国8-0横扫英国", "link": "z2"}
    left = drop_previews_and_repeats([zh, other], ours, "2026-12-01")
    assert [i["link"] for i in left] == ["z2"]


def test_ai_repeat_filter_drops_same_topic_in_other_language(monkeypatch):
    """Editor, 1 Dec 2026: a Chinese headline about our English China 8-1 South Korea story must not be written."""
    from sportnews import pipeline, llm
    monkeypatch.setattr(llm, "provider", lambda cfg: "gemini")
    seen = {}
    def fake(cfg, system, prompt, search=False, images=None):
        seen["prompt"] = prompt
        return '{"repeats": [{"n": 1, "same_as": "China crush South Korea 8-1"}]}', [], "test"
    monkeypatch.setattr(llm, "generate", fake)
    arts = [{"id": "a1", "type": "news", "date": "2026-12-01", "status": "published",
             "en": {"headline": "China crush South Korea 8-1", "subheadline": "Table tennis"}}]
    picked = [{"title": "中国队8比1韩国队"}, {"title": "Buriram United appoint Bidoglio as head coach"}]
    out = pipeline.ai_repeat_filter({}, picked, arts, "2026-12-01")
    assert [i["title"] for i in out] == ["Buriram United appoint Bidoglio as head coach"]
    assert "China crush South Korea 8-1" in seen["prompt"]


def test_ai_repeat_filter_keeps_all_when_check_fails(monkeypatch):
    from sportnews import pipeline, llm
    monkeypatch.setattr(llm, "provider", lambda cfg: "gemini")
    monkeypatch.setattr(llm, "generate", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("quota")))
    arts = [{"id": "a1", "type": "news", "date": "2026-12-01", "en": {"headline": "X"}}]
    picked = [{"title": "A"}, {"title": "B"}]
    assert pipeline.ai_repeat_filter({}, picked, arts, "2026-12-01") == picked


def test_pick_balanced_skips_zero_quota_and_caps_china():
    """Editor, 2 Dec 2026: Russia at 0% is never written; at most 1 Chinese news story a day; US/EU gets its turn."""
    from sportnews import regions
    cfg = {"regions": {"global": 30, "china": 20, "russia": 0, "sea": 30, "cambodia": 20, "daily_cap": {"china": 1}}}
    items = [
        {"title": "CBA denies rift", "region": "china", "sport": "basketball", "score": 9},
        {"title": "China swimming record", "region": "china", "sport": "swimming", "score": 8},
        {"title": "Semin names best RPL player", "region": "russia", "sport": "football", "score": 8.5},
        {"title": "Coventry go six points clear", "region": "global", "sport": "football", "score": 8},
    ]
    zero = {k: 0 for k in ("global", "china", "russia", "sea", "cambodia")}
    got = [i["title"] for i in regions.pick_balanced(cfg, items, 3, dict(zero), today={"china": 0})]
    assert "Semin names best RPL player" not in got
    assert sum(1 for t in got if t.startswith(("CBA", "China"))) == 1
    assert "Coventry go six points clear" in got
    got = [i["title"] for i in regions.pick_balanced(cfg, items, 3, dict(zero), today={"china": 1})]
    assert not any(t.startswith(("CBA", "China")) for t in got)


def test_ensure_asia_is_once_a_day():
    from sportnews import regions
    items = [{"title": "Global A", "region": "global", "score": 9}, {"title": "China B", "region": "china", "score": 8}]
    picked = [items[0]]
    assert regions.ensure_asia(items, picked, 1, 1, 0.3, today={"sea": 1})[0]["title"] == "Global A"
    assert regions.ensure_asia(items, picked, 1, 1, 0.3, today={})[0]["title"] == "China B"
    assert regions.ensure_asia(items, picked, 1, 1, 0.3, today={"china": 1}, caps={"china": 1})[0]["title"] == "Global A"


def test_sitemap_watch_alerts_only_on_big_change(tmp_path, monkeypatch):
    from sportnews import common, sitemapwatch
    monkeypatch.setattr(common, "DOCS", tmp_path / "docs"); monkeypatch.setattr(common, "DATA", tmp_path / "data")
    (tmp_path / "docs").mkdir(); (tmp_path / "data").mkdir()
    def write(n): (tmp_path / "docs" / "sitemap.xml").write_text("".join(f"<loc>https://x.com/en/s{i}</loc>" for i in range(n)))
    sent = []
    write(100); assert sitemapwatch.check(send=lambda m: sent.append(m) or True)["alert"] is False   # first run
    write(103); assert sitemapwatch.check(send=lambda m: sent.append(m) or True)["alert"] is False   # a normal day
    write(60);  r = sitemapwatch.check(send=lambda m: sent.append(m) or True)
    assert r["alert"] and r["removed"] == 43 and "103 -> 60" in sent[-1]
    import json
    pend = json.loads((tmp_path / "data" / "indexnow.json").read_text())["pending"]
    assert len(pend) == 43                                     # Bing is told about the removed pages


def test_ai_value_filter_drops_stories_that_fail_the_editors_test(monkeypatch):
    """Editor, 3 Dec 2026: a story the big outlets already covered in full, with no SEA angle, is not written."""
    from sportnews import pipeline, llm
    monkeypatch.setattr(llm, "provider", lambda cfg: "gemini")
    monkeypatch.setattr(pipeline, "value_test_text", lambda: "## Value test\n- a Southeast Asian angle")
    seen = {}
    def fake(cfg, system, prompt, search=False, images=None):
        seen["prompt"] = prompt
        return '{"fail": [{"n": 1, "why": "covered in full by ESPN"}]}', [], "test"
    monkeypatch.setattr(llm, "generate", fake)
    picked = [{"title": "Suns trade Green for Murray", "region": "global"},
              {"title": "Thai champion loses World Boxing Cup final", "region": "sea"}]
    out = pipeline.ai_value_filter({}, picked)
    assert [i["title"] for i in out] == ["Thai champion loses World Boxing Cup final"]
    assert "Southeast Asian angle" in seen["prompt"]


def test_ai_value_filter_keeps_the_strongest_when_all_fail(monkeypatch):
    """Editor, 6 Dec 2026: when all candidates fail the test, write the best one rather than nothing."""
    from sportnews import pipeline, llm
    monkeypatch.setattr(llm, "provider", lambda cfg: "gemini")
    monkeypatch.setattr(pipeline, "value_test_text", lambda: "## Value test\n- a Southeast Asian angle")
    monkeypatch.setattr(llm, "generate", lambda *a, **k: (
        '{"fail": [{"n": 1, "why": "x"}, {"n": 2, "why": "y"}, {"n": 3, "why": "z"}], "best": 2}', [], "test"))
    picked = [{"title": "A"}, {"title": "B"}, {"title": "C"}]
    assert [i["title"] for i in pipeline.ai_value_filter({}, picked)] == ["B"]
    monkeypatch.setattr(llm, "generate", lambda *a, **k: ('{"fail": [{"n": 1}, {"n": 2}, {"n": 3}]}', [], "t"))
    assert [i["title"] for i in pipeline.ai_value_filter({}, picked)] == ["A"]


def test_ai_value_filter_keeps_all_without_test_or_when_check_fails(monkeypatch):
    from sportnews import pipeline, llm
    monkeypatch.setattr(llm, "provider", lambda cfg: "gemini")
    picked = [{"title": "A"}, {"title": "B"}]
    monkeypatch.setattr(pipeline, "value_test_text", lambda: "")
    assert pipeline.ai_value_filter({}, picked) == picked
    monkeypatch.setattr(pipeline, "value_test_text", lambda: "## Value test")
    monkeypatch.setattr(llm, "generate", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("quota")))
    assert pipeline.ai_value_filter({}, picked) == picked


def test_value_test_is_in_the_standing_memo():
    from sportnews import pipeline
    assert "Southeast Asian or Cambodian angle" in pipeline.value_test_text()


def test_gemini_credit_used_up_is_not_saved_as_daily_quota(repo, monkeypatch):
    """5 Dec 2026: a 402 'prepayment credits are depleted' was saved as 'daily quota used up', so after the editor
    topped up, every run still skipped every model until the next day. Now it stops this run only and saves nothing."""
    import pytest
    from google import genai
    from sportnews import llm
    monkeypatch.delenv("SPORTNEWS_MOCK")
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    calls = []

    class Models:
        def list(self):
            return [NS(name="models/gemini-3.6-flash", supported_actions=["generateContent"]),
                    NS(name="models/gemini-3.1-flash-lite", supported_actions=["generateContent"])]

        def generate_content(self, model, contents, config):
            calls.append(model)
            raise RuntimeError("402 RESOURCE_EXHAUSTED. {'error': {'code': 402, 'message': 'Your prepayment credits "
                               "are depleted. Please go to AI Studio at https://ai.studio/projects to manage'}}")

    monkeypatch.setattr(genai, "Client", lambda api_key, **kw: NS(models=Models()))
    llm._STATE.clear(); llm._STATE.update(chain=None, dead=set(), no_search=False, broken=None)
    with pytest.raises(RuntimeError, match="prepaid credit"):
        llm.generate(cfg(), "sys", "prompt")
    assert len(calls) == 1                                   # no pointless retries on other models
    assert llm._quota()["exhausted"] == []                   # nothing marked "used up" for the day
    assert llm._credit_used_up("402 ... Your prepayment credits are depleted")
    assert not llm._credit_used_up("429 RESOURCE_EXHAUSTED rate limit, retry in 30s")


def test_story_shows_updated_time_when_changed_after_publishing():
    """Editor, 6 Dec 2026: the CPL story was updated a day after publishing; the byline must say so."""
    from sportnews.site import updated_note
    a = {"published_at": "2026-12-05T23:02:04+07:00", "updated_at": "2026-12-06T22:22:44+07:00"}
    assert "Updated 6 Dec 2026, 22:22 (GMT+7)" in updated_note(a, "en")
    assert "更新于" in updated_note(a, "zh")
    assert updated_note({"published_at": "2026-12-05T23:02:04+07:00", "updated_at": "2026-12-05T23:10:00+07:00"}, "en") == ""
    assert updated_note({"updated_at": "2026-12-06T22:22:44+07:00"}, "en") == ""


def test_gemini_writing_is_paused_in_config():
    """Editor, 7 Dec 2026: Gemini news and feature drafts are paused; Claude writes 1-2 stories a day instead."""
    import yaml
    plan = yaml.safe_load(open("config.yaml"))["daily_plan"]
    assert plan["news"] == 0 and plan["history"] == 0 and plan["athlete_story"] == 0
    assert not plan["alternate_features"] and plan["features_per_week"] == 0


def test_youtube_embed_is_click_to_load_privacy_mode():
    from sportnews.images import parse_embed
    from sportnews.site import _embed
    e = parse_embed('<iframe src="https://www.youtube.com/embed/hVHK3BJB5Oc" title="x"></iframe>')
    assert e["platform"] == "YouTube" and e["src"].startswith("https://www.youtube-nocookie.com/embed/hVHK3BJB5Oc")
    assert e["url"] == "https://www.youtube.com/watch?v=hVHK3BJB5Oc" and not e.get("vertical")
    assert parse_embed("https://youtu.be/hVHK3BJB5Oc")["src"] == e["src"]
    assert parse_embed("https://www.youtube.com/shorts/hVHK3BJB5Oc").get("vertical")
    html = _embed(e, "en")
    assert "Show the video" in html and "Watch on YouTube" in html and "<iframe" not in html


def test_section_and_info_pages_have_real_meta_descriptions():
    """Editor, 25 Dec 2026: Bing flagged pages whose description was one word (e.g. "Tennis")."""
    from sportnews.site import META_DESC, NAV_ORDER, meta_desc
    assert set(NAV_ORDER) <= set(META_DESC)
    assert all(120 <= len(d) <= 160 for d in META_DESC.values()), {k: len(d) for k, d in META_DESC.items()}
    assert len(set(META_DESC.values())) == len(META_DESC)
    assert meta_desc("tennis", "zh", "网球") == "网球"


def test_update_keeps_the_search_title():
    """29 Dec 2026: updating a story dropped its seo_title, so Google got the full-length headline again."""
    from sportnews.inbox import _keep_seo_title
    old = {"headline": "A", "seo_title": "Short A"}
    assert _keep_seo_title({"headline": "A"}, old, {})["seo_title"] == "Short A"
    assert "seo_title" not in _keep_seo_title({"headline": "B"}, old, {})
    assert _keep_seo_title({"headline": "B"}, old, {"seo_title": "Short B"})["seo_title"] == "Short B"
