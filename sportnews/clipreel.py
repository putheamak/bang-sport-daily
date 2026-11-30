"""Clipping-style video for the Daily Bulletin (editor, 30 Nov 2026): vertical 1080x1920, 30 fps, at most 60 s.

Fast cuts between pictures (punch zoom), a slam-in graphic for each story's key fact, captions popping word group
by word group in time with the AI voice (numbers in red), a white flash and a whoosh between stories, and our own
sound bed (sound.py) under the voice. Pictures: video-safe free licences only (reels.video_safe: no share-alike),
our own score/fight cards, or a graphic drawn here; never footage, TV screenshots, Getty or social images.
Every photo shows its credit; every frame shows "AI voice".
"""
from __future__ import annotations

import json
import logging
import re
import subprocess
import tempfile
import wave
from datetime import datetime
from pathlib import Path

import numpy as np

from .common import ROOT

log = logging.getLogger("sportnews")

SCRIPTS = ROOT / "voiceover"
OUT = ROOT / "output" / "voice"
FPS = 30
VIS_TOP, VIS_H = 250, 1080            # picture area (square) under the top bar
CAP_Y = 1440                          # captions
GREY = (170, 176, 186)

# Look of the night (editor, 30 Nov 2026: pace, colours, text size and hook style vary from one bulletin to the
# next; the BANG logo stays). Chosen in bulletin.choose_style, stored in the plan, read here.
ACCENTS = {"red": (225, 6, 0), "blue": (0, 98, 204), "green": (0, 135, 80), "orange": (226, 88, 0),
           "purple": (118, 44, 196), "magenta": (196, 0, 110)}
PATTERNS = ("stripes", "grid", "dots")
HOOKS = ("slam", "rise", "type", "flash")
S = {"accent": "red", "hook_bg": "accent", "hook": "slam", "cap": 92, "words": 3, "cut": 2.2, "zoom": 0.06,
     "pattern": "stripes"}


def _acc():
    return ACCENTS.get(S["accent"], ACCENTS["red"])


def _acc_light():
    r, g, b = _acc()
    return tuple(int(c + (255 - c) * 0.35) for c in (r, g, b))


def _plan(sid: str) -> dict:
    return json.loads((SCRIPTS / f"{sid}.plan.json").read_text(encoding="utf-8"))


def _articles() -> dict:
    from .common import load_articles
    return {a["id"]: a for a in load_articles()}


def visuals_for(a: dict, line: str = "") -> list[dict]:
    """Pictures for one story: video-safe photos first (each with its credit), then our own card.
    With `line` (the bulletin text for the story), a photo is used only if its subject is named in that line:
    30 Nov 2026, the Kadam segment showed Mariam Bolaji, who is in the story but not in the bulletin line."""
    from .bulletin import _norm
    from .reels import _local_file, video_safe
    photos, cards = [], []
    for im in a.get("images") or []:
        if not video_safe(im):
            continue
        p = _local_file(im)
        if not (p and p.is_file()):
            continue
        if im.get("card") or "card-" in p.name:
            cards.append({"path": p, "kind": "card", "credit": ""})
        else:
            if (im.get("check") or {}).get("verdict") == "wrong":
                continue
            subj = _norm(im.get("subject") or "")
            if line and not (subj and any(w in _norm(line) for w in subj.split() if len(w) >= 4)):
                continue
            credit = f'Photo: {im.get("artist", "")} · {im.get("license", "")} · Wikimedia Commons'
            photos.append({"path": p, "kind": "photo", "credit": " ".join(credit.split()),
                           "focus": im.get("focus") or [0.5, 0.35]})
    return photos[:3] + cards[:1]


def credits_for(plan: dict) -> list[str]:
    arts = _articles()
    out = []
    for x in plan["paragraphs"]:
        for i in x.get("ids", []):
            if x["kind"] == "story" and i in arts:
                out += [v["credit"].replace("Photo: ", "") for v in visuals_for(arts[i], f'{x.get("key", "")} {x["caption"]}')
                        if v["credit"]]
    return list(dict.fromkeys(out))


# ---------- drawing ----------

