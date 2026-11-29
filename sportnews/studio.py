"""Bang Sport Daily studio (editor, 29 Nov 2026): the editor reads the day's news on camera in OBS Studio.

Two parts:
1) make_template(): the studio itself, made once. Our own artwork (studio background, desk, lower-third bar, logo,
   opening and closing cards, photo frame) and an OBS scene collection that uses them. Everything lives in
   C:/BangStudio/ on the editor's laptop: template/ (this) and today/ (the daily rundown pack).
2) make_rundown(): the daily pack for today/: the presenter's script (facts only from published stories) as a
   teleprompter page, the lower-third lines OBS reads from text files, one video-safe picture per story with its
   credit, and the YouTube title/description. Nothing is posted: the editor records, edits and uploads.

The laptop is modest (i5-7300HQ, Intel HD 630), so the scenes are still images + cameras with a chroma key
(green screen): no AI background removal, no video backgrounds. Record at 720p/1080p 30 fps with QuickSync.
"""
from __future__ import annotations

import html
import json
import logging
import re
import shutil
import uuid
import zipfile
from pathlib import Path

from .common import ROOT

log = logging.getLogger("sportnews")

STUDIO = ROOT / "studio"
TEMPLATE = STUDIO / "template"
BASE = "C:/BangStudio"                 # where the editor unzips both packs (see studio/README.md)
W, H = 1920, 1080
NAVY, NAVY2, RED, WHITE = (12, 24, 52), (22, 52, 104), (225, 6, 0), (255, 255, 255)
STORIES = 4                            # editor's rule: the best 4 stories a day


def _font(size: int, head: bool = True):
    from .reels import _font as f
    return f(size, head)


# ------------------------------------------------------------------ 1 · the template (our own artwork)
def _studio_bg(screen: bool = True):
    """A newsroom set: navy walls with light bands, red side pillars, a dark screen wall on the right."""
    from PIL import Image, ImageDraw, ImageFilter
    im = Image.new("RGB", (W, H), NAVY)
    d = ImageDraw.Draw(im)
    for y in range(H):                                   # wall: lighter in the middle, darker at the floor
        t = y / H
        c = tuple(int(NAVY2[i] * (1 - abs(t - .42) * 1.6) + NAVY[i] * abs(t - .42) * 1.6) for i in range(3))
        d.line([(0, y), (W, y)], fill=c)
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    g = ImageDraw.Draw(glow)
    for k, y in enumerate((150, 210, 610, 650)):        # soft horizontal light bands
        g.rectangle([0, y, W, y + (10 if k % 2 else 22)], fill=(150, 190, 255, 70 if k % 2 else 110))
    g.ellipse([360, 80, 1560, 900], fill=(90, 140, 230, 60))   # light behind the presenter
    glow = glow.filter(ImageFilter.GaussianBlur(18))
    im = Image.alpha_composite(im.convert("RGBA"), glow)
    d = ImageDraw.Draw(im)
    for x0 in (60, W - 140):                             # red pillars
        d.rectangle([x0, 0, x0 + 80, H], fill=(150, 10, 18))
        d.rectangle([x0 + 30, 0, x0 + 50, H], fill=(255, 70, 70))
    if not screen:                                       # opening/closing cards: no screen wall
        return im.convert("RGB")
    d.rounded_rectangle([1250, 190, 1800, 560], 16, fill=(8, 14, 30), outline=(200, 215, 240), width=4)  # screen wall
    d.text((1280, 215), "BANG", font=_font(64), fill=RED)
    d.text((1280 + d.textlength("BANG ", font=_font(64)), 215), "SPORT DAILY", font=_font(64), fill=WHITE)
    d.text((1282, 305), "World sport, told with sources", font=_font(30, False), fill=(190, 205, 230))
    for i in range(6):                                   # floor lines
        y = 760 + i * 55
        d.line([(0, y), (W, y)], fill=(40, 70, 130), width=2)
    return im.convert("RGB")


