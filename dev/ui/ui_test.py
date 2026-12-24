"""Browser test of the PDA page: library, books folder, playback, downloads, Kiwix, phone layout."""
import sys, time
from playwright.sync_api import sync_playwright

URL = sys.argv[1]
OUT = sys.argv[2]
errors = []

def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        errors.append(msg)

with sync_playwright() as p:
    b = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
    pg = b.new_page(viewport={"width": 1400, "height": 900})
    pg.on("pageerror", lambda e: errors.append(f"JS error: {e}"))
    pg.goto(URL)
    pg.wait_for_function("modelReady === true", timeout=60000)
    check(pg.is_visible("#booksBtn") and pg.is_visible("#kiwixBtn"), "NOMAD source buttons shown")
    check(pg.text_content("#version") == "0.1.5", "version shown")
    pg.screenshot(path=f"{OUT}/1-desktop-start.png")

    # Books folder -> open the PDF
    pg.click("#booksBtn")
    pg.wait_for_selector("#modalList li:not(.empty)")
    names = pg.locator("#modalList li .title").all_text_contents()
    check(set(names) >= {"field-water-guide", "fire-craft", "radio-checklist"} and "ignore-me" not in names,
          f"books folder lists readable files only: {names}")
    pg.screenshot(path=f"{OUT}/2-books-folder.png")
    pg.click("#modalList li:has-text('field-water-guide')")
    pg.wait_for_function("doc && doc.title === 'Field Water Guide'", timeout=30000)
    check(pg.locator("#chapters li").count() == 3, "PDF chapters listed")

    # Play and follow two sentence changes, measuring the pause between them
    pg.click("#playBtn")
    pg.wait_for_function("playing && audio.currentTime > 0.2", timeout=30000)
    start = pg.evaluate("cur")
    t0 = time.time()
    pg.wait_for_function(f"cur >= {start + 2}", timeout=60000)
    check(True, f"playback advanced from sentence {start} to {pg.evaluate('cur')} in {time.time()-t0:.1f}s")
    pg.screenshot(path=f"{OUT}/3-playing.png")
    pg.click("#playBtn")
    check(pg.evaluate("playing") is False, "pause works")

    # Voice change is saved with the document (server converts in that voice)
    pg.select_option("#voice", "bf_emma")
    time.sleep(1.5)
    st = pg.evaluate("fetch(`/api/doc/${doc.id}/audio`).then(r => r.json())")
    check(st["voice"] == "bf_emma", "voice change reaches the server")
    pg.select_option("#voice", "af_heart")
    time.sleep(1.5)

    # Downloads panel
    pg.click("#downloadBtn")
    pg.wait_for_selector("#modalList li:not(.empty)")
    items = pg.locator("#modalList li .title").all_text_contents()
    check(items[0] == "Whole document" and len(items) == 4, f"download list: {items}")
    pg.screenshot(path=f"{OUT}/4-downloads.png")
    if not pg.locator("#modalList li:has-text('Whole document') .ready").count():
        pg.click("#modalList li:has-text('Whole document')")     # short: converts without asking
    for _ in range(300):
        if pg.locator("#modalList li:has-text('Whole document') .ready").count():
            break
        time.sleep(1)
        pg.evaluate("openDownloads()")
        pg.wait_for_selector("#modalList li:not(.empty)")
    with pg.expect_download(timeout=60000) as dl:
        pg.click("#modalList li:has-text('Whole document')")
    check(dl.value.suggested_filename.endswith(".mp3"), f"download works: {dl.value.suggested_filename}")

    # Information Library
    pg.click("#kiwixBtn")
    pg.wait_for_selector("#modalTools option", state="attached")
    pg.select_option("#modalTools select", "test")
    pg.fill("#modalTools input", "boil")
    pg.wait_for_timeout(1500)     # the search starts a moment after typing; let it finish before moving on
    pg.wait_for_selector("#modalList li:has-text('Water purification')", timeout=15000)
    pg.screenshot(path=f"{OUT}/5-kiwix-search.png")
    pg.click("#modalList li:has-text('Water purification')")
    pg.wait_for_function("doc && doc.title === 'Water purification'", timeout=30000)
    txt = pg.text_content("#reader")
    check("navigation box" not in txt and "Smith, J." not in txt and "1 min" not in txt,
          "article read without tables, references, navbox")
    pg.screenshot(path=f"{OUT}/6-kiwix-article.png")

    # A-to-Z browsing (0.1.2)
    pg.click("#kiwixBtn")
    pg.wait_for_selector("#modalTools select")
    pg.select_option("#modalTools select", "test_big_2026-12")
    pg.wait_for_selector(".letters button", timeout=15000)
    rows = pg.locator(".letters div").count()
    check(rows == 2 and pg.locator(".letters div").first.locator("button").count() == 27, f"letter bar shown ({rows} rows)")
    n1 = pg.locator("#modalList li:not(.more)").count()
    pg.click("#modalList li.more")
    pg.wait_for_function(f"document.querySelectorAll('#modalList li:not(.more)').length > {n1}", timeout=15000)
    check(True, f"Show more adds articles ({n1} -> {pg.locator('#modalList li:not(.more)').count()})")
    pg.click(".letters div >> nth=0 >> button:has-text('Z')")
    pg.wait_for_selector("#modalList li:has-text('Zinc')", timeout=15000)
    pg.screenshot(path=f"{OUT}/6b-browse-letters.png")
    pg.click("#modalList li:has-text('Zinc') >> nth=0")
    pg.wait_for_function("doc && doc.title.startsWith('Zinc')", timeout=30000)
    check(True, "article opened from A-to-Z list")
    pg.click("#kiwixBtn")
    pg.wait_for_selector("#modalTools select")
    pg.select_option("#modalTools select", "test_videos_2026-12")
    pg.wait_for_selector("#modalList li.empty:has-text('videos')", timeout=30000)
    check(True, "video-only book says it can't be read")
    pg.click("#modalClose")

    # A second document, so the phone check below has one to pick from the library
    pg.click("#booksBtn")
    pg.click("#modalList li:has-text('fire-craft')")
    pg.wait_for_function("doc && doc.title === 'Fire Craft'", timeout=30000)

    # Phone
    ph = b.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    ph.on("pageerror", lambda e: errors.append(f"JS error (phone): {e}"))
    ph.goto(URL)
    ph.wait_for_function("modelReady === true", timeout=60000)
    ph.wait_for_timeout(500)
    ph.screenshot(path=f"{OUT}/7-phone-reader.png")
    if not ph.is_visible("#sidebar"):
        ph.click("#sideToggle")
    ph.wait_for_selector("#sidebar", state="visible")
    ph.screenshot(path=f"{OUT}/8-phone-library.png")
    ph.click("#library li:has-text('Fire Craft')")
    ph.wait_for_function("doc && doc.title === 'Fire Craft'", timeout=30000)
    check(not ph.is_visible("#sidebar"), "phone: library closes after picking a book")
    w = ph.evaluate("document.documentElement.scrollWidth")
    check(w <= 390, f"phone: no sideways scrolling (page width {w})")
    ph.screenshot(path=f"{OUT}/9-phone-book.png")
    ph.click("#downloadBtn")
    ph.wait_for_selector("#modalList li:not(.empty)")
    ph.screenshot(path=f"{OUT}/10-phone-download.png")
    b.close()

print("ERRORS:", errors if errors else "none")
sys.exit(1 if errors else 0)
