# Rules for every agent working on Bang Sport Daily

These rules apply to every AI agent, Claude session, script and helper that writes, edits, publishes or changes
anything in this repository or on bangsportdaily.com. They sum up decisions the editor (Mak) has made. Details and
reasons are in `COMPLIANCE.md`; this file is the short, binding version. **When a rule and a request conflict,
stop and ask the editor.** When in doubt, do not publish.

## 1. The editor decides

1. Nothing is published, rejected or posted without the editor's explicit "publish" / "reject" for that story.
   `publish.auto_publish` stays `false`.
   **Daily target: the best 4 stories per day are published** (editor, 28 Nov 2026); more only on special days when
   the editor asks. Each day, pick the strongest drafts (Cambodia/SEA first, fresh, at least 2 solid sources, facts
   checked), show them to the editor, and suggest rejecting weak or stale ones. Still nothing goes out without his OK.
2. WhatsApp, Telegram and other social posts are written as drafts for the editor; the editor posts them
   (unless the editor has turned on automatic posting for that platform). **Facebook: the account was permanently
   disabled by Meta on 28 Nov 2026** (review unsuccessful, no further review). No Facebook posting, no API calls, all
   Facebook links removed from the site (`site.facebook_url: ""`), and never suggest creating a new Facebook,
   Instagram or Threads account (Meta's terms forbid a new account after a disable without Meta's permission).
   **Bluesky: automatic posting ON (editor, 28 Nov 2026)**: one English post per published story (link card,
   our own social text), account self-labelled "bot"; it never likes, follows or replies (`publish.bluesky`).
   Flipboard reads our RSS feeds.
   Readers' own "share on Facebook" buttons and click-to-load embeds of other pages' official posts stay. History: Were ON since 25 Nov 2026, and they go out only when the editor publishes a story. Facebook groups: always by hand.
   Facebook items (Page posts and Reels alike) are spaced 2.5 hours apart (editor, 26 Nov 2026: 2–3 hours, was
   90 min) and never 05:00–06:00 Phnom Penh time (editor, 26 Nov 2026: night posts 00:00–05:00 allowed, was
   00:00–06:00 quiet) (`facebook_gap_minutes`, `facebook_quiet_hours`): a batch is *scheduled* on the Page, not
   posted at once. Don't bypass the spacing. The editor can re-order the queue with `facebook.yml` mode `requeue`.
   **Voiced Reels (AI presenter, photos or our own graphics) are made only when the editor asks**, for a story about
   a big name with enough free photos (editor, 27 Nov 2026). Never make one on your own. For every other story the
   usual social post text (Telegram, WhatsApp) is written for the editor, as before. How: script `voiceover/<id>.en.txt` (facts only from
   the reviewed story), captions `<id>.en.captions.txt`, pictures `<id>.photos.yaml` (Commons CC0/PD/CC BY only, or our
   own graphics), then run `voiceover.yml` (male voice Charon preferred); find free photos with `reel-photos.yml`. Every
   take is checked by a transcript; say "AI voice" in the caption and use Meta's "AI info" label.
   **Daily Bulletin PAUSED (editor, 9 Dec 2026): no nightly run; made only when the editor asks** (Actions › Daily
   Bulletin video › Run workflow, tick "make"; it costs Gemini even before approval). Format when made:
   **Daily Bulletin (editor, 30 Nov 2026)**: every night at 23:00 Cambodia time `bulletin.yml` makes one
   clipping-style vertical video (YouTube Shorts, Reels, Instagram) of the day's results, **English only, 60 seconds
   at most**. Only stories the editor has published (never drafts, held or rejected ones), each in one bulletin
   only. Caption lines come from the published text: every number and name must be in that story, and a second
   Gemini check compares each line with its story; a failing line falls back to the story's subheadline. Pictures:
   video-safe free licences only (no share-alike) with the credit on screen, or our own cards and graphics; never
   match footage, TV screenshots, Getty or social-media images. "AI voice" on every frame and in the description.
   **Nothing is posted automatically**: the video and its description (`output/voice/bulletin-<date>.txt`) wait
   for the editor's approval. The editor approved the format (30 Nov 2026) and left the look to Claude: each night
