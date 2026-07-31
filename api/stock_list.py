from http.server import BaseHTTPRequestHandler
import json, sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
from em_api import stock_list

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        from urllib.parse import urlparse, parse_qs
        q = parse_qs(urlparse(self.path).query)
        kw = q.get("q", [""])[0]
        limit = int(q.get("limit", ["20"])[0])
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        if not kw:
            self.wfile.write(json.dumps({"ok": True, "data": []}).encode())
            return
        r = stock_list(kw, limit)
        self.wfile.write(json.dumps({"ok": True, "data": r}).encode())
