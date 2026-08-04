"""统一 FastAPI 应用 — Vercel Python 入口
数据源：新浪财经（行情/搜索）+ 东方财富（K线/分红）
"""
import sys, os, math, re, json, urllib.request, urllib.parse
from datetime import datetime, timedelta
from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"

def _get(url, headers=None, timeout=8):
    h = {"User-Agent": _UA}
    if headers: h.update(headers)
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()

def _get_str(url, headers=None, encoding="utf-8", timeout=8):
    return _get(url, headers, timeout).decode(encoding, errors="replace")

def _get_json(url, headers=None, timeout=8):
    return json.loads(_get_str(url, headers, "utf-8", timeout))

def _sina_sym(code):
    """代码 → 新浪格式 sh600690 / sz000333"""
    if code.startswith(("60", "68", "688")): return f"sh{code}"
    return f"sz{code}"

def _em_secid(code):
    if code.startswith(("60", "68")): return f"1.{code}"
    return f"0.{code}"

# ─── 行情（新浪）───
@app.get("/api/quote")
def quote(code: str = Query(...)):
    try:
        sym = _sina_sym(code)
        url = f"https://hq.sinajs.cn/list={sym}"
        raw = _get_str(url, {"Referer": "https://finance.sina.com.cn"}, "gbk")
        # var hq_str_sh601088="中国神华,43.500,43.730,...";
        m = re.search(r'"(.+?)"', raw)
        if not m or not m.group(1):
            return {"ok": False, "error": "not found"}
        parts = m.group(1).split(",")
        if len(parts) < 32:
            return {"ok": False, "error": "parse error"}
        name = parts[0]
        open_p = float(parts[1]) if parts[1] else 0
        pre_close = float(parts[2]) if parts[2] else 0
        price = float(parts[3]) if parts[3] else 0
        high = float(parts[4]) if parts[4] else 0
        low = float(parts[5]) if parts[5] else 0
        vol = int(float(parts[8])) if parts[8] else 0
        date = parts[30] if len(parts) > 30 else ""
        time_str = parts[31] if len(parts) > 31 else ""
        change_pct = round((price - pre_close) / pre_close * 100, 2) if pre_close else 0
        return {"ok": True, "data": {
            "code": code, "name": name,
            "price": round(price, 3), "pre_close": round(pre_close, 3),
            "change_pct": change_pct,
            "tradeDate": f"{date}",
        }}
    except Exception as e:
        return {"ok": False, "error": f"fetch failed"}

# ─── K 线（东方财富，已验证可用）───
@app.get("/api/kline")
def kline(code: str = Query(...), period: str = Query("daily"), n: int = Query(130, ge=30, le=300)):
    try:
        klt = {"daily": 101, "weekly": 102, "monthly": 103}.get(period, 101)
        url = (f"http://push2his.eastmoney.com/api/qt/stock/kline/get"
               f"?secid={_em_secid(code)}"
               f"&fields1=f1,f2,f3,f4,f5,f6"
               f"&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61"
               f"&klt={klt}&fqt=1&beg=0&end=9999999999&lmt={n+5}")
        d = _get_json(url)
        if not d or not d.get("data") or not d["data"].get("klines"):
            return {"ok": True, "data": [], "boll": None, "ma60": None, "trend": "unknown", "pos": "unknown", "dPos": "unknown"}
        klines = []
        for line in d["data"]["klines"]:
            parts = line.split(",")
            if len(parts) < 7: continue
            klines.append({"date": parts[0], "open": float(parts[1]), "close": float(parts[2]),
                           "high": float(parts[3]), "low": float(parts[4]), "volume": int(float(parts[5]))})

        # resample
        if period == "weekly":
            weeks = {}
            for k in klines:
                dt = datetime.strptime(k["date"], "%Y-%m-%d")
                wk = f"{dt.year}-{dt.isocalendar()[1]}"
                weeks.setdefault(wk, []).append(k)
            klines = [{"date": g[-1]["date"], "open": g[0]["open"], "close": g[-1]["close"],
                       "high": max(x["high"] for x in g), "low": min(x["low"] for x in g),
                       "volume": sum(x["volume"] for x in g)} for wk, g in sorted(weeks.items())][-n:]
        elif period == "monthly":
            months = {}
            for k in klines:
                mk = k["date"][:7]
                months.setdefault(mk, []).append(k)
            klines = [{"date": g[-1]["date"], "open": g[0]["open"], "close": g[-1]["close"],
                       "high": max(x["high"] for x in g), "low": min(x["low"] for x in g),
                       "volume": sum(x["volume"] for x in g)} for mk, g in sorted(months.items())][-n:]
        else:
            klines = klines[-n:]

        closes = [k["close"] for k in klines]
        b = _boll(closes) if len(closes) >= 20 else None
        m60 = _ma(closes, 60)
        tr = _trend(closes)
        bp = _boll_pos(closes[-1], b) if b and closes else "unknown"
        dp = _boll_pos_display(closes[-1], b) if b and closes else "unknown"
        return {"ok": True, "data": klines, "boll": b, "ma60": m60, "trend": tr, "pos": bp, "dPos": dp}
    except Exception:
        return {"ok": True, "data": [], "boll": None, "ma60": None, "trend": "unknown", "pos": "unknown", "dPos": "unknown"}

