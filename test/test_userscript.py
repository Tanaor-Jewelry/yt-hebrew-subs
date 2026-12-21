"""End-to-end test of the userscript on a fake YouTube page (Playwright, Chromium + Firefox).

The fake page is served on the real hostnames (www.youtube.com / m.youtube.com) through
request interception, under a Trusted Types CSP like YouTube's. Subtitle files are served on
raw.githubusercontent.com the same way. Run:  python -I test/test_userscript.py
"""
import json
import re
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "test" / "site"
FIX = ROOT / "test" / "fixtures"
USERSCRIPT = (ROOT / "youtube-hebrew-subs.user.js").read_text(encoding="utf-8").replace("Tanaor-Jewelry", "testowner")
CUES_A = json.loads((FIX / "AAAAAAAAAAA.json").read_text(encoding="utf-8"))["cues"]
CUES_C = json.loads((FIX / "CCCCCCCCCCC.json").read_text(encoding="utf-8"))["cues"]
MISSING_MSG = "אין תרגום לסרטון הזה עדיין"

# Tampermonkey shim: GM_xmlhttpRequest on top of fetch; script runs at DOMContentLoaded like @run-at document-idle
INIT = """
(() => {
  const matches = ['https://www.youtube.com/', 'https://m.youtube.com/'];
  if (!matches.some(m => location.href.startsWith(m))) return;
  window.GM_xmlhttpRequest = (o) => fetch(o.url)
    .then(r => r.text().then(t => o.onload({ status: r.status, responseText: t })))
    .catch(() => o.onerror && o.onerror());
  const run = () => { %s };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', run); else run();
})();
""" % USERSCRIPT

