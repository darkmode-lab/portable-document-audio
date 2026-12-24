"""NOMAD content PDA can read from: the shared books folder and the Kiwix Information Library."""
import ast
import json
import os
import re
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

import extract
from zimindex import ZimIndex

BOOKS = Path(os.environ.get("PDA_BOOKS", "/books"))
ZIMS = Path(os.environ.get("PDA_ZIMS", "/zim"))
KIWIX = os.environ.get("KIWIX", "http://nomad_kiwix_server:8080").rstrip("/")
SUPPORTED = {".pdf", ".epub", ".docx", ".txt", ".md"}
MAX_BOOK_BYTES = 300 * 1024 * 1024


# ---------------------------------------------------------------- books folder

def books_available():
    return BOOKS.is_dir()


def list_books(limit=2000):
    """Readable files in the books folder, newest first."""
    if not books_available():
        return []
    out = []
    root = BOOKS.resolve()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for f in filenames:
            p = Path(dirpath) / f
            if p.suffix.lower() in SUPPORTED and not f.startswith("."):
                try:
                    st = p.stat()
                except OSError:
                    continue
                out.append({"path": str(p.relative_to(root)), "name": p.stem,
                            "type": p.suffix.lower()[1:], "size": st.st_size, "mtime": st.st_mtime})
                if len(out) >= limit:
                    break
    out.sort(key=lambda x: -x["mtime"])
    return out


def book_file(rel):
    """Path of a book, refusing anything outside the books folder."""
    root = BOOKS.resolve()
    p = (root / rel).resolve()
    if root not in p.parents or not p.is_file() or p.suffix.lower() not in SUPPORTED:
        raise KeyError(rel)
    if p.stat().st_size > MAX_BOOK_BYTES:
        raise ValueError("That file is too large to open.")
    try:
        with open(p, "rb"):
            return p
    except PermissionError:
        raise ValueError("PDA isn't allowed to read that file. Upload it again with File Browser, "
                         "or use Open file.") from None


# ---------------------------------------------------------------- Kiwix