def _boll(closes, period=20, std_mult=2):
    n = len(closes)
    if n < period: return None
    tail = closes[-period:]
    mid = sum(tail) / period
    variance = sum((x - mid) ** 2 for x in tail) / period
    std = math.sqrt(variance)
    return {"upper": round(mid + std_mult * std, 3), "mid": round(mid, 3), "lower": round(mid - std_mult * std, 3)}

def _ma(closes, period=60):
    n = len(closes)
    if n < period: return None
    return round(sum(closes[-period:]) / period, 3)

def _trend(closes):
    m60 = _ma(closes, 60)
    m60_5 = _ma(closes[:-5], 60) if len(closes) > 65 else None
    if m60 is None or m60_5 is None: return "unknown"
    if m60 > m60_5 * 1.005: return "up"
    if m60 < m60_5 * 0.995: return "down"
    return "flat"

def _boll_pos(close, b):
    if not b: return "unknown"
    if close <= b["lower"]: return "down"
    if close >= b["upper"]: return "up"
    return "mid"

def _boll_pos_display(close, b):
    if not b or not b.get("upper") or not b.get("lower"): return "unknown"
    rng = b["upper"] - b["lower"]
    if rng <= 0: return "unknown"
    pct = (close - b["lower"]) / rng
    if pct >= 0.75: return "up"
    if pct <= 0.25: return "down"
    return "mid"

# ─── 分红（新浪 + 东方财富双源）───
@app.get("/api/dividend")
def dividend(code: str = Query(...)):
    # 先试东方财富
    try:
        url = (f"https://datacenter-web.eastmoney.com/api/data/v1/get"
               f"?reportName=RPT_SHAREBONUS_DET"
               f"&columns=SECURITY_CODE,NOTICE_DATE,CASH_DIVIDAL_PAY_RATIO,PROGRESS"
               f"&filter=(SECURITY_CODE%3D%22{code}%22)"
               f"&pageNumber=1&pageSize=50"
               f"&sortColumns=NOTICE_DATE&sortTypes=-1")
        d = _get_json(url, timeout=6)
        if d and d.get("result") and d["result"].get("data"):
            rows = d["result"]["data"]
            now = datetime.now()
            cutoff = now - timedelta(days=365)
            total = 0.0
            details = []
            seen_amounts = set()
            for r in rows:
                notice_date_str = r.get("NOTICE_DATE", "")[:10] if r.get("NOTICE_DATE") else ""
                if not notice_date_str: continue
                try: notice_dt = datetime.strptime(notice_date_str, "%Y-%m-%d")
                except ValueError: continue
                if notice_dt < cutoff: continue
                progress = r.get("PROGRESS", "")
                amount = float(r.get("CASH_DIVIDAL_PAY_RATIO", 0) or 0)
                if amount <= 0: continue
                is_impl = "实施" in progress
                is_old_plan = "预案" in progress and (now - notice_dt).days >= 120
                if not (is_impl or is_old_plan): continue
                amt_key = round(amount, 4)
                if amt_key in seen_amounts: continue
                seen_amounts.add(amt_key)
                per_share = amount / 10.0
                total += per_share
                details.append({"date": notice_date_str, "per_share": round(per_share, 6),
                               "plan": f"每10股派{amount}元", "status": progress, "source": "eastmoney"})
            if total > 0:
                return {"ok": True, "data": {"ttm_div_per_share": round(total, 6),
                        "details": details, "source": "eastmoney", "window_days": 365}}
    except Exception:
        pass
    # 返回空（前端会用兜底值）
    return {"ok": True, "data": {"ttm_div_per_share": 0, "details": [], "source": "none", "window_days": 365}}

# ─── 股票搜索（新浪）───
@app.get("/api/stock_list")
def stock_list(q: str = Query(...), limit: int = Query(20, ge=1, le=50)):
    try:
        url = f"https://suggest3.sinajs.cn/suggest/type=11,12,13,14,15&key={urllib.parse.quote(q)}&name=suggestdata"
        raw = _get_str(url, {"Referer": "https://finance.sina.com.cn"}, "gbk")
        # var suggestdata="sh600690,11,600690,sh600690,海尔智家,,海尔智家,99,1,ESG,,";
        m = re.search(r'"(.+?)"', raw)
        if not m or not m.group(1):
            return {"ok": True, "data": []}
        result = []
        for item in m.group(1).split(";"):
            if not item: continue
            parts = item.split(",")
            if len(parts) < 4: continue
            sym = parts[0]  # sh600690
            c = parts[2]    # 600690
            name = parts[4] if len(parts) > 4 else (parts[6] if len(parts) > 6 else "")
            # 只保留 A 股
            if not re.match(r"^\d{6}$", c): continue
            result.append({"code": c, "name": name})
            if len(result) >= limit: break
        return {"ok": True, "data": result}
    except Exception:
        return {"ok": True, "data": []}

# ─── 状态 ───
@app.get("/api/status")
def status():
    return {"ok": True, "data": {"source": "sina+eastmoney", "akshare": True, "tushare": False}}
