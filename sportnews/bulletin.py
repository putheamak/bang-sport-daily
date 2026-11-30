"""Daily Bulletin (editor, 30 Nov 2026): every night a clipping-style vertical video (YouTube Shorts, Reels,
Instagram) with the day's results, 60 seconds at most, English only.

Rules (AGENTS.md):
- Only stories the editor has PUBLISHED (never drafts, held or rejected stories), each story in one bulletin only.
- Facts only from those reviewed stories: Gemini writes short caption lines from the story text, and every number
  and name in a line must appear in that story; a line that fails falls back to the story's own subheadline.
- Pictures: video-safe free licences only (no share-alike) or our own cards/graphics; never match footage,
  TV screenshots, Getty or social-media images. Every photo carries its credit on screen and in the description.
- The voice is AI (Gemini, Charon): labelled on screen and in the description.
- Nothing is posted: the video and its description wait in output/voice/ for the editor's approval.

Run:  python -m sportnews bulletin [--date YYYY-MM-DD] [--ids a,b,c]
"""
from __future__ import annotations

import json
import logging
import random
import re
from datetime import datetime, timedelta, timezone

from .common import DATA, ROOT, load_articles, load_config, today

log = logging.getLogger("sportnews")

SCRIPTS = ROOT / "voiceover"
OUT = ROOT / "output" / "voice"
STATE = DATA / "bulletins.json"
MAX_STORIES, MIN_STORIES = 6, 2
MAX_SECONDS = 60.0
WORD_BUDGET = 128                 # spoken words, hook + stories + outro (about 2.6 words a second)
OUTRO = "Full stories at bangsportdaily.com"
OUTRO_SPOKEN = "Full stories at bang sport daily dot com."
REGION_ORDER = ["cambodia", "sea", "china", "russia", "global"]
# Words that may appear in a caption without being in the story (no facts in them)
FREE_WORDS = set("""a an and as at after again back before but by day daily for from full here his her in into is it
its of on one out over the their them they this three to today two up wins win won with without beat beats edge
edges seal seals stun stuns take takes make makes new first last more most now still top big four five six ten
title titles cup final finals record records world sport bang stories story what who how why our your""".split())


def _text(a: dict) -> str:
    e = a.get("en") or {}
    return " ".join([e.get("headline", ""), e.get("subheadline", ""), e.get("body_markdown", "")])


def _norm(s: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(c))


def check_line(line: str, source: str) -> list[str]:
    """Problems with a caption line: numbers or names that are not in the source text."""
    src = _norm(source)
    nums = set(re.findall(r"\d+(?:[.,]\d+)?", src))
    words = set(re.findall(r"[a-z0-9][\w'’-]*", src)) | {re.sub(r"['’]s$", "", w) for w in re.findall(r"[a-z0-9][\w'’-]*", src)}
    bad = [n for n in re.findall(r"\d+(?:[.,]\d+)?", _norm(line)) if n not in nums]
    for w in re.findall(r"[A-Za-zÀ-ÿ][\w'’-]*", line):
        if not (w[0].isupper()):
            continue
        k = _norm(w).strip("'’-")
        k = re.sub(r"['’]s$", "", k)
        if k in FREE_WORDS or len(k) < 3:
            continue
        if k not in words:
            bad.append(w)
    return bad


def spoken(caption: str) -> str:
    """What the voice reads: scores as "101 to 100", no tiebreak brackets, the site name spelled out."""
    s = re.sub(r"\(\d+\)", "", caption)
    s = re.sub(r"(\d+)\s*[-–]\s*(\d+)", r"\1 to \2", s)
    s = s.replace("bangsportdaily.com", "bang sport daily dot com")
    return " ".join(s.split())


def _published_at(a: dict):
    try:
        return datetime.fromisoformat(a.get("published_at") or "")
    except ValueError:
        return None


def _buzz(a: dict, pool: list[dict]) -> int:
    """How widely the story is covered right now: outlets on the trending radar, else our source count."""
    from .radarwatch import _match
    r = _match(a, pool)
    return (pool[r - 1].get("outlets") or 0) if r else min(len(a.get("sources") or []), 4)