def _desk():
    """News desk in front of the presenter (hides the green screen at the bottom). Transparent above."""
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.polygon([(330, 730), (1590, 730), (1720, H), (200, H)], fill=(225, 230, 240, 255))   # top of the desk at 730:
    d.rectangle([330, 722, 1590, 742], fill=(250, 252, 255, 255))                           # its logo stays above
    d.polygon([(560, 756), (1360, 756), (1376, 846), (544, 846)], fill=(14, 26, 58, 255))  # the lower third (860)
    d.text((W // 2 - d.textlength("BANG SPORT DAILY", font=_font(48)) // 2, 766), "BANG SPORT DAILY",
           font=_font(48), fill=WHITE)
    d.rectangle([720, 832, 1200, 838], fill=RED)
    return im


def _lower_third():
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 860, 300, 950], fill=RED + (255,))
    d.text((40, 872), "BANG", font=_font(56), fill=WHITE)
    d.rectangle([300, 860, W, 950], fill=(250, 250, 252, 245))     # headline goes here (OBS text from file)
    d.rectangle([0, 950, W, 1000], fill=NAVY + (240,))               # small line: date / photo credit
    return im


def _logo_bug():
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    f = _font(44)
    wb = d.textlength("BANG", font=f)
    d.rectangle([60, 50, 60 + wb + 24, 112], fill=RED)
    d.text((72, 54), "BANG", font=f, fill=WHITE)
    d.text((60 + wb + 40, 54), "SPORT DAILY", font=f, fill=WHITE)
    return im


def _photo_frame():
    """White frame for the story picture on the right (OBS puts the picture inside it)."""
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([1004, 124, 1876, 716], 14, outline=WHITE + (255,), width=8)
    return im