the accent colour, hook animation, caption size, pace and graphic pattern change (`bulletin.choose_style`; never the
same colour or hook as the night before), the BANG logo stays. Vary the hook and running order (the code does); when the editor records himself in
   the studio, his opening can replace the AI hook (repetitive AI-only videos risk YouTube monetisation).
   Facebook itself sometimes notifies the editor with a "Create event" form built from one of our posts (its own
   suggestion, with a made-up date). Nothing is created until someone clicks "Create event". Tell the editor to
   close it, and never create Facebook events from stories. Events only for real dated happenings (a watch
   party, a fight night), and only when the editor asks.
   **Drafts and repeats (editor, 1 Dec 2026):** at most 6 AI drafts per Google billing day
   (`daily_plan.max_drafts_24h`). A topic we already have (last 3 days: published, draft or rejected, in any
   language, including reactions and other angles on the same event) is never written: word checks first, then one
   short AI check of all candidates before any draft is paid for (`pipeline.ai_repeat_filter`). If a repeat is still
   written, news writing PAUSES for the rest of that run (log line "PAUSED") and Claude tells the editor.
   Regional quota (same day): Global 30, Southeast Asia 30, China 20, Cambodia 20, Russia 0.
   Since 2 Dec 2026: the quota is counted from 2 Dec (news only), a 0% region is never written, at most 1 Chinese
   news story a day (`regions.daily_cap`), and the "at least 1 Asian story" rule applies once a day, not once a run.
3. Never delete stories, photos, feeds or settings the editor made without being asked. Reject instead of delete.
4. Report problems honestly, including your own mistakes. Never claim a check passed if you did not run it.

## 2. Sources and facts

1. Every news story needs **at least 2 independent outlets** (different websites), and every fact must come from a
   source given to the writer: never from AI memory. History and life stories use Wikipedia and named sources.
2. Credit the **original outlet** with its own link. **Never show a Google News link** on the public site; Google
   News feeds are for personal use only (they may be used privately to discover stories).
3. Betting, tipster and odds sites are never a source, never linked, never counted.
4. No politics, no gossip, no betting content, no clickbait or all-caps headlines.
5. **Criminal allegations, arrests and court cases about named people: reject** unless there is an official charge
   or court/prosecutor statement, and even then write only what officials said. Health details only when the person
   or their club made them public. Extra care with anyone under 18.
6. Check duplicates before writing: same match (ignoring "U-17", "FC" etc.), same headline, or a story we already
   published or rejected in the last 3 days.
7. Off-audience topics are skipped: American/Canadian football (also in history stories), US college and school
   sport, fantasy sport.
   Exception kept by the editor (28 Nov 2026): the published history story `2026-11-12-hist-4f230f` (Pudge
   Heffelfinger, from before this rule) stays online. Do not write new American football stories.

## 3. Writing

1. Third-person sports journalism in clear English, then Chinese (Simplified) and Russian versions.
2. **Original wording only.** Never copy sentences from sources; the originality check blocks 8-word overlaps.
   Quotes must be short, in quotation marks and attributed.
3. Each story carries the author byline and the "AI-assisted · reviewed by the author" note; the standards check,
   auto-reject and photo check must pass (or the editor approves "publish-anyway" for a photo-only problem).
4. Headlines ≤110 characters, search titles within each language's limit, minimum lengths per story type.

## 4. Photos and media

1. Use only: Wikimedia Commons photos with a free licence (CC BY, CC BY-SA, CC0, public domain, GFDL, Free Art
   License) **with credit**; logos only when public domain; our own score and fight cards.
