# Compliance checklist: Google Search, AdSense, privacy and copyright

> **Binding short version for every agent: [AGENTS.md](AGENTS.md).**

This file records what Bang Sport Daily does to stay within the rules, and what you still need to do before
running ads. It is a practical guide, not legal advice. Policies change, so re-check them before applying
for monetization.

## 1. Google Search: AI content and spam policies

| Rule | What the system does |
|---|---|
| AI content is allowed if it is helpful and original (Google, Feb 2023) | Stories add context, history and your view, not just a rewording of the news |
| **Scaled content abuse** (2024, updated 2026): no mass-produced or automatically reworded pages | Only 5 stories a day, every one approved by a person. An **originality check** compares each story with its source text, rewrites it once if it repeats too much, and flags it in your review if it still does |
| **Fact-check AI content before publishing** (Google guidance, 1 Oct 2026) | Nothing is published automatically. Every draft comes with a "Check before publishing" list and a fact-check checklist in Telegram and email |
| **No deceptive authorship.** "Made-up names" are called deception (Google, 1 Oct 2026) | Default byline is the real author ("By Mak"), with an author page and bio. Invented columnist names are off (`bylines: author`) |
| Who, how and why: be clear about how content is made | Every story says "AI-assisted · reviewed by the author" and links to the **Editorial policy** page |
| Thin or empty pages | Empty section pages get `noindex` and are left out of the sitemap |
| Structured data must be truthful | NewsArticle data names the real author, the publish date and the modified date |

**Your part:** actually check the facts before you approve a story. If a story is weak, reject it.
Quality matters more than quantity.

## 2. AdSense: before you apply

- [ ] **Own domain.** AdSense effectively needs a domain you own (for example `bangsportdaily.com`, about $10 a year). A `github.io` address is GitHub's domain, not yours.
- [ ] **Move hosting.** GitHub Pages' terms say Pages is *not allowed to be used as a free web-hosting service to run your online business*. Before showing ads, move the `docs/` folder to Cloudflare Pages or Netlify. Both are free and allow commercial sites. Then set `custom_domain` in `config.yaml`.
- [ ] **Enough content.** Have at least 30–50 good, original stories published over several weeks.
- [ ] **Required pages.** About, Editorial policy, Privacy, Terms and Contact already exist. Set `contact_email` in `config.yaml` to a real address you read.
- [ ] **Turn off the "Around the world" box** (`wire_box: false`). Some RSS feeds, such as BBC's, are for non-commercial use only.
- [ ] **Consent.** Visitors from the EEA, the UK and Switzerland must see a **Google-certified consent banner** before ad cookies are set. Use the free "Privacy & messaging" CMP inside AdSense and switch it on before ads go live.
- [ ] **Privacy policy.** Update the Advertising section on the day ads start.
- [ ] **After approval,** set `adsense_client: "ca-pub-…"`. The site then adds the AdSense script and `ads.txt` automatically.
- [ ] **Age.** You must be 18 or older and the account holder.

## 3. Copyright

- **Text.** Stories are original writing. Quotes are short, exact and attributed. Never paste whole articles.
- **Photos.** Only Wikimedia Commons files with free licences (CC, public domain). Logos, flags and "fair use" files are skipped automatically. Each photo shows its author, licence and source link, as the licences require. Never add photos from Getty, Reuters, AP or club websites. Use the most recent free photo available, even if it is not from the exact event (the standards check warns when a news cover photo is more than 3 years older than the story).
- **No AI images of real people.** They can mislead readers and break platform rules.
- **Fonts.** Self-hosted under the SIL Open Font License (the licences are in `sportnews/fonts/`).
- **Takedown requests.** Answer them quickly through the contact address, and remove the item if the request is valid.

## 4. Privacy

- No accounts, no forms, no analytics and no cookies of your own at the moment.
- Fonts are served from your own site (no Google Fonts), so visitor IP addresses are not sent to Google for fonts. A German court fined a site for embedding Google Fonts in 2022.
- Photos load from Wikimedia, and the privacy policy says so.
- If you add analytics later (for example Google Analytics), that also needs consent in the EU, the UK and Switzerland. Update the privacy policy when you do.

## 5. Social platforms

