"""Build subs/<id>.json from the Hebrew translation file work/<id>/he.txt, and run the QC checks.

he.txt format (one subtitle per line; lines starting with // are comments):
  #012 | טקסט                 → times of English chunk 12
  #012-#014 | טקסט            → from the start of chunk 12 to the end of chunk 14
  @01:02.30-01:05.10 | טקסט   → explicit times (used when splitting a chunk)
  A " / " inside the text forces the line break; otherwise the text is wrapped automatically.

Usage: python -I tools/build.py <id>      (exit code 1 if there are errors)
"""
import json
import re
import sys
from datetime import date
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parent.parent
MAX_LINE = 42        # characters per line
MAX_DUR = 7.5        # seconds (warning)
MIN_DUR = 0.9        # seconds (extended into the following gap when possible)
MAX_CPS = 21         # characters per second (warning)
MIN_GAP = 0.04


def t2s(x):
    parts = x.split(":")
    s = 0.0
    for p in parts:
        s = s * 60 + float(p)
    return s


def ts(t):
    m, s = divmod(t, 60)
    return f"{int(m):02d}:{s:05.2f}"


def wrap(text):
    if " / " in text:
        lines = [l.strip() for l in text.split(" / ")]
    elif len(text) <= MAX_LINE:
        lines = [text]
    else:
        best = None
        for m in re.finditer(" ", text):
            a, b = text[:m.start()], text[m.end():]
            if len(a) > MAX_LINE or len(b) > MAX_LINE:
                continue
            score = abs(len(a) - len(b)) - (6 if re.search(r"[,.:;?!]$", a) else 0)
            if best is None or score < best[0]:
                best = (score, [a, b])
        lines = best[1] if best else [text]
    return lines


def main():
    vid = sys.argv[1]
    work = ROOT / "work" / vid
    chunks = {c["id"]: c for c in json.loads((work / "chunks.json").read_text(encoding="utf-8"))}
    meta = json.loads((work / "meta.json").read_text(encoding="utf-8"))
    errors, warns, used, cues = [], [], set(), []

    for n, raw in enumerate((work / "he.txt").read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("//"):
            continue
        if "|" not in line:
            errors.append(f"line {n}: missing '|': {line}")
            continue
        ref, text = [x.strip() for x in line.split("|", 1)]
        m1 = re.fullmatch(r"#(\d+)(?:-#(\d+))?", ref)
        m2 = re.fullmatch(r"@([\d:.]+)-([\d:.]+)", ref)
        if m1:
            a, b = int(m1.group(1)), int(m1.group(2) or m1.group(1))
            if a not in chunks or b not in chunks or b < a:
                errors.append(f"line {n}: bad chunk ref {ref}")
                continue
            used.update(range(a, b + 1))
            start, end = chunks[a]["start"], chunks[b]["end"]
        elif m2:
            start, end = t2s(m2.group(1)), t2s(m2.group(2))
            for c in chunks.values():  # chunks mostly inside this span count as covered
                ov = min(end, c["end"]) - max(start, c["start"])
                if ov > 0.5 * (c["end"] - c["start"]):
                    used.add(c["id"])
        else:
            errors.append(f"line {n}: bad reference '{ref}'")
            continue
        if not text:
            errors.append(f"line {n}: empty text")
            continue
        cues.append({"start": round(start, 3), "end": round(end, 3), "text": text, "src": n})

    cues.sort(key=lambda c: c["start"])
    for i, c in enumerate(cues):
        nxt = cues[i + 1]["start"] if i + 1 < len(cues) else None
        if nxt is not None and c["end"] > nxt - MIN_GAP:
            if nxt - c["start"] < 0.3:
                errors.append(f"he.txt line {c['src']}: starts at the same time as the next subtitle ({ts(c['start'])})")
            c["end"] = round(nxt - MIN_GAP, 3)
        dur = c["end"] - c["start"]
        if dur < MIN_DUR:
            limit = (nxt - MIN_GAP) if nxt is not None else c["start"] + MIN_DUR
            c["end"] = round(min(c["start"] + MIN_DUR, max(c["end"], limit)), 3)
        lines = wrap(c["text"].replace("\n", " / "))
        if len(lines) > 2 or any(len(l) > MAX_LINE for l in lines):
            errors.append(f"he.txt line {c['src']}: too long for 2 lines of {MAX_LINE} chars → split it: {c['text']}")
        c["text"] = "\n".join(lines)
        dur = c["end"] - c["start"]
        if dur > MAX_DUR:
            warns.append(f"he.txt line {c['src']}: {dur:.1f}s on screen ({ts(c['start'])})")
        cps = len(c["text"].replace("\n", "")) / max(dur, 0.1)
        if cps > MAX_CPS:
            warns.append(f"he.txt line {c['src']}: fast reading {cps:.0f} chars/s ({ts(c['start'])}) {c['text']!r}")
        if re.search(r"[֐-׿]", c["text"]) is None and not re.fullmatch(r"[\[\]\w\s♪.-]*", c["text"]):
            warns.append(f"he.txt line {c['src']}: no Hebrew in: {c['text']!r}")

    missing = [chunks[i] for i in sorted(chunks) if i not in used and not re.fullmatch(r"\[[^\]]*\]", chunks[i]["text"])]
    for c in missing:
        errors.append(f"English chunk #{c['id']:03d} [{ts(c['start'])}] has no translation: {c['text']}")
    unclear = [c for c in cues if "[לא ברור]" in c["text"]]

    out = {
        "videoId": vid,
        "title": meta.get("title"),
        "sourceKind": meta.get("kind"),
        "lang": "he",
        "updated": date.today().isoformat(),
        "cues": [{"start": c["start"], "end": c["end"], "text": c["text"]} for c in cues],
    }
    print(f"{len(cues)} subtitles, {len(chunks)} English chunks, covered {len(used)}; "
          f"{len(errors)} errors, {len(warns)} warnings, {len(unclear)} [לא ברור]")
    for e in errors:
        print("ERROR  " + e)
    for w in warns:
        print("WARN   " + w)
    for c in unclear:
        print(f"UNCLEAR {ts(c['start'])}  {c['text']!r}")
    if errors:
        sys.exit(1)
    dest = ROOT / "subs" / f"{vid}.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"→ {dest}")


if __name__ == "__main__":
    main()