def _key_graphic(sport: str, key: str, headline: str):
    """Our own graphic for the story's key fact (used when a story has fewer than 2 pictures)."""
    from PIL import Image, ImageDraw
    from .reels import BG, RED, _len, _text, _wrap
    im = Image.new("RGB", (1080, VIS_H), (22, 28, 38))
    d = ImageDraw.Draw(im)
    if S["pattern"] == "grid":                                 # background pattern: drawn here, nothing copied
        for k in range(0, 1080, 72):
            d.line([(k, 0), (k, VIS_H)], fill=(30, 38, 50), width=3)
        for k in range(0, VIS_H, 72):
            d.line([(0, k), (1080, k)], fill=(30, 38, 50), width=3)
    elif S["pattern"] == "dots":
        for y in range(20, VIS_H, 48):
            for x in range(20 + (y // 48 % 2) * 24, 1080, 48):
                d.ellipse([x - 5, y - 5, x + 5, y + 5], fill=(34, 42, 56))
    else:
        for k in range(0, 1080 + VIS_H, 90):
            d.line([(k, 0), (k - VIS_H, VIS_H)], fill=(28, 35, 47), width=30)
    d.rectangle([60, 300, 1020, 780], fill=BG)
    d.rectangle([60, 300, 80, 780], fill=_acc())
    _text(d, (120, 330), (sport or "sport").upper(), 46, True, _acc_light())
    main = key or headline
    size = 150
    lines = _wrap(d, main.upper(), size, True, 860)
    while len(lines) > 2 and size > 70:
        size -= 10
        lines = _wrap(d, main.upper(), size, True, 860)
    y = 420
    for ln in lines[:3]:
        _text(d, (120, y), ln, size, True, "white")
        y += int(size * 1.1)
    return im


def _base(v: dict):
    """The picture prepared at 1.15x the picture area, so the punch zoom can crop into it."""
    from PIL import Image, ImageFilter, ImageOps
    big = (int(1080 * 1.15), int(VIS_H * 1.15))
    if v["kind"] == "graphic":
        return v["image"].resize(big, Image.LANCZOS)
    src = Image.open(v["path"]).convert("RGB")
    if v["kind"] == "photo":
        fx, fy = v.get("focus", [0.5, 0.35])[:2]
        return ImageOps.fit(src, big, Image.LANCZOS, centering=(fx, fy))
    bg = ImageOps.fit(src, big, Image.LANCZOS).filter(ImageFilter.GaussianBlur(40))       # our card: shown whole
    bg = Image.blend(bg, Image.new("RGB", big, (13, 17, 23)), 0.55)
    w = big[0] - 80
    card = src.resize((w, int(src.height * w / src.width)), Image.LANCZOS)
    bg.paste(card, (40, (big[1] - card.height) // 2))
    return bg


def _chunks(text: str, n: int | None = None) -> list[str]:
    n = n or S["words"]
    words = text.split()
    out, cur = [], []
    for w in words:
        cur.append(w)
        if len(cur) >= n or re.search(r"[.,;:!?]$", w):
            out.append(" ".join(cur))
            cur = []
    if cur:
        out.append(" ".join(cur))
    return out


def _caption_layer(text: str):
    from PIL import Image, ImageDraw
    from .reels import RED, _len, _text, _wrap
    im = Image.new("RGBA", (1080, 330), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    size = S["cap"]
    lines = _wrap(d, text.upper(), size, True, 960)
    while len(lines) > 2 and size > 60:
        size -= 6
        lines = _wrap(d, text.upper(), size, True, 960)
    y = (330 - len(lines) * int(size * 1.15)) // 2
    for ln in lines[:3]:
        x = (1080 - _len(d, ln, size, True)) // 2
        for k, word in enumerate(ln.split(" ")):
            piece = word + (" " if k < len(ln.split(" ")) - 1 else "")
            for dx, dy in ((4, 4), (-2, 4), (4, -2)):                     # outline/shadow for any background
                _text(d, (x + dx, y + dy), piece, size, True, (0, 0, 0))
            _text(d, (x, y), piece, size, True, _acc_light() if re.search(r"\d", word) else "white")
            x += _len(d, piece, size, True)
        y += int(size * 1.15)
    return im


def _chrome(label: str, counter: str, date_label: str):
    """Top bar and bottom label, the same on every story frame."""
    from PIL import Image, ImageDraw
    from .reels import BG, RED, _brand, _font, _text
    im = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, 1080, VIS_TOP], fill=BG)
    _brand(d)
    _text(d, (70, 185), f"DAILY BULLETIN · {date_label}", 40, True, GREY)
    if label:
        _text(d, (1080 - 70 - d.textlength(label, font=_font(40)), 185), label, 40, True, _acc_light())
    if counter:
        _text(d, (1080 - 70 - d.textlength(counter, font=_font(54)), 95), counter, 54, True, "white")
    d.rectangle([0, VIS_TOP + VIS_H, 1080, 1920], fill=BG)
    d.text((70, 1920 - 95), "AI voice · facts from our reviewed stories", font=_font(32, False), fill=GREY)
    return im


def _key_layer(key: str):
    from PIL import Image, ImageDraw
    from .reels import RED, _len, _text
    im = Image.new("RGBA", (1080, 200), (0, 0, 0, 0))
    if not key:
        return im
    d = ImageDraw.Draw(im)
    size = 84
    while _len(d, key.upper(), size, True) > 900 and size > 50:
        size -= 6
    w = int(_len(d, key.upper(), size, True)) + 80
    d.rectangle([60, 40, 60 + w, 40 + int(size * 1.45)], fill=_acc())
    _text(d, (100, 40 + int(size * 0.12)), key.upper(), size, True, "white")
    return im


def _scaled(layer, s: float):
    from PIL import Image
    if abs(s - 1) < 0.01:
        return layer
    w, h = layer.size
    big = layer.resize((int(w * s), int(h * s)), Image.LANCZOS)
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    out.alpha_composite(big.crop(((big.width - w) // 2, (big.height - h) // 2,
                                  (big.width - w) // 2 + w, (big.height - h) // 2 + h)))
    return out


def _full_card(lines: list[tuple[str, int, object]], bg, sub: str = "", bar: bool = False):
    from PIL import Image, ImageDraw
    from .reels import _brand, _font, _len, _text, _wrap
    im = Image.new("RGB", (1080, 1920), bg)
    d = ImageDraw.Draw(im)
    _brand(d, on_red=not bar)
    if bar:                                                       # dark card: a thick accent bar on the left
        d.rectangle([0, 520, 28, 1300], fill=_acc())
    y = 560
    for text, size, fill in lines:
        if not text:
            y += 40
            continue
        for ln in _wrap(d, text, size, True, 940)[:4]:
            _text(d, (70, y), ln, size, True, fill)
            y += int(size * 1.12)
        y += 20
    if sub:
        _text(d, (70, y + 40), sub, 50, False, (255, 225, 222))
    d.text((70, 1920 - 95), "AI voice · facts from our reviewed stories", font=_font(32, False), fill=(255, 210, 205))
    return im


# ---------- render ----------

def _whoosh(sec: float = 0.45):
    from .sound import SR, RNG
    n = int(sec * SR)
    noise = RNG.standard_normal(n)
    t = np.arange(n) / SR
    env = np.sin(np.pi * np.minimum(1, t / sec)) ** 2
    sweep = np.cumsum(noise) * 0.02                               # brown-ish noise...
    sweep = noise - np.convolve(noise, np.ones(8) / 8, "same") * (1 - t / sec)   # ...opening up = rising whoosh
    return (sweep * env) / max(1e-9, np.abs(sweep * env).max())


def _fx_track(path: Path, total: float, at: list[float]) -> None:
    from .sound import SR
    buf = np.zeros(int((total + 1) * SR))
    w = _whoosh()
    for t in at:
        i = max(0, int((t - 0.25) * SR))
        j = min(len(buf), i + len(w))
        buf[i:j] += w[: j - i]
    st = (np.stack([buf, buf], 1) * 0.5 * 32767).clip(-32767, 32767).astype(np.int16)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(SR)
        f.writeframes(st.tobytes())


def make(sid: str, voice: str, lead_in: float = 1.3) -> Path | None:
    from PIL import Image
    from .reels import RED, _sport
    from .voicereel import boundaries, duration, pauses
    from .common import load_config
    cfg = load_config()
    v = voice.lower()
    mix_mp3, dry_mp3 = OUT / f"{sid}-{v}.mp3", OUT / f"{sid}-{v}-voice-only.mp3"
    if not (mix_mp3.exists() and dry_mp3.exists()):
        log.warning("Bulletin video %s: voice-over missing", sid)
        return None
    plan = _plan(sid)
    S.update(plan.get("style") or {})
    log.info("Bulletin look: %s", S)
    paras = plan["paragraphs"]
    starts = boundaries([p["spoken"] for p in paras], duration(dry_mp3), pauses(dry_mp3))
    total = duration(mix_mp3)
    times = [0.0] + [lead_in + s for s in starts[1:]] + [total]
    arts = _articles()
    date_label = datetime.fromisoformat(plan["date"]).strftime("%-d %b").upper()
    n_st = sum(1 for p in paras if p["kind"] == "story")
    dest = OUT / f"{sid}-{v}.mp4"
    story_starts = []
    with tempfile.TemporaryDirectory() as tmp:
        silent = Path(tmp) / "video.mp4"
        ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                               "-s", "1080x1920", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast",
                               "-crf", "20", "-pix_fmt", "yuv420p", str(silent)], stdin=subprocess.PIPE)
        frame_no, k_story = 0, 0
        for i, p in enumerate(paras):
            t0, t1 = times[i], times[i + 1]
            n_frames = max(1, round(t1 * FPS) - round(t0 * FPS))
            words_text = p["caption"] if p["kind"] == "story" else p["spoken"]   # on screen: digits as written
            chunks = _chunks(words_text)
            weights = [len(c) + 4 for c in chunks]
            voice_from = (lead_in if i == 0 else 0.0)                # the hook card also covers the "Bang" logo
            span = max(0.5, (t1 - t0) - voice_from - 0.3)
            chunk_at, acc = [], 0.0
            for w in weights:
                chunk_at.append(voice_from + span * acc / sum(weights))
                acc += w
            cap_layers = [_caption_layer(c) for c in chunks]
            if p["kind"] == "hook":
                hook_bg = _acc() if S["hook_bg"] == "accent" else (13, 17, 23)
                words = p["caption"].upper().split()
                full = _full_card([(f"DAILY BULLETIN · {date_label}", 50, (255, 225, 222)), ("", 0, None),
                                   (" ".join(words), 118, "white")], hook_bg, bar=S["hook_bg"] != "accent")
                cache = {}
                for f in range(n_frames):
                    t = f / FPS
                    if S["hook"] == "type":                            # words appear one by one
                        k = min(len(words), 1 + int(t / 0.12))
                        if k not in cache:
                            cache[k] = _full_card([(f"DAILY BULLETIN · {date_label}", 50, (255, 225, 222)),
                                                   ("", 0, None), (" ".join(words[:k]), 118, "white")], hook_bg,
                                                  bar=S["hook_bg"] != "accent").convert("RGBA")
                        fr = cache[k].copy()
                    elif S["hook"] == "rise" and t < 0.35:             # text rises into place
                        fr = Image.new("RGBA", (1080, 1920), hook_bg + (255,))
                        fr.alpha_composite(full.convert("RGBA").crop((0, 0, 1080, 1920 - int(220 * (1 - t / 0.35)))),
                                           (0, int(220 * (1 - t / 0.35))))
                    elif S["hook"] == "flash" and t < 0.2:             # white flash, then the card
                        fr = Image.blend(Image.new("RGB", (1080, 1920), "white"), full, t / 0.2).convert("RGBA")
                    elif S["hook"] == "slam" and t < 0.3:
                        fr = _scaled(full.convert("RGBA"), 1.25 - 0.25 * t / 0.3)
                    else:
                        fr = full.convert("RGBA")
                    ci = max([j for j, a in enumerate(chunk_at) if a <= t] or [-1])
                    if ci >= 0 and t >= voice_from:
                        fr.alpha_composite(_pop(cap_layers[ci], t - chunk_at[ci]), (0, 1480))
                    ff.stdin.write(fr.convert("RGB").tobytes())
                frame_no += n_frames
                continue
            if p["kind"] == "outro":
                card = _full_card([("FULL STORIES", 120, "white"), ("BANGSPORTDAILY.COM", 96, "white"),
                                   ("", 0, None), ("Follow for tomorrow's results", 56, (255, 225, 222))],
                                  _acc() if S["hook_bg"] == "accent" else (13, 17, 23), bar=S["hook_bg"] != "accent")
                for f in range(n_frames):
                    t = f / FPS
                    s = 1.12 - 0.12 * min(1, t / 0.25)
                    fr = _scaled(card.convert("RGBA"), s) if t < 0.25 else card
                    ff.stdin.write(fr.convert("RGB").tobytes())
                frame_no += n_frames
                continue
            # a story
            k_story += 1
            story_starts.append(t0)
            a = arts.get(p["ids"][0], {})
            vis = visuals_for(a, f'{p.get("key", "")} {p["caption"]}') if a else []
            if len(vis) < 2:
                vis.append({"kind": "graphic", "image": _key_graphic(_sport(cfg, a, "en") if a else "", p.get("key", ""),
                                                                      p.get("headline", ""))})
            bases = [_base(x) for x in vis]
            per = max(S["cut"], (t1 - t0) / len(bases))
            chrome = _chrome(_sport(cfg, a, "en") if a else "", f"{k_story}/{n_st}", date_label)
            key = _key_layer(p.get("key", ""))
            credit_cache = {}
            for f in range(n_frames):
                t = f / FPS
                vi = min(len(bases) - 1, int(t // per))
                tl = t - vi * per
                base = bases[vi]
                z = 1.0 + S["zoom"] * min(1, tl / per) + (0.05 if vi % 2 else 0)   # punch-in on every cut
                cw, ch = int(base.width / z), int(base.height / z)
                cx, cy = (base.width - cw) // 2, (base.height - ch) // 2
                pic = base.crop((cx, cy, cx + cw, cy + ch)).resize((1080, VIS_H), Image.BILINEAR)
                fr = Image.new("RGBA", (1080, 1920), (13, 17, 23, 255))
                fr.paste(pic, (0, VIS_TOP))
                fr.alpha_composite(chrome)
                cr = vis[vi].get("credit", "")
                if cr:
                    if cr not in credit_cache:
                        credit_cache[cr] = _credit_layer(cr)
                    fr.alpha_composite(credit_cache[cr], (0, VIS_TOP + VIS_H - 60))
                if p.get("key") and vis[vi]["kind"] != "graphic":
                    fr.alpha_composite(_pop(key, t - 0.15, 1.3) if t > 0.15 else _empty(key), (0, VIS_TOP + VIS_H - 280))
                ci = max([j for j, a2 in enumerate(chunk_at) if a2 <= t] or [-1])
                if ci >= 0:
                    fr.alpha_composite(_pop(cap_layers[ci], t - chunk_at[ci]), (0, CAP_Y))
                if t < 3 / FPS:                                          # white flash on the cut into a story
                    fr = Image.blend(fr.convert("RGB"), Image.new("RGB", fr.size, "white"), 0.7 - t * 6).convert("RGBA")
                ff.stdin.write(fr.convert("RGB").tobytes())
            frame_no += n_frames
        ff.stdin.close()
        if ff.wait() != 0:
            raise RuntimeError("ffmpeg failed while making the bulletin video")
        fx = Path(tmp) / "fx.wav"
        _fx_track(fx, total, story_starts + [times[-2]])
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(silent), "-i", str(mix_mp3), "-i", str(fx),
                        "-filter_complex", "[2:a]volume=0.35[w];[1:a][w]amix=inputs=2:duration=first:normalize=0[a]",
                        "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest",
                        "-movflags", "+faststart", str(dest)], check=True, timeout=600)
    log.info("Bulletin video %s: %d stories, %.1f s -> %s", sid, n_st, total, dest.relative_to(ROOT))
    return dest


def _empty(layer):
    from PIL import Image
    return Image.new("RGBA", layer.size, (0, 0, 0, 0))


def _pop(layer, dt: float, big: float = 1.18):
    """A layer that pops in: slightly bigger for the first frames, then settles."""
    if dt >= 0.15:
        return layer
    return _scaled(layer, big - (big - 1) * max(0, dt) / 0.15)


def _credit_layer(text: str):
    from PIL import Image, ImageDraw
    from .reels import _font
    im = Image.new("RGBA", (1080, 60), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    f = _font(26, False)
    w = d.textlength(text[:90], font=f)
    d.rectangle([60, 10, 60 + w + 24, 52], fill=(0, 0, 0, 150))
    d.text((72, 15), text[:90], font=f, fill=(225, 228, 232))
    return im