- **Facebook monetization** excludes "unoriginal content". Post your own stories and summaries, not copies of other outlets' posts.
- **Telegram** channel ads and revenue sharing have their own rules. Keep posts free of gambling promotion and misleading claims.
- **Voiced Reels (27 Nov 2026, editor):** only on the editor's request, for big names with enough free photos; normal
  stories keep the plain Facebook post text. Reason: free video-safe photos (no share-alike) exist mainly for famous
  athletes (Davis Cup players: all CC BY-SA), and a Reel without real photos adds little. The voice is AI: say so in the
  caption and use Meta's "AI info" label; the script uses only facts from the reviewed story; each take is checked by a
  transcript (on 27 Nov a voice read its instruction aloud).
- **Betting.** Betting content is blocked in `config.yaml`. Gambling ads and content are restricted almost everywhere, including AdSense.

## 6. Ongoing habits

1. Review every draft and use the checklist.
2. Reject gossip, rumours and stories you cannot verify.
3. Correct mistakes quickly and note the correction.
4. Keep the author bio truthful. Don't claim credentials you don't have.
5. Re-read Google's Search Essentials and the AdSense Program policies every few months.

## Editorial standards check (automatic)

`sportnews/standards.py` checks every story for three things. The limits are in `config.yaml` under `standards:`.

| Area | Examples of what is checked | Level |
|---|---|---|
| Ethics | betting content, first-person lines, opinion/sermon phrases ("Rest in peace", "watching from..."), private life, unconfirmed death dates | BLOCK / WARN |
| Professionalism | clickbait or all-caps headlines, copied text, thin content, missing subheadline, "today/yesterday", clichés | BLOCK / WARN / INFO |
| Up-to-date sources | no sources, blogs/social only, fewer than 2 sources for news, no major outlet, sources older than the story, old drafts, broken links | BLOCK / WARN |
| Translations | Chinese/Russian older than an English correction | WARN |

- Drafts: the result is in the Telegram/email review message.
- Publishing: ⛔ BLOCK stops the Publish workflow. Fix the story, or choose `publish-anyway` after checking it yourself.
- Weekly: the **Weekly standards audit** workflow (Mondays 08:17 Cambodia time) re-checks all stories, opens every source link and saves `data/audit.md`.
- By hand: `python -m sportnews check <ID>` or Actions › Weekly standards audit › Run workflow.

## Fact sources and auto-rejection (update 23)

- **History ("On this day")** stories start from Wikipedia's dated "On this day" list, with the Wikipedia article(s) as sources. The date can't be guessed. Tragedies (deaths, disasters) are skipped for this feature. If no sport event is listed for the day, no history story is written.
- **Life stories** start from the athlete's Wikipedia article. The AI may only use facts found there or in web search, and never invents childhood scenes, family details, quotes or feelings.
- A story written **from AI memory alone** (no web search, no source text) is ⛔ blocked.
- **Auto-reject**: AI drafts with a ⛔ problem, too few words, or (news) fewer than 2 sources are marked rejected and never sent for review. Your own inbox stories are never auto-rejected. Reasons are saved in the story's `auto_rejected` field and in the run log.
- **3 stories a day**: 2 news + one feature (history and life story on alternating days).

## Photos: right person, licence, official posts (21 Nov 2026)

