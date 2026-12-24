"""Browse a library book (.zim file) A to Z, using the title index stored inside the file.

Kiwix can search but can't list a book's articles, so PDA reads the index itself. Only a few
small reads are made per page, so this is as quick for all of Wikipedia as for a small book.
Format: https://wiki.openzim.org/wiki/ZIM_file_format
"""
import struct

REDIRECT = 0xFFFF
# Listing pages of question-and-answer sites, not articles.
_SKIP = ("questions/tagged/", "tags_page", "users/", "questions_page", "users_page", "tags", "users")


class ZimIndex:
    def __init__(self, path):
        self.f = open(path, "rb")
        h = self.f.read(80)
        magic, _major, minor = struct.unpack_from("<IHH", h, 0)
        if magic != 0x044D495A:
            raise ValueError("not a ZIM file")
        self.count, _clusters = struct.unpack_from("<II", h, 24)
        self.url_ptr, self.title_ptr, self.cluster_ptr, mime = struct.unpack_from("<QQQQ", h, 32)
        self.mimes = self._read(mime, 65536).split(b"\0\0", 1)[0].decode("utf-8", "replace").split("\0")
        self.ns = b"C" if minor >= 1 else b"A"
        self.lo, self.hi, self.table = 0, self.count, self.title_ptr
        listing = self._find_url(b"X", b"listing/titleOrdered/v1")
        if listing:                       # front articles only, already in title order
            self.table, size = listing
            self.lo, self.hi = 0, size // 4
        else:                             # every entry, ordered by namespace then title
            self.lo = self._bisect(b"")
            self.hi = self._bisect(None)

    def close(self):
        self.f.close()

    def _read(self, pos, n):
        self.f.seek(pos)
        return self.f.read(n)

    def _dirent(self, i):
        """(mime index, namespace, url, title, cluster, blob) of entry i in url order."""
        pos = struct.unpack("<Q", self._read(self.url_ptr + 8 * i, 8))[0]
        size = 512
        while True:
            b = self._read(pos, size)
            mime = struct.unpack_from("<H", b)[0]
            start = 12 if mime == REDIRECT else 16
            parts = b[start:].split(b"\0", 2)
            if len(parts) == 3 or size > 65536:
                break
            size *= 4
        url, title = parts[0], parts[1]
        cluster, blob = (0, 0) if mime == REDIRECT else struct.unpack_from("<II", b, 8)
        return mime, b[3:4], url, title or url, cluster, blob

    def _find_url(self, ns, url):
        """(file position, size) of an uncompressed entry's data, or None."""
        lo, hi = 0, self.count
        while lo < hi:
            mid = (lo + hi) // 2
            d = self._dirent(mid)
            if (d[1], d[2]) < (ns, url):
                lo = mid + 1
            else:
                hi = mid
        if lo >= self.count:
            return None
        mime, n, u, _, cluster, blob = self._dirent(lo)
        if (n, u) != (ns, url) or mime == REDIRECT:
            return None
        pos = struct.unpack("<Q", self._read(self.cluster_ptr + 8 * cluster, 8))[0]
        flag = self._read(pos, 1)[0]
        if flag & 0x0F not in (0, 1):
            return None
        width, fmt = (8, "<QQ") if flag & 0x10 else (4, "<II")
        a, b = struct.unpack(fmt, self._read(pos + 1 + width * blob, 2 * width))
        return pos + 1 + a, b - a

    def _entry(self, i):
        return self._dirent(struct.unpack("<I", self._read(self.table + 4 * i, 4))[0])

    def _bisect(self, title):
        """First index whose title is not below `title` (None: end of the articles)."""
        lo, hi = self.lo, self.hi
        while lo < hi:
            mid = (lo + hi) // 2
            _, ns, _, t, _, _ = self._entry(mid)
            below = ns < self.ns or (ns == self.ns and (title is None or t < title))
            if below:
                lo = mid + 1
            else:
                hi = mid
        return lo

    @property
    def size(self):
        return self.hi - self.lo

    def _ranges(self, letter):
        """Index ranges for one or two starting letters. Titles sort capitals before small letters."""
        if letter == "":
            return [(self.lo, self.hi)]
        if letter == "#":                 # digits, symbols and other alphabets
            return [(self.lo, self._bisect(b"A")), (self._bisect(b"["), self._bisect(b"a")),
                    (self._bisect(b"{"), self.hi)]
        up, low = letter.upper(), letter.lower()
        starts = sorted({up, up[0] + low[1:], low[0] + up[1:], low})
        return [(self._bisect(s.encode()), self._bisect((s[:-1] + chr(ord(s[-1]) + 1)).encode())) for s in starts]

    def span(self, letter):
        """How many index entries (redirects included) start with these letters."""
        return sum(b - a for a, b in self._ranges(letter))

    def page(self, letter="", start=0, limit=100, scan=5000):
        """Articles under a letter, from offset `start`. Returns (items, next offset or None)."""
        out, offset = [], 0
        for a, b in self._ranges(letter):
            for i in range(a + max(0, start - offset), b):
                pos = offset + i - a
                if len(out) >= limit or pos - start >= scan:
                    return out, pos
                mime, ns, url, title, _, _ = self._entry(i)
                if mime >= len(self.mimes) or ns != self.ns:      # redirects and deleted entries
                    continue
                kind = self.mimes[mime]
                path = url.decode("utf-8", "replace")
                if not kind.startswith(("text/html", "application/pdf")) or path.startswith(_SKIP):
                    continue
                name = " ".join(title.decode("utf-8", "replace").split())
                if name:
                    out.append({"title": name, "path": path})
            offset += b - a
        return out, None
