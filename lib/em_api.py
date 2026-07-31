"""
Eastmoney/Sina HTTP API — 轻量替代 akshare（无需 pandas）
Vercel serverless 环境用，直接 HTTP 请求行情/分红/搜索
"""
import re, json, math, urllib.request, urllib.parse
from datetime import datetime, timedelta

_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"

def _get(url, headers=None):
    h = {"User-Agent": _UA, "Referer": "https://quote.eastmoney.com/"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=8) as r:
        return r.read().decode("utf-8", errors="replace")

def _json(url, headers=None):
    return json.loads(_get(url, headers))

# ─── secid 转换 ───
def _secid(code):
    """600/601/603/605 → 1.xxx (沪); 000/001/002/003/300/301 → 0.xxx (深)"""
    if code.startswith(("60", "68")):
        return f"1.{code}"
    return f"0.{code}"

# ─── 行情 ───
def quote(code):
    """单只股票实时行情"""
    try:
        url = (f"http://push2.eastmoney.com/api/qt/stock/get"
               f"?secid={_secid(code)}"
               f"&fields=f43,f44,f45,f46,f47,f48,f57,f58,f60,f170,f171")
        d = _json(url)
        if not d or not d.get("data"):
            return None
        v = d["data"]
        price = v.get("f43", 0) / 100.0
        pre_close = v.get("f60", 0) / 100.0
        change_pct = v.get("f170", 0) / 100.0
        return {
            "code": code,
            "name": v.get("f58", ""),
            "price": round(price, 3) if price else 0,
            "pre_close": round(pre_close, 3) if pre_close else 0,
            "change_pct": round(change_pct, 2) if change_pct else 0,
        }
    except Exception:
        return None

# ─── K 线 ───
def kline(code, period="daily", n=130):
    """日/周/月 K 线
    period: daily=101, weekly=102, monthly=103
    返回 [{date, open, close, high, low, volume}, ...]
    """
    klt = {"daily": 101, "weekly": 102, "monthly": 103}.get(period, 101)
    try:
        url = (f"http://push2his.eastmoney.com/api/qt/stock/kline/get"
               f"?secid={_secid(code)}"
               f"&fields1=f1,f2,f3,f4,f5,f6"
               f"&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61"
               f"&klt={klt}&fqt=1&beg=0&end=9999999999&lmt={n}")
        d = _json(url)
        if not d or not d.get("data") or not d["data"].get("klines"):
            return []
        result = []
        for line in d["data"]["klines"]:
            parts = line.split(",")
            if len(parts) < 7:
                continue
            result.append({
                "date": parts[0],
                "open": float(parts[1]),
                "close": float(parts[2]),
                "high": float(parts[3]),
                "low": float(parts[4]),
                "volume": int(float(parts[5])),
                "amount": float(parts[6]) if len(parts) > 6 else 0,
            })
        return result
    except Exception:
        return []

# ─── 分红（TTM）───
def dividend(code):
    """近 12 个月每股分红（TTM）
    用东财 datacenter 接口取分红明细
    """
    try:
        # 东财分红明细 API
        url = (f"https://datacenter-web.eastmoney.com/api/data/v1/get"
               f"?reportName=RPT_SHAREBONUS_DET"
               f"&columns=SECURITY_CODE,SECURITY_NAME_ABBR,NOTICE_DATE,EQUITY_RECORD_DATE,EX_DIVIDEND_DATE,CASH_DIVIDAL_PAY_RATIO,PROGRESS,SENDSHARES_RATIO,CONVERTRATIO"
               f"&filter=(SECURITY_CODE%3D%22{code}%22)"
               f"&pageNumber=1&pageSize=50"
               f"&sortColumns=NOTICE_DATE&sortTypes=-1")
        d = _json(url)
        if not d or not d.get("result") or not d["result"].get("data"):
            return None
        rows = d["result"]["data"]
        now = datetime.now()
        cutoff = now - timedelta(days=365)
        total = 0.0
        details = []
        # 去重用
        seen_amounts = set()
        for r in rows:
            notice_date_str = r.get("NOTICE_DATE", "")[:10] if r.get("NOTICE_DATE") else ""
            if not notice_date_str:
                continue
            try:
                notice_dt = datetime.strptime(notice_date_str, "%Y-%m-%d")
            except ValueError:
                continue
            if notice_dt < cutoff:
                continue
            progress = r.get("PROGRESS", "")
            amount = float(r.get("CASH_DIVIDAL_PAY_RATIO", 0) or 0)
            if amount <= 0:
                continue
            # 状态过滤
            is_impl = "实施" in progress or "已实施" in progress
            is_old_plan = "预案" in progress and (now - notice_dt).days >= 120
            if not (is_impl or is_old_plan):
                continue
            # 去重：同金额的预案+实施只算一次
            amt_key = round(amount, 4)
            if amt_key in seen_amounts:
                continue
            seen_amounts.add(amt_key)
            per_share = amount / 10.0  # 每10股派X元 → 每股
            total += per_share
            details.append({
                "date": notice_date_str,
                "per_share": round(per_share, 6),
                "plan": f"每10股派{amount}元",
                "status": progress,
                "source": "eastmoney",
            })
        if total > 0:
            return {
                "ttm_div_per_share": round(total, 6),
                "details": details,
                "source": "eastmoney",
                "window_days": 365,
            }
        return None
    except Exception:
        return None

