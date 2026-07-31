from http.server import BaseHTTPRequestHandler
import json, sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
from em_api import dividend

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        from urllib.parse import urlparse, parse_qs
        q = parse_qs(urlparse(self.path).query)
        code = q.get("code", [""])[0]
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        if not code:
            self.wfile.write(json.dumps({"ok": False, "error": "code required"}).encode())
            return
        r = dividend(code)
        if r:
            self.wfile.write(json.dumps({"ok": True, "data": r}).encode())
        else:
            self.wfile.write(json.dumps({"ok": True, "data": {"ttm_div_per_share": 0, "details": [], "source": "eastmoney", "window_days": 365}}).encode())
