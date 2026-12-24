"""Turn PDF / DOCX / EPUB / TXT / MD files into a list of readable blocks.

Each block is {"type": "h" | "p", "text": str}. Headings start new chapters.
"""
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
import threading
from collections import Counter
from pathlib import Path


# ---------------------------------------------------------------- helpers

def _clean(text: str) -> str:
    text = text.replace("­", "")              # soft hyphens
    text = text.replace("ﬁ", "fi").replace("ﬂ", "fl")
    text = re.sub(r"[ \t ]+", " ", text)
    return text.strip()


def _join_lines(lines):
    """Join PDF lines into one paragraph, mending words hyphenated across lines."""
    out = ""
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if out.endswith("-") and len(out) > 1 and out[-2].isalpha() and line[:1].islower():
            out = out[:-1] + line
        elif out:
            out += " " + line
        else:
            out = line
    return _clean(out)


# ---------------------------------------------------------------- PDF

def _norm_repeat(line: str) -> str:
    """Normalise a line so running headers like 'Chapter 3 · 41' match across pages."""
    return re.sub(r"\d+", "#", line.strip().lower())


def extract_pdf(path):
    import pymupdf

    doc = pymupdf.open(path)
    if doc.needs_pass:
        raise ValueError("That PDF is locked with a password. Save a copy without one, then open that.")
    pages = []
    sizes = []
    for page in doc:
        h = page.rect.height
        blocks = []
        for b in page.get_text("dict", sort=True)["blocks"]:
            if b.get("type") != 0:
                continue
            lines, bsizes = [], []
            for ln in b["lines"]:
                t = "".join(s["text"] for s in ln["spans"])
                if t.strip():
                    lines.append(t)
                    bsizes += [s["size"] for s in ln["spans"] if s["text"].strip()]
            if not lines:
                continue
            size = statistics.median(bsizes) if bsizes else 0
            sizes += bsizes
            y0, y1 = b["bbox"][1], b["bbox"][3]
            blocks.append({"lines": lines, "size": size,
                           "top": y0 < h * 0.09, "bottom": y1 > h * 0.91})
        pages.append(blocks)

    body = statistics.median(sizes) if sizes else 10

    # Lines that repeat in the top/bottom margin on many pages are headers/footers.
    edge = Counter()
    for blocks in pages:
        seen = set()
        for b in blocks:
            if b["top"] or b["bottom"]:
                for ln in b["lines"]:
                    seen.add(_norm_repeat(ln))
        edge.update(seen)
    min_repeat = max(3, len(pages) // 4)
    repeated = {k for k, n in edge.items() if n >= min_repeat}

    out = []
    for blocks in pages:
        for b in blocks:
            lines = b["lines"]
            if b["top"] or b["bottom"]:
                lines = [ln for ln in lines if _norm_repeat(ln) not in repeated]
                # bare page numbers / "Page 3 of 10"
                lines = [ln for ln in lines
                         if not re.fullmatch(r"\s*(page\s*)?[\divxlcIVXLC]+(\s*(of|/)\s*\d+)?\s*", ln, re.I)]
            text = _join_lines(lines)
            if not text:
                continue
            is_heading = (b["size"] >= body * 1.2 and len(text) < 120
                          and not text.endswith((".", ",", ";")))
            # Paragraph continues across a page break: merge if previous didn't end a sentence.
            if (not is_heading and out and out[-1]["type"] == "p"
                    and not re.search(r"[.!?:\"'”’)\]]$", out[-1]["text"])
                    and text[:1].islower()):
                prev = out[-1]["text"]
                if prev.endswith("-") and prev[-2:-1].isalpha():
                    out[-1]["text"] = prev[:-1] + text
                else:
                    out[-1]["text"] = prev + " " + text
                continue
            out.append({"type": "h" if is_heading else "p", "text": text})
    title = (doc.metadata or {}).get("title") or ""
    return title, out


# ---------------------------------------------------------------- DOCX

def extract_docx(path):
    import docx

    d = docx.Document(path)
    out = []
    for p in d.paragraphs:
        text = _clean(p.text)
        if not text:
            continue
        style = (p.style.name or "").lower() if p.style is not None else ""
        is_h = style.startswith("heading") or style == "title"
        out.append({"type": "h" if is_h else "p", "text": text})
    title = d.core_properties.title or ""
    return title, out


# ---------------------------------------------------------------- EPUB

_BLOCK_TAGS = ["h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote", "pre", "dt", "dd", "figcaption"]


def _html_blocks(html):
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    for t in soup(["script", "style", "nav", "sup"]):
        t.decompose()
    body = soup.body or soup
    out = []
    found = body.find_all(_BLOCK_TAGS)
    if not found:
        text = _clean(body.get_text(" "))
        return [{"type": "p", "text": text}] if text else []
    for el in found:
        # Skip blocks nested inside another block we'll already read (e.g. <p> in <li>).
        if any(parent.name in _BLOCK_TAGS for parent in el.parents):
            continue
        text = " ".join(el.get_text(" ").split())
        text = re.sub(r"\s+([,.;:!?)\]])", r"\1", text)
        text = re.sub(r"([(\[])\s+", r"\1", text)
        if text:
            out.append({"type": "h" if el.name[0] == "h" and el.name[1:].isdigit() else "p",
                        "text": text})
    return out


# Sections of a reference article that make no sense read aloud; reading stops at the first one.
_STOP_SECTIONS = {"see also", "references", "notes", "external links", "further reading",
                  "bibliography", "sources", "citations", "footnotes", "notes and references"}
# Page furniture that is never read (tables, infoboxes, navigation, citation marks, captions).
_SKIP_SELECTORS = ["table", "figure", "figcaption", "img", ".infobox", ".navbox", ".vertical-navbox",
                   ".reference", ".references", ".reflist", ".mw-editsection", ".hatnote", ".thumb",
                   ".metadata", ".noprint", ".toc", "#toc", ".mw-empty-elt", ".sistersitebox",
                   "#mw-navigation", "header", "footer", "math", ".mwe-math-element"]


def extract_article(html, fallback_title="", whole=False):
    """Clean text from a library article (Kiwix / Wikipedia-style HTML). whole=True reads a complete
    book, where a heading like "Notes" isn't the end."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    title = ""
    h1 = soup.find("h1")
    if h1:
        title = _clean(h1.get_text(" "))
        h1.decompose()
    if not title and soup.title:
        title = _clean(soup.title.get_text(" "))
    for sel in _SKIP_SELECTORS:
        for el in soup.select(sel):
            el.decompose()
    blocks = []
    for b in _html_blocks(str(soup)):
        if not whole and b["type"] == "h" and b["text"].strip().lower().rstrip(":") in _STOP_SECTIONS:
            break
        blocks.append(b)
    if not blocks:   # some old documents are loose text with line breaks and no paragraph tags
        text = (soup.body or soup).get_text()
        if len(text) > 1500:   # less than this is page furniture, e.g. around a video
            for para in re.split(r"\n\s*\n", text):
                para = _clean(" ".join(para.split()))
                if re.search(r"[A-Za-z]{2}", para):
                    blocks.append({"type": "p", "text": para})
    return title or fallback_title, blocks


def extract_epub(path):
    import ebooklib
    from ebooklib import epub

    book = epub.read_epub(str(path), options={"ignore_ncx": False})
    out = []
    for idref, _ in book.spine:
        item = book.get_item_with_id(idref)
        if item is None or item.get_type() != ebooklib.ITEM_DOCUMENT:
            continue
        out += _html_blocks(item.get_content())
    title = ""
    meta = book.get_metadata("DC", "title")
    if meta:
        title = meta[0][0]
    return title, out


# ---------------------------------------------------------------- TXT / MD

def extract_text(path):
    raw = Path(path).read_text(encoding="utf-8", errors="replace")
    out = []
    for para in re.split(r"\n\s*\n", raw):
        para = para.strip()
        if not para:
            continue
        m = re.match(r"^#{1,6}\s+(.*)", para)
        if m and "\n" not in para:
            out.append({"type": "h", "text": _clean(m.group(1))})
        else:
            out.append({"type": "p", "text": _clean(" ".join(para.splitlines()))})
    return "", out


def extract_html_book(path):
    return extract_article(Path(path).read_text(encoding="utf-8", errors="replace"), whole=True)


EXTRACTORS = {
    ".html": extract_html_book,   # Project Gutenberg books from the library
    ".pdf": extract_pdf,
    ".docx": extract_docx,
    ".epub": extract_epub,
    ".txt": extract_text,
    ".md": extract_text,
}


# ---------------------------------------------------------------- sentences

_ABBREV = {"mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "vs", "etc", "e.g", "i.e",
           "fig", "no", "vol", "pp", "p", "ch", "cf", "al", "approx", "inc", "ltd", "co",
           "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec"}

_SPLIT = re.compile(r"(?<=[.!?…])[\"'”’)\]]*\s+(?=[\"'“‘(\[]?[A-Z0-9])")


def split_sentences(text, max_len=260):
    parts, start = [], 0
    for m in _SPLIT.finditer(text):
        chunk = text[start:m.start()].rstrip()
        last = re.findall(r"([A-Za-z][A-Za-z.]*)\.$", chunk)
        if last and (last[-1].lower() in _ABBREV or len(last[-1]) == 1):
            continue  # "Dr." or an initial like "J." — not a sentence end
        parts.append(text[start:m.end()].strip())
        start = m.end()
    tail = text[start:].strip()
    if tail:
        parts.append(tail)

    # Very long sentences: break at ; : , so each audio chunk stays short.
    out = []
    for s in parts:
        while len(s) > max_len:
            cut = -1
            for sep in ("; ", ": ", ", ", " "):
                cut = s.rfind(sep, 0, max_len)
                if cut > max_len // 3:
                    break
            if cut <= 0:
                cut = max_len
            out.append(s[:cut + 1].strip())
            s = s[cut + 1:].strip()
        if s:
            out.append(s)
    return out


def build_document(path, original_name):
    ext = Path(original_name).suffix.lower()
    if ext not in EXTRACTORS:
        raise ValueError(f"Unsupported file type: {ext or 'unknown'}. Use PDF, DOCX, EPUB, TXT or MD.")
    title, blocks = EXTRACTORS[ext](path)
    title = (title or "").strip() or Path(original_name).stem
    return assemble(title, original_name, blocks)


def assemble(title, original_name, blocks):
    """Split blocks into sentences, paragraphs and chapters (the document format PDA reads)."""

    sentences, paragraphs, chapters = [], [], []
    for b in blocks:
        ids = []
        for s in (split_sentences(b["text"]) if b["type"] == "p" else [b["text"]]):
            ids.append(len(sentences))
            sentences.append(s)
        if not ids:
            continue
        if b["type"] == "h":
            chapters.append({"title": b["text"][:100], "start": ids[0]})
        paragraphs.append({"type": b["type"], "ids": ids})

    if not sentences:
        raise ValueError("No readable text found. If this is a scanned PDF, it needs OCR first.")
    return {"title": title, "file": original_name, "sentences": sentences,
            "paragraphs": paragraphs, "chapters": chapters}


# ---------------------------------------------------------------- reading files in a separate process

OPEN_TIMEOUT = 600   # seconds
_one_at_a_time = threading.Lock()


def open_document(path, original_name):
    """build_document in its own process: the memory a big file needs is given back afterwards, and a
    damaged or oversized file can't take the voice, or anyone's listening, down with it."""
    with _one_at_a_time, tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "doc.json"
        try:
            p = subprocess.run([sys.executable, str(Path(__file__).resolve()), str(path), original_name, str(out)],
                               timeout=OPEN_TIMEOUT, capture_output=True, text=True)
        except subprocess.TimeoutExpired:
            raise ValueError("That file took too long to open. Try splitting it into smaller files.") from None
        if p.returncode == 0:
            res = json.loads(out.read_text())
            if "error" in res:
                raise ValueError(res["error"])
            return res
        print(f"Couldn't open a {Path(original_name).suffix} file (exit {p.returncode}): {p.stderr[-500:]}", flush=True)
        if p.returncode == -9:   # stopped by the memory limit
            raise ValueError("That file needs more memory than PDA has. Split it into smaller files, or give PDA "
                             "more memory in NOMAD (Supply Depot, PDA, Manage).")
        raise ValueError("PDA couldn't read that file. It may be damaged or copy-protected.")


def _child(path, original_name, out):
    os.nice(5)
    try:   # if memory runs out, stop this process and not the voice
        Path("/proc/self/oom_score_adj").write_text("1000")
    except OSError:
        pass
    try:
        res = build_document(Path(path), original_name)
    except ValueError as e:
        res = {"error": str(e)}
    Path(out).write_text(json.dumps(res))


if __name__ == "__main__":
    _child(*sys.argv[1:4])
