"""Stands in for nomad_kiwix_server on the test network by forwarding to a kiwix-serve elsewhere."""
import sys
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

UP = sys.argv[1]

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        try:
            with urllib.request.urlopen(UP + self.path, timeout=30) as r:
                b, code, ct = r.read(), r.status, r.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            b, code, ct = e.read(), e.code, e.headers.get("Content-Type", "")
        self.send_response(code); self.send_header("Content-Type", ct)
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

ThreadingHTTPServer(("0.0.0.0", 8080), H).serve_forever()
