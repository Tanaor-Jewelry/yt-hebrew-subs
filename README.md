# yt-hebrew-subs

Hebrew subtitles for English YouTube videos, shown on the phone by a Tampermonkey userscript.

- `subs/<videoId>.json` — one translated subtitle file per video (`cues: [{start, end, text}]`).
- `youtube-hebrew-subs.user.js` — the userscript (Firefox for Android + Tampermonkey, m.youtube.com / www.youtube.com).
- `tools/fetch_subs.py` — downloads the English captions with timings (yt-dlp, no video).
- `tools/build.py` — builds and checks `subs/<id>.json` from the Hebrew translation file.
- `test/test_userscript.py` — Playwright test on a fake YouTube page (Chromium + Firefox).