def pick(date: str, ids: list[str] | None = None) -> list[dict]:
    """Published stories for the bulletin: the given ids, or those published since the last bulletin was made
    (or since 00:00 Cambodia time on `date` if there was none) and in no earlier bulletin. At most MAX_STORIES."""
    from .common import read_json
    arts = load_articles()
    st = _state()
    used = {i for v in st.values() for i in v.get("ids", [])}
    if ids:
        out = [a for i in ids for a in arts if a["id"] == i and a.get("status") == "published"]
    else:
        end = datetime.fromisoformat(date + "T23:59:59+07:00")
        start = datetime.fromisoformat(date + "T00:00:00+07:00")
        before = [datetime.fromisoformat(v["made"]) for k, v in st.items() if k.split("#")[0] <= date and v.get("made")]
        if before:
            start = min(start, max(before))
        out = [a for a in arts if a.get("status") == "published" and a["id"] not in used
               and a.get("type") in ("news", "history", "athlete_story")
               and (_published_at(a) and start <= _published_at(a) <= end)]
    # The lead (hook) is the story most widely talked about (trending radar); the rest Cambodia/SEA first, then
    # shuffled by date so the running order is not the same template every night.
    t = read_json(DATA / "trending.json", {})
    pool = sorted((t.get("known") or {}).values(), key=lambda x: -(x.get("outlets") or 0))
    out.sort(key=lambda a: -_buzz(a, pool))
    lead, rest = out[:1], out[1:]
    rnd = random.Random(date)
    rnd.shuffle(rest)
    rest.sort(key=lambda a: REGION_ORDER.index(a.get("region")) if a.get("region") in REGION_ORDER else 9)
    return (lead + rest)[:MAX_STORIES]


