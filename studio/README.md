# Bang Sport Daily studio (OBS)

You read the day's news on camera. OBS Studio puts you in our own studio set, with the headline, the story
picture and its credit on screen. Nothing is posted automatically: you record, trim, and upload yourself.

## What you need

- **OBS Studio** (free): https://obsproject.com
- Your laptop camera, and your phone as a second camera (free apps such as DroidCam or Camo turn a phone into a
  webcam that OBS can see). Choose one app and install it on both the phone and the laptop.
- A **green screen** behind you (a green cloth is enough), lit evenly. The studio background replaces the green.
- A clip-on microphone if you can: sound matters more than picture.

## One-time setup (about 15 minutes)

1. Download `studio/BangStudio-template.zip` from GitHub and unzip it to **`C:\BangStudio`**, so that you have
   `C:\BangStudio\template\studio-bg.png` and the other files.
2. Download a daily pack (see below) and unzip it to `C:\BangStudio` too, so that you have `C:\BangStudio\today\`.
3. In OBS: **Scene Collection → Import**, choose `C:\BangStudio\template\BangStudio.json`, then select
   "Bang Sport Daily Studio" in the Scene Collection menu.
4. Open the source **Camera (laptop webcam)** (double-click) and choose your webcam. Do the same for
   **Phone camera** with your phone app's camera.
5. If some green remains around you: right-click the camera → **Filters** → "Green screen" → raise *Similarity*
   a little.
6. **Settings for this laptop (i5-7300HQ):** Settings → Video: Base and Output resolution **1920x1080**
   (or 1280x720 if it stutters), FPS **30**. Settings → Output → Recording: Encoder **QuickSync H.264**
   (or NVENC if you have an NVIDIA card), format **mkv** (safe if OBS stops), then File → Remux to MP4.
   Close Chrome and other apps while recording, and keep the laptop plugged in.

If the import shows red/missing files, check that the folders are exactly `C:\BangStudio\template` and
`C:\BangStudio\today`.

## Every day

1. On GitHub, run **Actions → Studio rundown** (leave the date empty for today; optionally give story IDs,
   otherwise the 4 most recently published stories are used).
2. Download `output/studio/<date>.zip` and unzip it to `C:\BangStudio` (replace the old `today` folder).
   OBS updates the headlines and pictures by itself.
3. Open `C:\BangStudio\today\teleprompter.html` in the browser (Space = start/pause, arrows = speed). Put the
   window close to the camera lens.
4. Read the script and check it against the stories: it uses only facts from our published stories, but you are
   the editor, so change anything that sounds wrong.
5. Record: **1 Opening → 2 Presenter → 3 Story 1 → … → 7 Phone close-up (optional) → 8 Closing**. Each story also
   has a "full picture" scene for a cut-away.
6. Trim in CapCut or DaVinci Resolve, make the vertical Short if you want, and upload. `youtube.txt` has the
   title, description, links, photo credits and hashtags.

## Rules that still apply

- Facts only from our published, source-checked stories; no betting, no gossip, no politics.
- Pictures in the pack are the stories' video-safe pictures only (CC0, public domain, CC BY, our own graphics),
  with the credit on screen. Never add TV footage, match video or photos from Google.
- A second presenter needs their written OK to appear and to be posted.