- **Only photos we have the right to use.** A picture found on Google Images, a club website or the AFF site is *not* free to use. AdSense does not allow ads next to copyrighted material used without permission. Use free-licence Wikimedia photos, our own score cards, photos with written permission (`photos.yaml`, `license: "Used with permission"`), or official posts embedded as below.
- **Photo check before publishing.** Every new draft's photos get free rule checks (wrong Wikipedia page, drawings/old portraits, non-sport scenes) and a Gemini look. 🔴 wrong = ⛔ BLOCK, 🟠 = look by eye. One-minute review: `data/photo-review.md`. Re-run: Actions › Photo check.
- **Getty Images embeds** (`code:` in `photos.yaml`): free for editorial (news) use inside Getty's own viewer only; Getty may show ads in the viewer, track viewers and remove a photo at any time. Never download, screenshot or crop a Getty photo, and never use it as the cover. Click-to-load like the posts below.
- **Official Instagram/Facebook posts** (`embeds:` in `photos.yaml`, use the post's "Copy link"): the picture stays on the club's account and is credited to it. It is never the cover photo and is never copied to our site.
- **YouTube videos** (`embeds:` in `photos.yaml`, the video link or its embed code; added 8 Dec 2026 at the editor's request for Lorn Panha's K-1 fight): shown with YouTube's privacy-enhanced player (youtube-nocookie.com), click-to-load like the posts, never downloaded or copied. Prefer the rights holder's own channel (the promotion, league or club); never a re-upload of TV footage.
- **Photo waiver (editor's rule, 26 Nov 2026).** The 2-picture minimum stays. When no second free photo exists, or
  the editor prefers no picture, the editor records it in `photos.yaml` as `photo_waiver: "accepted: no free photo"`
  (or e.g. "no picture by editor's choice"). The standards check and the weekly audit then list it as ℹ️ INFO with the
  note instead of ⛔ BLOCK / ⚠️ WARN, so the audit shows only real problems. Only the editor adds a waiver; a WRONG
  photo is never waived. First waivers: `2026-11-24-news-0390f5`, `2026-11-24-news-95243b`, `2026-11-24-news-98e731`,
  `2026-11-21-news-14e91f` (accepted: no free photo) and `2026-11-06-news-af8895` (no picture by editor's choice).
- **Click-to-load until AdSense (editor's decision, 21 Nov 2026).** Embedded posts load only when the reader clicks "Show the post", because Meta sets cookies when a post loads and the privacy policy says the site uses no cookies. **When AdSense goes live:** add a Google-certified consent tool (CMP) for EEA/UK/Switzerland visitors, update the privacy policy (cookies: AdSense + Meta embeds), and only then let embedded posts load automatically for visitors who consent. Until then, keep click-to-load.

## Talking Points pages (added 24 Nov 2026)

The Talking Points page (`/en|zh|ru/talking-points.html`) and the home-page box are built automatically from other
outlets' headlines, with links. To stay within Google's rules:

- **No ads, ever, on the Talking Points pages.** AdSense does not allow ads on "replicated content": content copied
  from other sites, or automatically generated, without added value or manual review. `site.NO_ADS` keeps the
  AdSense code off these pages even after `adsense_client` is set.
- **Not indexed** (`noindex,follow`) and not in the sitemap, so Google does not judge the site by an automatic list
  (spam policies: scraped / combined RSS content). Google still follows its links to our own stories.
- **Our own headlines, outlets' links (editor, 26 Nov 2026).** Each item shows a short neutral headline written in
  our own words (`talking.own_headlines`: facts from the outlets' headlines only, no clickbait, no questions or
  exclamation marks, ≤110 characters, in EN/ZH/RU; refused if it repeats an outlet headline or a 6-word run of it).
  When the AI is unavailable, a plain label of names and sport is shown ("Liverpool, Club Brugge: Football"), never
  the outlet's wording. The outlets' names and links stay as the sources. Never article text. Betting and tipster
  sites are never counted or linked, and betting brand names are left out of the labels.
- **Our own value:** talking points we have covered show an "Our story" card (our headline, our reviewed summary,
  a link) and are listed first. When most top items carry our own stories, indexing can be reconsidered — ads stay off.
- **Share buttons are plain links** (Facebook, WhatsApp, X, Telegram, VK, Weibo): no third-party scripts or cookies.
- **Google News RSS (checked 24 Nov 2026):** every Google News feed says it is made available only for showing
  results "within a personal feed reader for personal, non-commercial use" and that any other use is prohibited. So:
  - the public Talking Points page and home box use **only stories from publishers' own feeds** (BBC, Guardian,
    ESPN, Sky, MMA Junkie, Sherdog, Championat, Sports.ru, ...), never Google News items;
  - published stories never show Google News links: `gnlinks.fix_sources` replaces them with the outlet's own
    address (when a link can't be resolved, the source name is shown without a link);
  - Google News searches are still used privately, as an editor's research tool, to discover stories (the
    editor's Telegram list and the writer). Every published fact is cited to the original outlet.
  - **Before applying for AdSense:** replace the remaining Google News searches (Kun Khmer, Cambodia, Southeast
    Asia, Chinese and Russian combat) with direct feeds or official sources where possible.

## Editor's articles: length, pitches, publishing words (11 Dec 2026)
- Reason: with Gemini writing paused (7 Dec), the editor reviews every pitch and article himself and wants less to
  read and more value per story. Details in AGENTS.md rule 5 ("Pitches and editor's articles").
- Short and sharp: about 300-400 words, outcome first; the 250-word news minimum still applies.
- Pitches must differ from the big outlets (Southeast Asian/Cambodian angle or non-English reporting); a global
  event alone is not enough.
- "Post now" = publish once the checks pass, without pre-review; "post tonight" = draft now, publish about 20:00
  after re-checking the facts. Still only on the editor's word for that story (rule 1).
