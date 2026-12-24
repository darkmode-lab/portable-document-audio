"""Test library book shaped like NOMAD's zimgit PDF collections: database.js plus files/*.pdf."""
import sys
from libzim.writer import Creator, Item, StringProvider, FileProvider, Hint

class It(Item):
    def __init__(s, path, title, mime, provider, front=False):
        s.p, s.t, s.m, s.pr, s.f = path, title, mime, provider, front
    def get_path(s): return s.p
    def get_title(s): return s.t
    def get_mimetype(s): return s.m
    def get_contentprovider(s): return s.pr
    def get_hints(s): return {Hint.FRONT_ARTICLE: s.f}

out, pdf = sys.argv[1], sys.argv[2]
db = ('var DATABASE = [{"ti": "Field Water Guide", "dsc": "Finding, storing and purifying water", '
      '"aut": "Test", "fp": ["field-water-guide.pdf"], "featured": true, "img": null}];')
with Creator(f"{out}/zimgit-water_en_2026-12.zim") as c:
    c.set_mainpath("index.html")
    for k, v in [("Title", "Water guides"), ("Language", "eng"), ("Name", "zimgit-water_en"), ("Description", "Test"),
                 ("Creator", "PDA"), ("Publisher", "PDA"), ("Date", "2026-12-23")]:
        c.add_metadata(k, v)
    c.add_item(It("index.html", "Water guides", "text/html", StringProvider("<html><body><p>Guides</p></body></html>"), True))
    c.add_item(It("database.js", "", "application/javascript", StringProvider(db)))
    c.add_item(It("files/field-water-guide.pdf", "Field Water Guide", "application/pdf", FileProvider(pdf)))