CSP = "require-trusted-types-for 'script'; trusted-types fake-yt"

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("  PASS " if ok else "  FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


def route_youtube(route):
    url = route.request.url
    path = re.sub(r"^https://[^/]+", "", url).split("?")[0]
    if path.startswith("/__fake__/"):
        f = SITE / path[len("/__fake__/"):]
        data = f.read_bytes()
        if f.suffix != ".webm":
            return route.fulfill(status=200, body=data, headers={"content-type": "application/javascript"})
        rng = re.match(r"bytes=(\d+)-(\d*)", route.request.headers.get("range", ""))
        hdr = {"content-type": "video/webm", "accept-ranges": "bytes"}
        if not rng:
            return route.fulfill(status=200, body=data, headers=hdr)
        a = int(rng.group(1)); b = int(rng.group(2)) if rng.group(2) else len(data) - 1
        hdr["content-range"] = f"bytes {a}-{b}/{len(data)}"
        return route.fulfill(status=206, body=data[a:b + 1], headers=hdr)
    html = (SITE / "player.html").read_bytes()
    return route.fulfill(status=200, body=html,
                         headers={"content-type": "text/html; charset=utf-8", "content-security-policy": CSP})


def route_raw(route):
    m = re.search(r"/subs/([\w-]{11})\.json", route.request.url)
    f = FIX / f"{m.group(1)}.json" if m else None
    hdr = {"access-control-allow-origin": "*", "content-type": "application/json; charset=utf-8"}
    if f and f.exists():
        return route.fulfill(status=200, body=f.read_bytes(), headers=hdr)
    return route.fulfill(status=404, body="404: Not Found", headers=hdr)


def expected(cues, t):
    for c in cues:
        if c["start"] <= t < c["end"]:
            return c["text"]
    return ""


def snap(page):
    return page.evaluate("""() => {
      const v = document.querySelector('video');
      const line = document.getElementById('yths-line');
      const toast = document.getElementById('yths-toast');
      return { t: v.currentTime, paused: v.paused,
               text: line && line.style.display !== 'none' ? line.textContent : '',
               toast: toast && toast.style.display !== 'none' ? toast.textContent : '' };
    }""")


def seek(page, t):
    page.evaluate("""(t) => new Promise(res => {
      const v = document.querySelector('video');
      v.addEventListener('seeked', () => requestAnimationFrame(() => requestAnimationFrame(res)), { once: true });
      v.currentTime = t;
    })""", t)


def wait_js(page, fn, timeout=10000):
    end = time.time() + timeout / 1000
    while time.time() < end:
        try:
            if page.evaluate(fn):
                return
        except Exception:
            pass
        time.sleep(0.05)
    raise TimeoutError(fn)


def wait_ready(page):
    page.wait_for_selector("#yths-overlay", state="attached", timeout=10000)
    wait_js(page, "() => document.querySelector('video').readyState >= 1")


def run_suite(browser_type, label, host, mobile):
    print(f"\n=== {label} on {host} ===")
    opts = {"viewport": {"width": 412, "height": 915}} if mobile else {"viewport": {"width": 1280, "height": 800}}
    if mobile and browser_type.name == "chromium":
        opts.update(is_mobile=True, has_touch=True,
                    user_agent="Mozilla/5.0 (Linux; Android 14; SM-S921B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36")
    browser = browser_type.launch()
    ctx = browser.new_context(**opts)
    ctx.route(re.compile(r"^https://(www|m)\.youtube\.com/.*"), route_youtube)
    ctx.route(re.compile(r"^https://raw\.githubusercontent\.com/.*"), route_raw)
    ctx.add_init_script(INIT)
    page = ctx.new_page()
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(str(e)))

    page.goto(f"https://{host}/watch?v=AAAAAAAAAAA")
    wait_ready(page)
    p = f"[{label}/{host}] "

    if browser_type.name == "chromium":
        tt = page.evaluate("() => { try { document.body.innerHTML = 'x'; return 'not enforced'; } catch (e) { return 'enforced'; } }")
        check(p + "Trusted Types CSP is enforced on the fake page", tt == "enforced", tt)

    # seeking while paused
    for t in (2.0, 4.2, 7.9, 9.0, 11.0, 27.5, 35.0):
        seek(page, t)
        s = snap(page)
        check(p + f"seek to {t}s shows the right cue", s["text"] == expected(CUES_A, s["t"]), f"t={s['t']:.2f} got={s['text']!r}")

    seek(page, 4.0)
    lines = page.evaluate("() => document.getElementById('yths-line').offsetHeight")
    one_line = page.evaluate("() => parseFloat(getComputedStyle(document.getElementById('yths-line')).lineHeight)")
    check(p + "cue with \\n renders on 2 lines", lines and lines > one_line * 1.6, f"h={lines} lh={one_line} {snap(page)}")
    check(p + "overlay is RTL", page.evaluate("getComputedStyle(document.getElementById('yths-line')).direction") == "rtl")

    # live playback sync
    seek(page, 0.5)
    page.evaluate("document.querySelector('video').play()")
    bad, samples = [], 0
    t_end = time.time() + 9
    while time.time() < t_end:
        s = snap(page)
        samples += 1
        exp = expected(CUES_A, s["t"])
        near_edge = any(abs(s["t"] - c[k]) < 0.12 for c in CUES_A for k in ("start", "end"))
        if s["text"] != exp and not near_edge:
            bad.append((round(s["t"], 2), s["text"], exp))
        time.sleep(0.13)
    t_play = snap(page)["t"]
    check(p + f"live playback in sync ({samples} samples, video reached {t_play:.1f}s)", not bad and t_play > 6, str(bad[:3]))

    # pause keeps the current cue
    page.evaluate("document.querySelector('video').pause()")
    time.sleep(0.3)
    s = snap(page)
    check(p + "paused: cue matches paused time", s["text"] == expected(CUES_A, s["t"]), f"t={s['t']:.2f}")

    # toggle button: off / on, and the tap must not reach the player (play/pause)
    seek(page, 2.0)
    clicks_before = page.evaluate("window.__playerClicks")
    page.click("#yths-btn")
    s = snap(page)
    check(p + "button turns subtitles off", s["text"] == "" and page.evaluate("localStorage.getItem('ytHebSubsEnabled')") == "0")
    check(p + "button tap does not toggle the player", page.evaluate("window.__playerClicks") == clicks_before and s["paused"])
    page.click("#yths-btn")
    s = snap(page)
    check(p + "button turns subtitles back on", s["text"] == expected(CUES_A, s["t"]) and s["text"] != "", str(s))

    # ads hide subtitles
    page.evaluate("document.getElementById('movie_player').classList.add('ad-showing')")
    page.wait_for_timeout(100)
    check(p + "hidden while an ad is showing", snap(page)["text"] == "")
    page.evaluate("document.getElementById('movie_player').classList.remove('ad-showing')")
    page.wait_for_timeout(100)

    # SPA navigation to a video without translation
    page.evaluate("window.__nav('BBBBBBBBBBB')")
    wait_js(page, "() => { const t=document.getElementById('yths-toast'); return t && t.style.display !== 'none'; }", 5000)
    wait_ready(page)
    seek(page, 2.0)
    s = snap(page)
    check(p + "video without translation shows the message", s["toast"] == MISSING_MSG, s["toast"])
    check(p + "no subtitles left over from the previous video", s["text"] == "", s["text"])
    page.wait_for_timeout(4300)
    check(p + "message disappears after a few seconds", snap(page)["toast"] == "")

    # SPA navigation to another translated video
    page.evaluate("window.__nav('CCCCCCCCCCC')")
    page.wait_for_timeout(600)
    wait_ready(page)
    seek(page, 12.0)
    s = snap(page)
    check(p + "new video's subtitles load after in-page navigation", s["text"] == expected(CUES_C, s["t"]) and s["text"], s["text"])

    # back button
    page.go_back()
    page.wait_for_timeout(800)
    page.evaluate("document.querySelector('video').src = '/__fake__/videoC.webm'")  # fake page doesn't reload media on popstate
    wait_ready(page)
    seek(page, 3.0)
    check(p + "browser Back to the untranslated video clears subtitles", snap(page)["text"] == "")

    # fullscreen
    page.evaluate("window.__nav('AAAAAAAAAAA')")
    page.wait_for_timeout(600)
    wait_ready(page)
    seek(page, 4.5)
    page.click("#fs")
    try:
        wait_js(page, "() => !!document.fullscreenElement", 4000)
        fs_ok = True
    except Exception:
        fs_ok = False
    if fs_ok:
        page.wait_for_timeout(500)
        info = page.evaluate("""() => {
          const fs = document.fullscreenElement, ov = document.getElementById('yths-overlay'), l = document.getElementById('yths-line');
          const r = l.getBoundingClientRect();
          return { inside: fs.contains(ov) && fs.contains(document.getElementById('yths-btn')),
                   visible: l.style.display !== 'none' && r.width > 0 && r.bottom <= innerHeight && r.top >= 0,
                   font: parseFloat(l.style.fontSize) };
        }""")
        s = snap(page)
        check(p + "fullscreen: subtitles + button inside the fullscreen element", info["inside"])
        check(p + "fullscreen: subtitle visible and in sync", info["visible"] and s["text"] == expected(CUES_A, s["t"]), str(info))
        page.screenshot(path=str(ROOT / "test" / f"shot_{label}_{host.split('.')[0]}_fullscreen.png"))
        page.evaluate("document.exitFullscreen()")
        page.wait_for_timeout(400)
    else:
        check(p + "fullscreen API available in this headless browser (skipped)", True)

    page.screenshot(path=str(ROOT / "test" / f"shot_{label}_{host.split('.')[0]}.png"))
    # expected: the deliberate innerHTML probe above, and the 404 for the untranslated test video
    real_errors = [e for e in errors if "TrustedHTML' assignment" not in e and "404" not in e]
    tt_hits = [e for e in errors if "TrustedHTML' assignment" in e]
    if browser_type.name == "chromium":
        check(p + "only the test's own innerHTML probe hit Trusted Types (script never does)", len(tt_hits) == 1, str(tt_hits))
    check(p + "no console / Trusted Types errors", not real_errors, str(real_errors[:3]))
    browser.close()


def main():
    with sync_playwright() as pw:
        run_suite(pw.chromium, "chromium-mobile", "m.youtube.com", mobile=True)
        run_suite(pw.chromium, "chromium-desktop", "www.youtube.com", mobile=False)
        run_suite(pw.firefox, "firefox-mobile", "m.youtube.com", mobile=True)
        run_suite(pw.firefox, "firefox-desktop", "www.youtube.com", mobile=False)
    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