2. Official Instagram, Facebook and X posts and Getty Images photos only as **click-to-load embeds**, never copied
   and never the cover.
   YouTube videos too (editor, 8 Dec 2026: Lorn Panha's K-1 fight video): privacy-enhanced player
   (youtube-nocookie.com), loaded only on the reader's click, via `embeds:` in `photos.yaml`.
3. Never use Google Images, club or league websites, agency photos, TV screenshots or match footage.
4. The photo must show the right person or place. If the photo check says WRONG, remove it. Photo changes go in
   `photos.yaml`, never by editing images by hand.
5. At least 2 relevant pictures per story. Only the editor can waive this, with a `photo_waiver:` note in
   `photos.yaml` (e.g. "accepted: no free photo", "no picture by editor's choice"); the standards check and the
   audit then show it as INFO with the note. Never add a waiver on your own, and never waive a WRONG photo
   (editor, 26 Nov 2026).

## 5. Ads and monetisation (AdSense and all other programmes)

1. **No ads on pages that are mostly other outlets' content**: the Talking Points pages never load ad code
   (`site.NO_ADS`). Never add ad code there.
2. Before AdSense goes live: a Google-certified consent tool for visitors in the EEA, UK and Switzerland, and an
   updated privacy policy. Until then the site sets **no cookies** and loads no third-party scripts except on a
   reader's click (embeds).
3. Never place ads in a way that invites accidental clicks, never ask anyone to click ads, never click our own ads,
   never buy fake traffic, never use auto-refresh or pop-ups.
4. Every page with ads must have our own original content as its main content.
5. Sponsored content and affiliate links must be clearly labelled. **No betting, gambling or tipster sponsors,
   ever.** Sponsors never decide what we report.
6. The same rules apply to other ad networks (Ezoic, Mediavine, etc.), which are usually stricter.

## 6. Talking Points pages

1. Built automatically from **publishers' own feeds only**; at least 2 independent websites per item; items with
   no new report for 24 hours drop off.
2. Not indexed (`noindex,follow`), not in the sitemap, no ads. Never article text. Headlines are **our own**
   neutral words (facts only, no clickbait, ≤110 characters, EN/ZH/RU), never an outlet's wording; the outlets'
   names and links stay as the sources. Without AI, a plain label ("Liverpool, Club Brugge: Football") is shown
   (editor, 26 Nov 2026).
3. Our own source label (Widely reported / Confirmed / Unconfirmed) comes first; readers' opinions are only on
   social media and are labelled as theirs. Our reviewed stories are shown first as "Our story".
4. Share buttons are plain links (no Meta/X/other scripts).

## 7. Privacy and security

1. Never commit secrets (API keys, tokens, passwords); they live only in GitHub Actions secrets.
2. Collect no visitor personal data. Comments or accounts on our own site need the editor's decision, a privacy
   policy update and moderation first.
3. Never put private information about real people (addresses, phone numbers, family details) in any story.

## 8. Working on the code

1. Run `python -m pytest -q tests` before every push; all tests must pass.
2. Never edit `docs/` by hand: change the code or data, then rebuild (`python -m sportnews site`).
3. Never force-push or rewrite history. Commit messages end with the attribution lines required by the session.
4. Start workflows **one at a time** (publish, then reject, then others) and wait for each to finish: parallel
   runs overwrite each other's saved data.
   **Before starting any publish, reject, import or rebuild, check that no scheduled run is in progress**
   (`gh run list --limit 5`; the daily runs start at 15:37, 18:37 and 21:37 Cambodia time and take about 6-10 min).
   If one is running, wait for it to finish. The shared concurrency group did not stop this: on 4 Dec 2026 a publish
   started during the 21:37 run, the run's draft was not saved, and the run had to be repeated (one extra AI draft).
   Also push inbox fix files only when no run is in progress, and check the import's log ends with "Imported".
5. **Gemini writing is paused (editor, 7 Dec 2026).** `daily_plan` in config.yaml has news, history and life stories
   at 0: too many Gemini drafts were rejected. Do not switch them back on without the editor's word. Instead, the
   agent pitches the best 1-2 stories a day (from the trending radar, which keeps running, and its own research):
   big, comprehensive pieces (up-to-date news, an event, or a life story), with an outcome or Southeast Asian angle.
   Global / Western stories only for particular big events (a World Cup or major final, a Grand Slam, the Olympics,
   a world championship, a title decider, a record, a major transfer or retirement), not routine results.
   Once the editor picks one, the agent researches it, writes it as an editor's article in `inbox/`, and publishes
   only on the editor's word. Gemini still does the small jobs (Chinese translation on import, photo checks, radar).
   **Pitches and editor's articles (editor, 11 Dec 2026):**
   - Stories are **short and sharp**: about 300-400 words, a clear headline, the news and the outcome first, no
     padding (minimum 250 words for news still applies). Pitches are short too: numbered, verified facts with links,
     ending "Reply with the number(s) you want written."
   - Every pitch must be genuinely different from the big outlets. A global event alone is not enough (Fury v Joshua
     was turned down): find the Southeast Asian or Cambodian side, or a story reported mainly in another language
     (e.g. Indonesia's Guinness record, from Indonesian outlets). If the editor finds no pitch interesting, research
     again later the same day with fresh topics, never re-pitch the rejected ones.
   - "Post now" from the editor means publish the article as soon as it passes the checks, without sending the
     text for review first. "Post tonight" means import it as a draft now and publish in the evening, between the
     18:37 and 21:37 runs (e.g. 20:00), after a quick check for new developments; if the facts have changed, hold it
     and tell the editor. A story that cannot be ready for review in time is dropped, not rushed.
   - After publishing, the editor may ask for captions: one per story, a hook line, 2-3 facts from the story only,
     the story link, and hashtags.
5. Keep `COMPLIANCE.md` and this file up to date when a rule changes, with the date and the reason.

## Languages and Google (editor, 1 Dec 2026)
- New stories are written in English and Chinese only (`languages.others: [zh]`); Russian is retired (Google shows no
  ads in Russia, and the site was not reliably reachable there). Existing Russian pages stay online.
- Chinese and Russian pages stay on the site and on Telegram but are kept out of Google and Bing
  (`seo.noindex_langs`: no-index, not in sitemaps or IndexNow, no hreflang to them), so search engines judge the
  English site. Reversible by emptying the list. A Spanish version is planned only after AdSense approval, with
  Spanish-specific story choices and a human check, not as bulk machine translation.
- Single stories out of Google (`seo.noindex_articles`): 27 widely-available life stories, history pieces and
  overtaken previews (editor, 1 Dec 2026). Standing rule `seo.old_news`: global and Russian news published from
  1 Dec 2026 leaves Google 14 days after publishing; Cambodian, Southeast Asian and Chinese stories, features and
  analysis stay indexed (`seo.keep_indexed` for exceptions). All stay on the site.

