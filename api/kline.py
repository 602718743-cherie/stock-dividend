from http.server import BaseHTTPRequestHandler
import json, sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
from em_api import kline, resample_weekly, resample_monthly, boll, ma, trend, boll_pos, boll_pos_display

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        from urllib.parse import urlparse, parse_qs
        q = parse_qs(urlparse(self.path).query)
        code = q.get("code", [""])[0]
        period = q.get("period", ["daily"])[0]
        n = int(q.get("n", ["130"])[0])
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        if not code:
            self.wfile.write(json.dumps({"ok": False, "error": "code required"}).encode())
            return
        daily = kline(code, "daily", n + 5)  # 多取几根用于 resample
        if not daily:
            self.wfile.write(json.dumps({"ok": True, "data": []}).encode())
            return
        if period == "weekly":
            klines = resample_weekly(daily)
        elif period == "monthly":
            klines = resample_monthly(daily)
        else:
            klines = daily[-n:]
        closes = [k["close"] for k in klines]
        b = boll(closes) if len(closes) >= 20 else None
        m60 = ma(closes, 60)
        tr = trend(closes)
        bp = boll_pos(closes[-1], b) if b and closes else "unknown"
        dp = boll_pos_display(closes[-1], b) if b and closes else "unknown"
        self.wfile.write(json.dumps({
            "ok": True,
            "data": klines,
            "boll": b,
            "ma60": m60,
            "trend": tr,
            "pos": bp,
            "dPos": dp,
        }).encode())
