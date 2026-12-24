"""Build a tiny Wikipedia-style ZIM for testing PDA's Kiwix reader."""
import sys
from libzim.writer import Creator, Item, StringProvider, Hint

ART = {
 "Water_purification": ("Water purification", """
<div class="mw-parser-output">
<table class="infobox"><tr><th>Type</th><td>Process</td></tr><tr><th>Uses</th><td>Drinking</td></tr></table>
<p><b>Water purification</b> is the process of removing undesirable chemicals, biological contaminants, suspended solids, and gases from water.<sup class="reference"><a href="#cite_note-1">[1]</a></sup> The goal is to produce water fit for specific purposes.</p>
<h2><span class="mw-headline">Boiling</span><span class="mw-editsection">[edit]</span></h2>
<p>Bringing water to a rolling boil for one minute kills most pathogens. At altitudes above 2,000 m, boil for three minutes.</p>
<figure><img src="x.png"/><figcaption>A pot of boiling water.</figcaption></figure>
<h2>Chemical disinfection</h2>
<ul><li>Chlorine dioxide tablets work in thirty minutes.</li><li>Iodine is less effective against Cryptosporidium.</li></ul>
<table class="wikitable"><tr><th>Method</th><th>Time</th></tr><tr><td>Boil</td><td>1 min</td></tr></table>
<h2>See also</h2><ul><li><a href="Filtration">Filtration</a></li></ul>
<h2>References</h2><ol class="references"><li id="cite_note-1">Smith, J. (2001). Water. p. 4.</li></ol>
<div class="navbox"><p>Water treatment navigation box text that should not be read.</p></div>
</div>"""),
 "Filtration": ("Filtration", "<p>Filtration is a physical separation process. Sand filters are cheap and effective.</p>"),
}

class Art(Item):
    def __init__(s, path, title, html): s.p, s.t, s.h = path, title, html
    def get_path(s): return s.p
    def get_title(s): return s.t
    def get_mimetype(s): return "text/html"
    def get_contentprovider(s):
        return StringProvider(f"<html><head><title>{s.t}</title></head><body><h1 id='firstHeading'>{s.t}</h1>{s.h}</body></html>")
    def get_hints(s): return {Hint.FRONT_ARTICLE: True}

with Creator(sys.argv[1]).config_indexing(True, "eng") as c:
    c.set_mainpath("Water_purification")
    for k, v in [("Title", "Test Survival Wiki"), ("Language", "eng"), ("Name", "test_survival"),
                 ("Description", "Test"), ("Creator", "PDA"), ("Publisher", "PDA"), ("Date", "2026-12-19")]:
        c.add_metadata(k, v)
    for p, (t, h) in ART.items():
        c.add_item(Art(p, t, h))