def _state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _ask_gemini(cfg: dict, stories: list[dict]) -> dict:
    from .llm import generate
    system = ("You write captions for a 60-second vertical sports news video (YouTube Shorts / Reels). Use ONLY facts "
              "in the stories given. Never add a number, name, score, date or claim that is not in that story. "
              "Plain, punchy English. Output JSON only.")
    parts = []
    for a in stories:
        e = a["en"]
        parts.append(f'ID: {a["id"]}\nHEADLINE: {e.get("headline")}\nSUBHEADLINE: {e.get("subheadline")}\n'
                     f'TEXT: {" ".join(e.get("body_markdown", "").split())[:1600]}')
    per = max(14, (WORD_BUDGET - 22) // max(1, len(stories)))
    prompt = (
        "Write the captions for tonight's daily bulletin. Sentence case: capital letters only at the start and for "
        "names.\n"
        f"- hook: 4 to 7 words, the most striking fact of the day (from the FIRST story), as a headline.\n"
        f"- intro: one short spoken line (at most 14 words) naming the day's stories, ending 'This is Bang Sport Daily.'\n"
        f"- for each story, in the same order: key (2 to 4 words, e.g. a score or the big fact, for a graphic) and "
        f"line (one or two sentences, at most {per} words: the result and why it matters). Use digits for numbers "
        f"and scores like 101-100.\n"
        'Answer as JSON: {"hook": "...", "intro": "...", "stories": [{"id": "...", "key": "...", "line": "..."}]}\n\n'
        + "\n\n".join(parts))
    text, _, _ = generate(cfg, system, prompt)
    m = re.search(r"\{.*\}", text or "", re.S)
    return json.loads(m.group(0)) if m else {}


def _verify(cfg: dict, stories: list[dict], lines: dict[str, str]) -> dict[str, str]:
    """A second, independent check by Gemini: each line against its own story. Returns {id: problem}."""
    from .llm import generate
    parts = [f'ID: {a["id"]}\nLINE: {lines[a["id"]]}\nSTORY: {" ".join(_text(a).split())[:2500]}'
             for a in stories if lines.get(a["id"])]
    if not parts:
        return {}
    text, _, _ = generate(cfg, "You are a strict fact checker. Output JSON only.",
                          "For each LINE, check every fact (names, numbers, results, events, claims) against its STORY "
                          "only. A line is OK only if the story states all of it. Answer as JSON "
                          '{"<ID>": "ok" or "<what is not in the story>"}.\n\n' + "\n\n".join(parts))
    m = re.search(r"\{.*\}", text or "", re.S)
    res = json.loads(m.group(0)) if m else {}
    return {k: v for k, v in res.items() if str(v).strip().lower() != "ok"}


def plan(cfg: dict, date: str, stories: list[dict], draft: dict | None = None, verify: bool = True) -> dict:
    """The checked script: [{kind, caption, spoken, ids}] paragraphs (hook+intro, stories, outro)."""
    try:
        draft = draft if draft is not None else _ask_gemini(cfg, stories)
    except Exception as e:  # noqa: BLE001
        log.warning("Bulletin captions from Gemini failed (%s): using the subheadlines", str(e)[:150])
        draft = {}
    by_id = {s.get("id"): s for s in draft.get("stories") or []}
    if verify and by_id:
        try:
            lines = {i: f'{d.get("key", "")}. {d.get("line", "")}' for i, d in by_id.items()}
            if stories[0]["id"] in lines:
                lines[stories[0]["id"]] = f'{draft.get("hook", "")}. ' + lines[stories[0]["id"]]
            wrong = _verify(cfg, stories, lines)
        except Exception as e:  # noqa: BLE001
            log.warning("Bulletin fact check failed (%s): every line falls back to its subheadline", str(e)[:150])
            wrong = {i: "not checked" for i in by_id}
        for i, why in wrong.items():
            log.info("Bulletin line for %s failed the fact check (%s): subheadline used", i, str(why)[:120])
            by_id.pop(i, None)
    lead_src = _text(stories[0])
    all_src = " ".join(_text(a) for a in stories)
    hook = (draft.get("hook") or "").strip() if stories[0]["id"] in by_id or not verify else ""
    if not hook or check_line(hook, lead_src) or len(hook.split()) > 8:
        log.info("Bulletin hook replaced (%s): %s", hook, check_line(hook, lead_src) if hook else "empty")
        hook = stories[0]["en"]["headline"]
    intro = (draft.get("intro") or "").strip()
    if not intro or check_line(intro, all_src) or len(intro.split()) > 16:
        intro = "Your day in sport. This is Bang Sport Daily."
    paras = [{"kind": "hook", "caption": hook, "spoken": spoken(hook + ". " + intro), "ids": [stories[0]["id"]]}]
    for a in stories:
        d = by_id.get(a["id"]) or {}
        line, key = (d.get("line") or "").strip(), (d.get("key") or "").strip()
        src = _text(a)
        if not line or check_line(line, src):
            log.info("Bulletin line for %s replaced by the subheadline (%s)", a["id"], check_line(line, src) if line else "empty")
            line = a["en"].get("subheadline") or a["en"]["headline"]
        if not key or check_line(key, src) or len(key.split()) > 5:
            key = ""
        paras.append({"kind": "story", "caption": line, "spoken": spoken(line), "key": key, "ids": [a["id"]],
                      "sport": a.get("sport", ""), "headline": a["en"]["headline"]})
    paras.append({"kind": "outro", "caption": OUTRO, "spoken": OUTRO_SPOKEN, "ids": []})
    while len(paras) > 2 + MIN_STORIES and sum(len(p["spoken"].split()) for p in paras) > WORD_BUDGET:
        log.info("Bulletin too long: %s left out", paras[-2]["ids"][0])
        paras.pop(-2)
    return {"date": date, "paragraphs": paras, "style": choose_style(date)}


def choose_style(date: str) -> dict:
    """A different look each night (editor, 30 Nov 2026): accent colour, hook animation and background, caption
    size and words per caption, cut pace and zoom, graphic pattern. Never the same colour or hook style as the
    previous bulletin, and no combination repeated within 2 weeks."""
    from .clipreel import ACCENTS, HOOKS, PATTERNS
    st = _state()
    recent = [v.get("style", {}) for k, v in sorted(st.items()) if k.split("#")[0] <= date][-14:]
    last = recent[-1] if recent else {}
    rnd = random.Random("look-" + date)
    for _ in range(200):
        s = {"accent": rnd.choice(list(ACCENTS)), "hook": rnd.choice(HOOKS),
             "hook_bg": rnd.choice(["accent", "accent", "dark"]), "cap": rnd.choice([80, 88, 96, 104]),
             "words": rnd.choice([2, 3, 3, 4]), "cut": rnd.choice([1.6, 2.0, 2.4, 2.8]),
             "zoom": rnd.choice([0.04, 0.06, 0.09]), "pattern": rnd.choice(PATTERNS)}
        if s["accent"] == last.get("accent") or s["hook"] == last.get("hook"):
            continue
        if any(all(s[k] == r.get(k) for k in ("accent", "hook", "hook_bg", "pattern")) for r in recent):
            continue
        return s
    return s


def write_files(sid: str, p: dict, stories: list[dict], cfg: dict) -> None:
    SCRIPTS.mkdir(parents=True, exist_ok=True)
    note = "# Daily Bulletin (made by bulletin.py from published stories only; facts checked line by line)\n"
    (SCRIPTS / f"{sid}.en.txt").write_text(note + "\n\n".join(x["spoken"] for x in p["paragraphs"]) + "\n",
                                           encoding="utf-8")
    (SCRIPTS / f"{sid}.en.captions.txt").write_text(note + "\n\n".join(x["caption"] for x in p["paragraphs"]) + "\n",
                                                    encoding="utf-8")
    (SCRIPTS / f"{sid}.plan.json").write_text(json.dumps(p, ensure_ascii=False, indent=1), encoding="utf-8")


def description(sid: str, p: dict, stories: list[dict], credits: list[str], cfg: dict) -> str:
    base = cfg.get("site", {}).get("url", "https://bangsportdaily.com").rstrip("/")
    used = [a for x in p["paragraphs"] for a in stories if a["id"] in x["ids"] and x["kind"] == "story"]
    d = datetime.fromisoformat(p["date"]).strftime("%-d %B %Y")
    title = f'{p["paragraphs"][0]["caption"]} | Daily Bulletin {d}'[:100]
    lines = [f"TITLE: {title}", "", "DESCRIPTION:",
             f"Bang Sport Daily bulletin, {d}: the day's results in under a minute.", ""]
    lines += [f"• {a['en']['headline']}: {base}/en/{a['slug']}.html" for a in used]
    lines += ["", "Narrated with an AI voice (Gemini). Facts from our stories, each reviewed by the editor before publishing.",
              "No match footage: pictures are free-licence photos and our own graphics."]
    if credits:
        lines += ["", "Photo credits:"] + [f"• {c}" for c in credits]
    tags = {"football": "#Football", "basketball": "#Basketball", "tennis": "#Tennis", "badminton": "#Badminton",
            "combat": "#MMA", "olympic": "#Olympics", "athletics": "#Athletics", "motorsport": "#F1", "cricket": "#Cricket"}
    sports = [tags[a.get("sport")] for a in used if a.get("sport") in tags]
    lines += ["", " ".join(["#Shorts", "#SportsNews"] + list(dict.fromkeys(sports)) + ["#BangSportDaily"]),
              "", "When uploading: YouTube › 'Altered or synthetic content' = No (no realistic person or event is "
              "faked; the AI voice is disclosed above). Facebook/Instagram: turn on the 'AI info' label."]
    return "\n".join(lines) + "\n"


def build(date: str | None = None, ids: list[str] | None = None, voice: str = "Charon", replace: bool = False) -> list:
    """replace=True (editor, 30 Nov 2026: "combine for the day"): one bulletin for the whole day. The day's earlier
    bulletins are removed and every story published that day goes into one video (still 60 s at most)."""
    cfg = load_config()
    date = date or today(cfg)
    if replace:
        st = _state()
        for k in [k for k in st if k.split("#")[0] == date]:
            st.pop(k)
        STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
        for d in (SCRIPTS, OUT):
            for f in d.glob(f"bulletin-{date}*"):
                f.unlink()
        log.info("Daily Bulletin %s: earlier bulletins of the day removed, making one for the whole day", date)
    stories = pick(date, ids)
    if len(stories) < MIN_STORIES:
        log.warning("Daily Bulletin %s: only %d published stories, no bulletin tonight", date, len(stories))
        return []
    st0 = _state()
    n = 1 + sum(1 for k in st0 if k.split("#")[0] == date)       # a second bulletin the same day never overwrites
    sid, key = (f"bulletin-{date}", date) if n == 1 else (f"bulletin-{date}-{n}", f"{date}#{n}")
    p = plan(cfg, date, stories)
    from . import voiceover
    made = []
    for attempt in range(3):
        write_files(sid, p, stories, cfg)
        made = voiceover.run([sid], [voice])
        mp3 = OUT / f"{sid}-{voice.lower()}.mp3"
        from .voicereel import duration
        secs = duration(mp3) if mp3.exists() else 0
        log.info("Daily Bulletin %s: %.1f s with %d stories", date, secs, len(p["paragraphs"]) - 2)
        if secs <= MAX_SECONDS or len(p["paragraphs"]) <= 2 + MIN_STORIES:
            break
        log.info("Over %d s: leaving out %s and reading again", MAX_SECONDS, p["paragraphs"][-2]["ids"][0])
        p["paragraphs"].pop(-2)
    from .clipreel import credits_for
    text = description(sid, p, stories, credits_for(p), cfg)
    (OUT / f"{sid}.txt").write_text(text, encoding="utf-8")
    st = _state()
    st[key] = {"ids": [i for x in p["paragraphs"] for i in x["ids"] if x["kind"] == "story"],
                "made": datetime.now(timezone.utc).isoformat(timespec="seconds"), "approved": False,
                "style": p.get("style", {})}
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    return made + [OUT / f"{sid}.txt"]
