"""Test ZIMs for the A-to-Z browser: a large book (letters + second letters), a small video-only book."""
import random
import sys
from libzim.writer import Creator, Item, StringProvider, Hint

class Page(Item):
    def __init__(s, path, title, html, mime="text/html", front=True):
        s.p, s.t, s.h, s.m, s.f = path, title, html, mime, front
    def get_path(s): return s.p
    def get_title(s): return s.t
    def get_mimetype(s): return s.m
    def get_contentprovider(s): return StringProvider(s.h)
    def get_hints(s): return {Hint.FRONT_ARTICLE: s.f}

def meta(c, name):
    for k, v in [("Title", name), ("Language", "eng"), ("Name", name), ("Description", "Test"),
                 ("Creator", "PDA"), ("Publisher", "PDA"), ("Date", "2026-12-23")]:
        c.add_metadata(k, v)

out = sys.argv[1]
random.seed(1)
words = ["apple", "anchor", "axe", "bandage", "boil", "cord", "dew", "ember", "flint", "zinc", "éclair", "1st aid"]
with Creator(f"{out}/test_big_2026-12.zim").config_indexing(True, "eng") as c:
    c.set_mainpath("Main")
    meta(c, "test_big")
    c.add_item(Page("Main", "Main page", "<html><body><p>Main page text.</p></body></html>"))
    n = 0
    for i in range(3600):   # > 3000 under A, to trigger second letters
        t = f"A{random.choice('abcdefghijklmnopqrstuvwxyz')}{random.choice('abcdefghijklmnopqrstuvwxyz')} topic {i}"
        c.add_item(Page(f"a_{i}", t, f"<html><body><h1>{t}</h1><p>Article {i} about water. It has two sentences.</p></body></html>")); n += 1
    for i, w in enumerate(words * 20):
        t = f"{w.capitalize()} {i}"
        c.add_item(Page(f"w_{i}", t, f"<html><body><h1>{t}</h1><p>All about {w}. Read me aloud.</p></body></html>")); n += 1
print("big", n)
with Creator(f"{out}/test_videos_2026-12.zim").config_indexing(False, "eng") as c:
    c.set_mainpath("v0")
    meta(c, "test_videos")
    for i in range(30):
        c.add_item(Page(f"v{i}", f"Video {i}", f"<html><body><h1>Video {i}</h1><video src='v{i}.webm'></video></body></html>"))
print("videos ok")