# ─── 股票搜索 ───
def stock_list(q, limit=20):
    """搜索股票，返回 [{code, name}]"""
    try:
        url = (f"https://searchapi.eastmoney.com/api/suggest/get"
               f"?input={urllib.parse.quote(q)}&type=14&token=DA42CBC5E8A04A3F8F4DB1F278D9C8FE"
               f"&count={limit}")
        d = _json(url)
        if not d or not d.get("QuotationCodeTable"):
            return []
        result = []
        for x in d["QuotationCodeTable"]:
            c = str(x.get("Code", ""))
            # 只保留 A 股
            if not re.match(r"^[036]\d{5}$", c):
                continue
            result.append({"code": c, "name": x.get("Name", "")})
        return result[:limit]
    except Exception:
        return []

# ─── 技术指标计算 ───
def boll(closes, period=20, std_mult=2):
    """布林带"""
    n = len(closes)
    if n < period:
        return None
    tail = closes[-period:]
    mid = sum(tail) / period
    variance = sum((x - mid) ** 2 for x in tail) / period
    std = math.sqrt(variance)
    return {
        "upper": round(mid + std_mult * std, 3),
        "mid": round(mid, 3),
        "lower": round(mid - std_mult * std, 3),
    }

def ma(closes, period=60):
    n = len(closes)
    if n < period:
        return None
    return round(sum(closes[-period:]) / period, 3)

def trend(closes):
    """趋势判断：MA60 斜率"""
    m60 = ma(closes, 60)
    m60_5 = ma(closes[:-5], 60) if len(closes) > 65 else None
    if m60 is None or m60_5 is None:
        return "unknown"
    if m60 > m60_5 * 1.005:
        return "up"
    if m60 < m60_5 * 0.995:
        return "down"
    return "flat"

def boll_pos(close, b):
    """严格位置"""
    if not b:
        return "unknown"
    if close <= b["lower"]:
        return "down"
    if close >= b["upper"]:
        return "up"
    return "mid"

def boll_pos_display(close, b):
    """百分比位置：≥75% = up, ≤25% = down"""
    if not b or not b.get("upper") or not b.get("lower"):
        return "unknown"
    rng = b["upper"] - b["lower"]
    if rng <= 0:
        return "unknown"
    pct = (close - b["lower"]) / rng
    if pct >= 0.75:
        return "up"
    if pct <= 0.25:
        return "down"
    return "mid"

def resample_weekly(daily_klines):
    """日 K → 周 K"""
    if not daily_klines:
        return []
    # 按 ISO week 分组
    weeks = {}
    for k in daily_klines:
        dt = datetime.strptime(k["date"], "%Y-%m-%d")
        week_key = f"{dt.year}-{dt.isocalendar()[1]}"
        if week_key not in weeks:
            weeks[week_key] = []
        weeks[week_key].append(k)
    result = []
    for wk in sorted(weeks.keys()):
        group = weeks[wk]
        result.append({
            "date": group[-1]["date"],
            "open": group[0]["open"],
            "close": group[-1]["close"],
            "high": max(g["high"] for g in group),
            "low": min(g["low"] for g in group),
            "volume": sum(g["volume"] for g in group),
        })
    return result[-130:]

def resample_monthly(daily_klines):
    """日 K → 月 K"""
    if not daily_klines:
        return []
    months = {}
    for k in daily_klines:
        month_key = k["date"][:7]  # YYYY-MM
        if month_key not in months:
            months[month_key] = []
        months[month_key].append(k)
    result = []
    for mk in sorted(months.keys()):
        group = months[mk]
        result.append({
            "date": group[-1]["date"],
            "open": group[0]["open"],
            "close": group[-1]["close"],
            "high": max(g["high"] for g in group),
            "low": min(g["low"] for g in group),
            "volume": sum(g["volume"] for g in group),
        })
    return result[-130:]