def _get(path, timeout=15):
    req = urllib.request.Request(KIWIX + path, headers={"User-Agent": "PDA"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (fixed internal host)
        return r.read(), r.headers.get_content_charset() or "utf-8"


def kiwix_available():
    try:
        _get("/catalog/v2/entries?count=1", timeout=3)
        return True
    except Exception:  # noqa: BLE001
        return False


_ATOM = "{http://www.w3.org/2005/Atom}"


def kiwix_books():
    data, _ = _get("/catalog/v2/entries?count=500")
    root = ET.fromstring(data)
    out = []
    for e in root.findall(f"{_ATOM}entry"):
        # Search and article addresses use the name in the content link, which often has a
        # date the catalog name lacks (wikipedia_en_all -> wikipedia_en_all_maxi_2026-02).
        name = next((urllib.parse.unquote(href.split("/content/", 1)[1].split("/")[0])
                     for link in e.findall(f"{_ATOM}link")
                     if "/content/" in (href := link.get("href") or "")),
                    e.findtext(f"{_ATOM}name") or "")
        if not name:
            continue
        tags = e.findtext(f"{_ATOM}tags") or ""
        out.append({"name": name, "title": e.findtext(f"{_ATOM}title") or name,
                    "summary": e.findtext(f"{_ATOM}summary") or "",
                    "language": e.findtext(f"{_ATOM}language") or "",
                    "articles": int(e.findtext(f"{_ATOM}articleCount") or 0),
                    "fulltext": "_ftindex:yes" in tags})
    out.sort(key=lambda b: b["title"].lower())
    return out


_pdf_cache = {}


def _pdf_guides(book):
    """Some library books are a set of PDFs behind a cover page. Returns [{"title", "path", "snippet"}].
    zimgit books list theirs in database.js; others link to them from the main page."""
    if book in _pdf_cache:
        return _pdf_cache[book]
    base, out = f"/content/{book}/", []
    quoted = urllib.parse.quote(base)
    try:
        if book.startswith("zimgit-"):
            data, cs = _get(quoted + "database.js")
            text = data.decode(cs, "replace")
            listing = text[text.index("["):text.rindex("]") + 1]
            try:
                entries = json.loads(listing)
            except ValueError:   # not strict JSON (e.g. single quotes): read it as a Python literal
                entries = ast.literal_eval(listing)
            for d in entries:
                for f in d.get("fp") or []:
                    if f.lower().endswith(".pdf"):
                        out.append({"title": d.get("ti") or f, "path": f"{base}files/{f}",
                                    "snippet": d.get("dsc") or ""})
        else:
            from bs4 import BeautifulSoup

            # The front page redirects, so links are relative to where it lands.
            with urllib.request.urlopen(KIWIX + quoted, timeout=15) as r:  # noqa: S310
                data, cs, front = r.read(), r.headers.get_content_charset() or "utf-8", r.url
            for a in BeautifulSoup(data.decode(cs, "replace"), "html.parser").find_all("a", href=True):
                href = urllib.parse.unquote(urllib.parse.urlparse(urllib.parse.urljoin(front, a["href"])).path)
                if href.lower().endswith(".pdf") and href.startswith(base):
                    out.append({"title": " ".join(a.get_text(" ").split()) or href.rsplit("/", 1)[-1],
                                "path": href, "snippet": "PDF"})
    except urllib.error.HTTPError as e:
        if e.code != 404:            # a library error, not an answer: don't remember it
            return []
        out = []                     # not found: this book isn't a PDF collection
    except (urllib.error.URLError, TimeoutError):   # library not reachable now: don't remember
        return []
    except Exception:  # noqa: BLE001  (not a PDF collection)
        out = []
    _pdf_cache[book] = out   # remembered either way, so searches don't recheck the book each time
    return out


def _find_guides(guides, query):
    words = query.lower().split()
    hits = [g for g in guides if all(w in f"{g['title']} {g['snippet']}".lower() for w in words)]
    return hits or guides   # nothing matched: show the whole (short) list to pick from


def kiwix_search(book, query, limit=25):
    """Article matches as [{"title", "path", "snippet"}]. Full-text search, with title suggestions as fallback."""
    if book.startswith("zimgit-") or book.startswith("fas-"):
        guides = _pdf_guides(book)
        if guides:
            return _find_guides(guides, query)
    q = urllib.parse.urlencode({"books.name": book, "pattern": query, "format": "xml",
                                "pageLength": limit})
    results = []
    try:
        data, _ = _get("/search?" + q)
        root = ET.fromstring(data)
        for it in root.iter("item"):
            link = it.findtext("link") or ""
            results.append({"title": _book_title(it.findtext("title") or link),
                            "path": urllib.parse.unquote(link),
                            "snippet": _strip_tags(it.findtext("description") or "")[:220]})
    except Exception:  # noqa: BLE001  (books without a full-text index answer with an error page)
        pass
    if results:
        return results
    q = urllib.parse.urlencode({"content": book, "term": query, "count": limit})
    data, cs = _get("/suggest?" + q)
    for s in json.loads(data.decode(cs, "replace")):
        if s.get("kind") == "path" and s.get("path"):
            results.append({"title": s.get("value", ""), "snippet": "",
                            "path": f"/content/{book}/{s['path']}"})
    return results


SMALL_BOOK = 500      # books up to this size are listed in full, without letters
BIG_LETTER = 3000     # letters with more entries than this also offer a second letter
_no_text = {}


def _nothing_to_read(book, items):
    """True if sample pages of a small book have no text (video collections, coding exercises)."""
    if book not in _no_text:
        _no_text[book] = bool(items)
        for it in (items[0], items[len(items) // 2], items[-1]) if items else ():
            try:
                kiwix_article(it["path"])
                _no_text[book] = False
                break
            except ValueError:
                continue
            except Exception:  # noqa: BLE001  (can't tell: show the list)
                _no_text[book] = False
                break
    return _no_text[book]


def kiwix_browse(book, letter="", start=0):
    """Articles in a book, A to Z: {"items", "next", "letters", "second", "letter", "note"}."""
    if not re.fullmatch(r"[\w.-]+", book) or not re.fullmatch(r"#|[A-Za-z]{0,2}", letter):
        raise KeyError(book)
    out = {"items": [], "next": None, "letters": False, "second": False, "letter": letter, "note": ""}
    if book.startswith(("zimgit-", "fas-")):
        guides = _pdf_guides(book)
        if guides:
            out["items"] = sorted(guides, key=lambda g: g["title"].lower())
            return out
    path = ZIMS / f"{book}.zim"
    if not path.is_file():
        out["note"] = "Type to search. (To browse this book, PDA needs NOMAD's zim folder at /zim.)"
        return out
    z = ZimIndex(path)
    try:
        small = z.size <= SMALL_BOOK
        out["letters"] = not small
        if small:
            items, _ = z.page("", 0, SMALL_BOOK, SMALL_BOOK)
            items.sort(key=lambda x: x["title"].lower())
        else:
            # With no letter chosen, start at the first one that has articles.
            for letter in ([letter] if letter else "ABCDEFGHIJKLMNOPQRSTUVWXYZ#"):
                items, out["next"] = z.page(letter, max(0, start))
                if items or out["next"] is not None:
                    break
            out["letter"] = letter
            out["second"] = letter != "#" and z.span(letter[0]) > BIG_LETTER
        size = z.size
    finally:
        z.close()
    if book.startswith("gutenberg"):   # leave out the pages about authors, which only list their books
        items = [i for i in items if "_cover." in i["path"]] or items
    out["items"] = [{"title": _book_title(i["title"]), "snippet": "", "path": f"/content/{book}/{i['path']}"} for i in items]
    if size <= 1000 and not book.startswith("gutenberg") and _nothing_to_read(book, out["items"]):
        out.update(items=[], next=None, letters=False,
                   note="PDA can't read this one aloud: its pages are videos or exercises, with no text.")
    return out


def _strip_tags(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s)).strip()


def _quote(path):
    return urllib.parse.quote(path, safe="/:._-~()'!*,;=+@")


def _book_title(t):
    return re.sub(r"\s*:?\s*\$b\s*", ": ", t)   # some titles carry a library catalogue mark


def _gutenberg_book(book, path):
    """The library lists a Project Gutenberg book by its cover page. The text is next to it, as a web
    page, an e-book or both."""
    title = _book_title(path.rsplit("/", 1)[-1].rsplit(".", 1)[0])
    for ext in ("", ".epub", ".pdf"):
        try:
            data, cs = _get(_quote(path + ext), timeout=60)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                continue
            raise
        if not ext:
            data = data.decode(cs, "replace").encode()
        try:
            doc = _open_bytes(data, title, ext or ".html")
        except ValueError:   # no text in this one: try the next kind
            continue
        doc.update(title=title, file=f"Library: {book}", source="kiwix")
        return doc, (KIWIX + path).encode() + data
    raise ValueError("PDA couldn't find any text in that book.")


def _open_bytes(data, title, ext):
    with tempfile.NamedTemporaryFile(suffix=ext) as f:
        f.write(data)
        f.flush()
        return extract.open_document(f.name, title + ext)


def kiwix_article(path):
    """Fetch one article and turn it into a PDA document."""
    if not path.startswith("/content/") or ".." in path:
        raise KeyError(path)
    book = path.split("/")[2]
    full = re.fullmatch(r"(/content/gutenberg[^/]*/.+?)(?:_cover)?(\.\d+)", path)   # listed or searched
    if full:
        return _gutenberg_book(book, full[1] + full[2])
    data, cs = _get(_quote(path), timeout=30)
    if path.lower().endswith(".pdf"):
        return _pdf_document(book, path, data), (KIWIX + path).encode() + data
    html = data.decode(cs, "replace")
    fallback = urllib.parse.unquote(path.rsplit("/", 1)[-1]).replace("_", " ")
    title, blocks = extract.extract_article(html, fallback)
    page = re.fullmatch(r"(/content/libretexts[^/]*)/index/page_(\w+)", path)
    if page and not blocks:   # LibreTexts pages are a redirect; the text is in a JSON file
        body, bcs = _get(f"{page[1]}/content/page_content_{page[2]}.json", timeout=30)
        data += body
        _, blocks = extract.extract_article(json.loads(body.decode(bcs, "replace"))["htmlBody"], title)
    doc = extract.assemble(title, f"Library: {book}", blocks)
    doc["source"] = "kiwix"
    return doc, (KIWIX + path).encode() + data


def _pdf_document(book, path, data):
    title = next((g["title"] for g in _pdf_guides(book) if g["path"] == path), path.rsplit("/", 1)[-1])
    doc = _open_bytes(data, title, ".pdf")
    doc.update(title=title, file=f"Library: {book}", source="kiwix")
    return doc