def _card(title: str, line: str, sub: str):
    from PIL import Image, ImageDraw
    im = _studio_bg(screen=False).convert("RGBA")
    dark = Image.new("RGBA", (W, H), (6, 12, 28, 190))
    im = Image.alpha_composite(im, dark)
    d = ImageDraw.Draw(im)
    f = _font(150)
    wb = d.textlength("BANG", font=f)
    x = (W - (wb + 60 + d.textlength("SPORT DAILY", font=f))) // 2
    d.rectangle([x - 30, 340, x + wb + 30, 540], fill=RED)
    d.text((x, 350), "BANG", font=f, fill=WHITE)
    d.text((x + wb + 60, 350), "SPORT DAILY", font=f, fill=WHITE)
    for y, text, size, head in ((600, title, 64, True), (700, line, 40, False), (770, sub, 34, False)):
        fnt = _font(size, head)
        d.text(((W - d.textlength(text, font=fnt)) // 2, y), text, font=fnt, fill=WHITE if head else (200, 212, 235))
    return im.convert("RGB")


def _uid() -> str:
    return str(uuid.uuid4())


def scene_collection(base: str = BASE) -> dict:
    """OBS Studio scene collection (Scene Collection > Import). Paths point to C:/BangStudio/template and /today."""
    t, today = f"{base}/template", f"{base}/today"
    sources, scenes = [], []

    def src(name, sid, settings, versioned=None, filters=None):
        s = {"name": name, "uuid": _uid(), "id": sid, "versioned_id": versioned or sid, "settings": settings,
             "enabled": True, "muted": False, "volume": 1.0, "flags": 0, "mixers": 0, "filters": filters or []}
        sources.append(s)
        return s

    def image(name, path):
        return src(name, "image_source", {"file": path, "unload": False})

    def text(name, path, size, color=0xFF101418, bold=True):
        return src(name, "text_gdiplus", {"read_from_file": True, "file": path,
                                          "font": {"face": "Arial", "size": size, "style": "Bold" if bold else "Regular",
                                                   "flags": 1 if bold else 0},
                                          "color": color}, "text_gdiplus_v2")

    chroma = [{"name": "Green screen", "uuid": _uid(), "id": "chroma_key_filter", "versioned_id": "chroma_key_filter_v2",
               "enabled": True, "settings": {"key_color_type": "green", "similarity": 400, "smoothness": 80}}]
    bg = image("Studio background", f"{t}/studio-bg.png")
    desk = image("Desk", f"{t}/desk.png")
    bar = image("Lower-third bar", f"{t}/lower-third.png")
    logo = image("Logo", f"{t}/logo-bug.png")
    frame = image("Photo frame", f"{t}/photo-frame.png")
    cam = src("Camera (laptop webcam)", "dshow_input", {}, filters=chroma)
    phone = src("Phone camera", "dshow_input", {}, filters=[dict(chroma[0], uuid=_uid())])
    opening = image("Opening card", f"{t}/opening.png")
    closing = image("Closing card", f"{t}/closing.png")
    date_txt = text("Date line", f"{today}/date.txt", 30, 0xFFFFFFFF, bold=False)

    def item(s, n, x=0, y=0, bw=0, bh=0, visible=True):
        it = {"name": s["name"], "source_uuid": s["uuid"], "visible": visible, "locked": False, "rot": 0.0,
              "pos": {"x": float(x), "y": float(y)}, "scale": {"x": 1.0, "y": 1.0}, "align": 5, "id": n,
              "bounds_type": 2 if bw else 0, "bounds_align": 0, "bounds": {"x": float(bw), "y": float(bh)},
              "crop_left": 0, "crop_top": 0, "crop_right": 0, "crop_bottom": 0, "private_settings": {}}
        return it

    def scene(name, parts):
        items = [item(s, k + 1, *pos) for k, (s, pos) in enumerate(parts)]
        scenes.append({"name": name, "uuid": _uid(), "id": "scene", "versioned_id": "scene",
                       "settings": {"items": items, "id_counter": len(items), "custom_size": False},
                       "enabled": True, "flags": 0, "mixers": 0, "filters": []})

    full = (0, 0, W, H)
    scene("1 Opening", [(opening, full)])
    welcome = text("Welcome line", f"{today}/lower0.txt", 52)
    scene("2 Presenter", [(bg, full), (cam, full), (desk, full), (bar, full), (welcome, (330, 872)),
                          (date_txt, (330, 958)), (logo, full)])
    for n in range(1, STORIES + 1):
        pic = image(f"Story {n} picture", f"{today}/story{n}.jpg")
        head = text(f"Story {n} headline", f"{today}/lower{n}.txt", 52)
        credit = text(f"Story {n} photo credit", f"{today}/credit{n}.txt", 26, 0xFFFFFFFF, bold=False)
        scene(f"{n + 2} Story {n}", [(bg, full), (pic, (1008, 128, 864, 584)), (frame, full),
                                      (cam, (-420, 0, W, H)), (desk, full), (bar, full), (head, (330, 872)),
                                      (credit, (330, 960)), (logo, full)])
        scene(f"{n + 2}b Story {n} full picture", [(pic, full), (bar, full), (head, (330, 872)),
                                                    (credit, (330, 960)), (logo, full)])
    scene(f"{STORIES + 3} Phone close-up", [(bg, full), (phone, full), (bar, full), (welcome, (330, 872)),
                                            (date_txt, (330, 958)), (logo, full)])
    scene(f"{STORIES + 4} Closing", [(closing, full)])
    order = [{"name": s["name"]} for s in scenes]
    return {"name": "Bang Sport Daily Studio", "current_scene": scenes[0]["name"],
            "current_program_scene": scenes[0]["name"], "scene_order": order, "sources": scenes + sources,
            "groups": [], "current_transition": "Fade", "transition_duration": 300, "transitions": [],
            "quick_transitions": [], "saved_projectors": [], "modules": {}}


def make_template(dest: Path = TEMPLATE) -> Path:
    """studio/template/*.png + BangStudio.json, zipped as studio/BangStudio-template.zip."""
    dest.mkdir(parents=True, exist_ok=True)
    _studio_bg().save(dest / "studio-bg.png", optimize=True)
    _desk().save(dest / "desk.png", optimize=True)
    _lower_third().save(dest / "lower-third.png", optimize=True)
    _logo_bug().save(dest / "logo-bug.png", optimize=True)
    _photo_frame().save(dest / "photo-frame.png", optimize=True)
    _card("TODAY'S SPORT", "World sport, told with sources", "bangsportdaily.com").save(dest / "opening.png", optimize=True)
    _card("FULL STORIES ONLINE", "Facts checked, sources linked", "bangsportdaily.com").save(dest / "closing.png", optimize=True)
    (dest / "BangStudio.json").write_text(json.dumps(scene_collection(), indent=1), encoding="utf-8")
    z = STUDIO / "BangStudio-template.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(dest.iterdir()):
            zf.write(f, f"template/{f.name}")
        readme = STUDIO / "README.md"
        if readme.exists():
            zf.write(readme, "README.md")
    log.info("Studio template: %s", z.relative_to(ROOT))
    return z


# ------------------------------------------------------------------ 2 · the daily rundown pack
SCRIPT_SYSTEM = """You write the script a human TV presenter reads aloud for Bang Sport Daily, a sports news programme.
Rules: use ONLY facts in the story texts given (never add facts from memory); third person, neutral, no opinions,
no clickbait, no betting; short spoken sentences; 40 to 60 words per story; say who, what, the score or result, and
what comes next if the text says so. Keep names exactly as written. Return JSON only:
{"stories": ["script for story 1", "script for story 2", ...]} in the same order as given."""


def _short(text: str, n: int = 62) -> str:
    text = " ".join(str(text).split())
    if len(text) <= n:
        return text
    cut = text[:n].rsplit(" ", 1)[0].rstrip(",;:-")
    return cut + "…"


def pick_stories(articles: list[dict], ids: list[str] | None = None, n: int = STORIES) -> list[dict]:
    pub = [a for a in articles if a.get("status") == "published" and a.get("en")]
    if ids:
        by = {a["id"]: a for a in pub}
        out = []
        for i in ids:
            hit = by.get(i) or next((a for a in pub if a["id"].startswith(i)), None)
            if hit and hit not in out:
                out.append(hit)
        return out[:n]
    return sorted(pub, key=lambda a: a.get("published_at") or a.get("date") or "", reverse=True)[:n]


def _scripts(cfg: dict, stories: list[dict]) -> list[str]:
    """Spoken script per story, from the published text only. Without AI: the subheadline."""
    fallback = [(a["en"].get("subheadline") or a["en"].get("headline") or "").strip() for a in stories]
    try:
        from .llm import generate, provider
        if provider(cfg) == "mock":
            return fallback
        prompt = "\n\n".join(f"STORY {k + 1}: {a['en']['headline']}\n{a['en'].get('body_markdown', '')[:6000]}"
                             for k, a in enumerate(stories))
        text, _, _ = generate(cfg, SCRIPT_SYSTEM, prompt)
        m = re.search(r"\{.*\}", text, re.S)
        got = json.loads(m.group(0))["stories"] if m else []
        return [str(got[k]).strip() if k < len(got) and str(got[k]).strip() else fallback[k] for k in range(len(stories))]
    except Exception as e:  # noqa: BLE001
        log.warning("Studio script: AI failed (%s), using the subheadlines", str(e)[:160])
        return fallback


def _picture(a: dict, dest: Path) -> str:
    """Copy the story's first video-safe picture (or our score card) to dest; return its credit line."""
    from PIL import Image
    from .reels import _local_file, video_safe
    for im in a.get("images") or []:
        if not video_safe(im):
            continue
        p = _local_file(im)
        if p and p.is_file():
            Image.open(p).convert("RGB").save(dest, "JPEG", quality=90)
            if im.get("card") or p.name.startswith("card-"):
                return "Graphic: Bang Sport Daily"
            return f"Photo: {im.get('artist', '')} · {im.get('license', '')} · Wikimedia Commons".strip(" ·")
    _card(_short(a["en"]["headline"], 40).upper(), "", "bangsportdaily.com").save(dest, "JPEG", quality=90)
    return "Graphic: Bang Sport Daily"


TELEPROMPTER = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Teleprompter · {date}</title>
<style>body{{margin:0;background:#000;color:#fff;font:600 54px/1.45 Arial,sans-serif}}#t{{padding:45vh 9vw 80vh}}
h2{{color:#ff4d4d;font-size:.6em;margin:1.6em 0 .3em}}.bar{{position:fixed;top:0;left:0;right:0;background:#111;font:16px Arial;
padding:8px;display:flex;gap:10px;align-items:center;z-index:2}}button{{font:16px Arial}}.mirror #t{{transform:scaleX(-1)}}
.line{{position:fixed;top:45vh;left:0;right:0;border-top:2px solid rgba(255,77,77,.6);pointer-events:none}}</style></head>
<body><div class="bar"><b>Teleprompter</b> Space = start/pause · ↑/↓ = speed · +/− = text size
<button type="button" onclick="go=!go">Start/Pause</button><button type="button" onclick="sp=Math.max(.2,sp-.2)">Slower</button>
<button type="button" onclick="sp+=.2">Faster</button><button type="button" onclick="document.body.classList.toggle('mirror')">Mirror</button>
<button type="button" onclick="scrollTo(0,0)">Top</button> <span id="s"></span></div><div class="line"></div><div id="t">{body}</div>
<script>var go=false,sp=1,fs=54,s=document.getElementById('s');function tick(){{if(go)scrollBy(0,sp);s.textContent='speed '+sp.toFixed(1);requestAnimationFrame(tick)}}
document.addEventListener('keydown',function(e){{if(e.code==='Space'){{go=!go;e.preventDefault()}}if(e.key==='ArrowUp')sp+=.2;if(e.key==='ArrowDown')sp=Math.max(.2,sp-.2);
if(e.key==='+'||e.key==='='){{fs+=4;document.body.style.fontSize=fs+'px'}}if(e.key==='-'){{fs=Math.max(24,fs-4);document.body.style.fontSize=fs+'px'}}}});tick();</script></body></html>"""


def make_rundown(cfg: dict, date: str, ids: list[str] | None = None) -> Path:
    """output/studio/<date>/today/ and output/studio/<date>.zip (unzip into C:/BangStudio, replacing today/)."""
    from datetime import date as D
    from .common import load_articles
    stories = pick_stories(load_articles(), ids)
    if not stories:
        raise ValueError("No published stories to put in the rundown")
    out = ROOT / "output" / "studio" / date / "today"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    nice = D.fromisoformat(date).strftime("%A %d %B %Y").replace(" 0", " ")
    (out / "date.txt").write_text(nice, encoding="utf-8")
    (out / "lower0.txt").write_text("Bang Sport Daily · Today's sport", encoding="utf-8")
    scripts = _scripts(cfg, stories)
    domain = (cfg.get("site") or {}).get("custom_domain") or "bangsportdaily.com"
    blocks = [("Opening", "Hello, and welcome to Bang Sport Daily. Here is today's sport.")]
    desc, credits = [], []
    for n in range(1, STORIES + 1):
        a = stories[n - 1] if n <= len(stories) else None
        if not a:                                      # fewer stories than scenes: blank the spare ones
            for f in (f"lower{n}.txt", f"credit{n}.txt"):
                (out / f).write_text("", encoding="utf-8")
            _card("BANG SPORT DAILY", "", domain).save(out / f"story{n}.jpg", "JPEG", quality=90)
            continue
        (out / f"lower{n}.txt").write_text(_short(a["en"]["headline"]), encoding="utf-8")
        credit = _picture(a, out / f"story{n}.jpg")
        (out / f"credit{n}.txt").write_text(credit, encoding="utf-8")
        blocks.append((f"Story {n} · scene “{n + 2} Story {n}”", scripts[n - 1]))
        url = f"https://{domain}/en/{a['slug']}"
        desc.append(f"{n}. {a['en']['headline']}\n{url}")
        if "Photo:" in credit:
            credits.append(credit)
    blocks.append(("Closing", f"Full stories, with sources, are on {domain}. Thank you for watching, see you tomorrow."))
    body = "".join(f"<h2>{html.escape(t)}</h2><p>{html.escape(x)}</p>" for t, x in blocks)
    (out / "teleprompter.html").write_text(TELEPROMPTER.format(date=html.escape(nice), body=body), encoding="utf-8")
    (out / "script.txt").write_text("\n\n".join(f"[{t}]\n{x}" for t, x in blocks) + "\n", encoding="utf-8")
    tags = " ".join(sorted({"#" + re.sub(r"\W", "", str(a.get("sport") or "sport").title()) for a in stories}))
    yt = (f"TITLE\nBang Sport Daily · {nice}: {_short(stories[0]['en']['headline'], 60)}\n\n"
          f"DESCRIPTION\nToday's sport on Bang Sport Daily, read by the editor. Every fact comes from our published, "
          f"source-checked stories:\n\n" + "\n\n".join(desc) +
          ("\n\nPictures: " + "; ".join(credits) if credits else "") +
          f"\n\n#BangSportDaily #SportsNews {tags}\n")
    (out / "youtube.txt").write_text(yt, encoding="utf-8")
    z = out.parent.parent / f"{date}.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(out.iterdir()):
            zf.write(f, f"today/{f.name}")
    log.info("Studio rundown %s: %d stories -> %s", date, len(stories), z.relative_to(ROOT))
    return z
