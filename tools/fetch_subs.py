"""Download English subtitles (manual first, auto otherwise) with timings, without the video.

Usage:
  python -I tools/fetch_subs.py <youtube-url-or-id> [--cookies-from-browser firefox]
  python -I tools/fetch_subs.py <id> --from-json3 <file.json3> [--kind auto|manual] [--title "..."]

Writes work/<id>/:
  source.json3   raw YouTube json3 captions
  words.json     [[start, end, word], ...]  (word timings; interpolated for manual captions)
  chunks.json    English units of meaning with times (what the translation lines refer to)
  chunks.txt     the same, readable:  #012 [01:02.30 → 01:07.80] text
  meta.json      title, kind (manual/auto), duration
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parent.parent
MAX_CHUNK = 6.5     # seconds
PAUSE_BREAK = 0.7   # seconds of silence that ends a chunk


def video_id(s):
    m = re.search(r"(?:v=|youtu\.be/|shorts/|live/|embed/)([\w-]{11})", s)
    if m:
        return m.group(1)
    if re.fullmatch(r"[\w-]{11}", s):
        return s
    sys.exit(f"Could not find a video ID in: {s}")


def run_ytdlp(vid, out, cookies):
    base = [sys.executable, "-m", "yt_dlp", "--skip-download", "--js-runtimes", "node", "--no-warnings"]
    if cookies:
        base += ["--cookies-from-browser", cookies]
    url = f"https://www.youtube.com/watch?v={vid}"
    info = json.loads(subprocess.run(base + ["-J", url], capture_output=True, text=True, encoding="utf-8").stdout or "null")
    if not info:
        r = subprocess.run(base + ["-J", url], capture_output=True, text=True, encoding="utf-8")
        sys.exit("yt-dlp failed:\n" + r.stderr[-1500:])
    manual = [l for l in (info.get("subtitles") or {}) if re.match(r"en(\b|-)", l) and "live_chat" not in l]
    auto = [l for l in (info.get("automatic_captions") or {}) if l in ("en", "en-orig", "en-US", "en-GB")]
    if manual:
        kind, lang, flag = "manual", manual[0], "--write-subs"
    elif auto:
        kind, lang = "auto", ("en-orig" if "en-orig" in auto else auto[0])
        flag = "--write-auto-subs"
    else:
        sys.exit("No English subtitles (manual or automatic) for this video.")
    for f in glob.glob(str(out / "dl.*")):
        os.remove(f)
    r = subprocess.run(base + [flag, "--sub-langs", lang, "--sub-format", "json3", "-o", str(out / "dl"), url],
                       capture_output=True, text=True, encoding="utf-8")
    files = glob.glob(str(out / "dl.*.json3"))
    if not files:
        sys.exit("Subtitle download failed:\n" + r.stderr[-1500:])
    Path(files[0]).replace(out / "source.json3")
    return {"title": info.get("title"), "channel": info.get("channel"), "duration": info.get("duration"),
            "kind": kind, "lang": lang}


def parse_json3(path, kind):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    words = []
    for ev in data.get("events", []):
        segs = ev.get("segs")
        if not segs:
            continue
        t0 = ev.get("tStartMs", 0) / 1000
        dur = ev.get("dDurationMs", 0) / 1000
        has_offsets = any("tOffsetMs" in s for s in segs[1:])
        if has_offsets or kind == "auto":
            for s in segs:
                w = s.get("utf8", "").replace("\n", " ").strip()
                if w:
                    words.append([t0 + s.get("tOffsetMs", 0) / 1000, None, w, t0 + dur])
        else:
            text = " ".join(s.get("utf8", "") for s in segs).replace("\n", " ")
            toks = text.split()
            if not toks:
                continue
            total = sum(len(t) + 1 for t in toks)
            acc = 0
            for tok in toks:
                words.append([t0 + dur * acc / total, None, tok, t0 + dur])
                acc += len(tok) + 1
    words.sort(key=lambda w: w[0])
    for i, w in enumerate(words):
        nxt = words[i + 1][0] if i + 1 < len(words) else w[3]
        w[1] = round(min(nxt, w[3], w[0] + 1.5), 3)
        w[0] = round(w[0], 3)
    return [[w[0], max(w[1], w[0] + 0.05), w[2]] for w in words]


def chunk(words, kind):
    chunks, cur = [], []
    for i, w in enumerate(words):
        if cur:
            gap = w[0] - cur[-1][1]
            span = w[1] - cur[0][0]
            sentence_end = re.search(r"[.?!]$", cur[-1][2]) and (cur[-1][1] - cur[0][0]) > 1.2
            if gap > PAUSE_BREAK or span > MAX_CHUNK or sentence_end:
                chunks.append(cur)
                cur = []
        cur.append(w)
    if cur:
        chunks.append(cur)
    return [{"id": i + 1, "start": c[0][0], "end": c[-1][1], "text": " ".join(w[2] for w in c)} for i, c in enumerate(chunks)]


def ts(t):
    m, s = divmod(t, 60)
    return f"{int(m):02d}:{s:05.2f}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--cookies-from-browser")
    ap.add_argument("--from-json3")
    ap.add_argument("--kind", default="auto")
    ap.add_argument("--title")
    a = ap.parse_args()
    vid = video_id(a.video)
    out = ROOT / "work" / vid
    out.mkdir(parents=True, exist_ok=True)
    if a.from_json3:
        Path(out / "source.json3").write_bytes(Path(a.from_json3).read_bytes())
        meta = {"title": a.title, "kind": a.kind}
    else:
        meta = run_ytdlp(vid, out, a.cookies_from_browser)
    words = parse_json3(out / "source.json3", meta["kind"])
    chunks = chunk(words, meta["kind"])
    meta.update(videoId=vid, words=len(words), chunks=len(chunks), last=chunks[-1]["end"] if chunks else 0)
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "words.json").write_text(json.dumps(words, ensure_ascii=False), encoding="utf-8")
    (out / "chunks.json").write_text(json.dumps(chunks, ensure_ascii=False, indent=0), encoding="utf-8")
    (out / "chunks.txt").write_text("\n".join(f"#{c['id']:03d} [{ts(c['start'])} → {ts(c['end'])}] {c['text']}" for c in chunks),
                                    encoding="utf-8")
    print(json.dumps(meta, ensure_ascii=False))
    print(f"→ {out / 'chunks.txt'}")


if __name__ == "__main__":
    main()
