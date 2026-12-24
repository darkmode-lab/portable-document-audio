"""Make small test books (PDF with chapters, EPUB, DOCX) for PDA's books-folder tests."""
import sys
from pathlib import Path
import pymupdf
from ebooklib import epub
import docx

out = Path(sys.argv[1])
para = ("Water is the first priority in any emergency. A person can survive about three days without it. "
        "Store at least four litres per person per day. Dr. Smith recommends rotating stored water every six months. ")
doc = pymupdf.open()
for ch in range(1, 4):
    page = doc.new_page()
    y = 72
    page.insert_text((72, y + 40), ["Finding water", "Storing water", "Purifying water"][ch - 1], fontsize=20); y += 80
    for k in range(4):
        tw = pymupdf.TextWriter(page.rect)
        rect = pymupdf.Rect(72, y, 520, y + 120)
        page.insert_textbox(rect, para, fontsize=11); y += 110
    page.insert_text((280, 820), f"{ch}", fontsize=9)
doc.set_metadata({"title": "Field Water Guide"})
doc.save(out / "Survival" / "field-water-guide.pdf")

b = epub.EpubBook(); b.set_identifier("t1"); b.set_title("Fire Craft"); b.set_language("en")
c1 = epub.EpubHtml(title="One", file_name="c1.xhtml", content="<h1>Making fire</h1><p>Gather tinder, kindling and fuel before you strike a match. Keep it dry.</p>")
c2 = epub.EpubHtml(title="Two", file_name="c2.xhtml", content="<h1>Keeping it going</h1><p>Feed the fire slowly. Too much fuel smothers it.</p>")
b.add_item(c1); b.add_item(c2); b.toc = (c1, c2); b.spine = [c1, c2]
b.add_item(epub.EpubNcx()); b.add_item(epub.EpubNav())
epub.write_epub(str(out / "fire-craft.epub"), b)

d = docx.Document(); d.add_heading("Radio checklist", 1); d.add_paragraph("Charge the batteries. Check the antenna.")
d.save(out / "radio-checklist.docx")
(out / "ignore-me.jpg").write_bytes(b"x")
