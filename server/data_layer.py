"""多源容错数据层。

策略（对齐 PRD 第六章「云端优先 + 本地兜底」，绝不因单源失败推翻架构）：
  - 行情/K线：AkShare 新浪源（主）→ 东财源（备）→ Pytdx（兜底）→ 返回 None
  - 分红/股息：AkShare 历史分红（主）→ Tushare Pro（可选）→ 返回 None
  - 股票列表/名称解析：AkShare 新浪实时列表

说明：本环境东财域名(eastmoney)连接被阻断，故默认采用新浪源(sina)；
新浪源不通时自动回退东财/Pytdx。任何单条数据获取失败仅做异常捕获与降级，
主业务流程完整保留。数据源库缺失（如 akshare 未装）同样降级，服务照常启动。
"""
import re
from datetime import datetime, timedelta
from typing import Optional, List, Dict

from config import TUSHARE_TOKEN

# ---- 可选数据源导入（缺失自动降级）----
try:
    import akshare as ak
    import pandas as pd
    AK_OK = True
    AK_ERR = None
except Exception as e:  # pragma: no cover
    AK_OK = False
    AK_ERR = str(e)
    ak = None
    pd = None

try:
    import tushare as ts
    TS_OK = True
except Exception:
    TS_OK = False
    ts = None

try:
    from pytdx.hq import TdxHq_API
    PTD_OK = True
except Exception:
    PTD_OK = False
    TdxHq_API = None

import cache as cache


# ===================== 工具 =====================
def status() -> Dict:
    """数据源可用性（供前端展示降级提示）。"""
    return {
        "akshare": AK_OK,
        "akshare_err": AK_ERR if not AK_OK else None,
        "tushare": TS_OK and bool(TUSHARE_TOKEN),
        "pytdx": PTD_OK,
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def _norm_code(code: str) -> str:
    """统一为 6 位 A 股代码（不带市场后缀）。"""
    s = str(code).strip().lower()
    for suf in (".sh", ".sz", "sh", "sz"):
        if s.endswith(suf):
            s = s[: -len(suf)]
            break
    s = s.replace(".", "").zfill(6)
    return s


def _sina_symbol(code: str) -> str:
    """6 位代码 → 新浪符号：601088 -> sh601088 / 000001 -> sz000001。"""
    c = _norm_code(code)
    if c.startswith(("6", "9", "5")):
        return "sh" + c
    return "sz" + c


def _to_ts_code(code: str) -> str:
    """转 Tushare 的 ts_code：600519 -> 600519.SH / 000001 -> 000001.SZ。"""
    c = _norm_code(code)
    if c.startswith(("6", "9")):
        return c + ".SH"
    return c + ".SZ"


# ===================== 行情 quote =====================
def get_quote(code: str) -> Optional[Dict]:
    """获取当日收盘价、名称、涨跌幅。

    主源 AkShare 新浪实时列表；失败兜底 Pytdx 实时价。
    """
    code = _norm_code(code)
    ck = "quote:" + code
    cached = cache.get(ck, 60 * 60)
    if cached:
        return cached

    res = _quote_sina_hq(code)
    if not res:
        res = _quote_ak_em(code)   # 东财备选
    if not res:
        res = _quote_from_kline(code)  # 用日线末根收盘兜底
    if not res and PTD_OK:
        res = _quote_pytdx(code)
    if res:
        cache.set(ck, res)
    return res


def _quote_sina_hq(code: str) -> Optional[Dict]:
    """新浪实时行情接口（轻量、单只查询，本环境已验证可达）。

    解析 hq_str：名称,今开,昨收,当前价,最高,最低,...
    """
    import requests
    try:
        sym = _sina_symbol(code)
        url = "https://hq.sinajs.cn/list=" + sym
        r = requests.get(url, headers={
            "Referer": "https://finance.sina.com.cn",
            "User-Agent": "Mozilla/5.0",
        }, timeout=10)
        if r.status_code != 200 or not r.text:
            return None
        m = re.search(r'hq_str_%s="([^"]*)"' % sym, r.text)
        if not m:
            return None
        parts = m.group(1).split(",")
        if len(parts) < 6:
            return None
        name = parts[0].strip()
        prev_close = float(parts[2]) if parts[2] else 0
        cur = float(parts[3]) if parts[3] else 0
        if cur <= 0:
            cur = prev_close  # 停盘等异常用昨收
        chg = ((cur - prev_close) / prev_close * 100) if prev_close > 0 else 0.0
        return {
            "code": code,
            "name": name,
            "price": cur,
            "change_pct": round(chg, 3),
            "trade_date": datetime.now().strftime("%Y-%m-%d"),
            "source": "sina-hq",
        }
    except Exception:
        return None


def _quote_from_kline(code: str) -> Optional[Dict]:
    """用日线末根收盘价作为行情兜底（与 PRD「取收盘价」口径一致）。"""
    try:
        daily = _kline_daily_sina(code)
        if not daily:
            return None
        last = daily[-1]
        name = _name_ak(code)
        chg = 0.0
        if len(daily) >= 2:
            prev = daily[-2]["close"]
            if prev > 0:
                chg = round((last["close"] - prev) / prev * 100, 3)
        return {
            "code": code,
            "name": name,
            "price": float(last["close"]),
            "change_pct": chg,
            "trade_date": str(last["date"])[:10],
            "source": "sina-daily-tail",
        }
    except Exception:
        return None


def _quote_ak_em(code: str) -> Optional[Dict]:
    """东财源（本环境可能不通，作为备选保留）。"""
    if not AK_OK:
        return None
    try:
        end = datetime.now().strftime("%Y%m%d")
        start = (datetime.now() - timedelta(days=15)).strftime("%Y%m%d")
        df = ak.stock_zh_a_hist(
            symbol=code, period="daily", adjust="qfq",
            start_date=start, end_date=end,
        )
        if df is None or len(df) == 0:
            return None
        last = df.iloc[-1]
        name = _name_ak(code)
        return {
            "code": code,
            "name": name,
            "price": float(last["收盘"]),
            "change_pct": float(last.get("涨跌幅", 0) or 0),
            "trade_date": str(last["日期"])[:10],
            "source": "akshare-em",
        }
    except Exception:
        return None


def _name_ak(code: str) -> str:
    """获取股票简称（缓存30天）。优先新浪spot，失败回退东财。"""
    ck = "name:" + code
    cached = cache.get(ck, 30 * 24 * 60 * 60)
    if cached:
        return cached
    name = ""
    try:
        df = ak.stock_zh_a_spot()
        if df is not None and len(df) > 0:
            r = df[df["代码"].astype(str) == code]
            if len(r) > 0:
                name = str(r.iloc[0].get("名称", "") or "").strip()
    except Exception:
        pass
    if not name:
        try:
            info = ak.stock_individual_info_em(symbol=code)
            if info is not None and len(info) > 0:
                row = info[info["item"] == "股票简称"]
                if len(row) > 0:
                    name = str(row.iloc[0]["value"]).strip()
        except Exception:
            pass
    if name:
        cache.set(ck, name)
    return name


def _quote_pytdx(code: str) -> Optional[Dict]:
    """Pytdx 兜底实时价（涨跌幅无法精确计算，置 0）。"""
    if not PTD_OK:
        return None
    servers = [
        ("119.147.212.81", 7709),
        ("112.74.214.43", 7727),
        ("221.231.141.60", 7709),
    ]
    for ip, port in servers:
        try:
            api = TdxHq_API()
            if not api.connect(ip, port):
                continue
            mkt = 1 if code.startswith(("6", "9")) else 0
            bars = api.get_security_bars(9, mkt, code, 0, 5)  # 9=日线
            api.disconnect()
            if bars:
                last = bars[-1]
                return {
                    "code": code,
                    "name": "",
                    "price": float(last["close"]),
                    "change_pct": 0.0,
                    "trade_date": "",
                    "source": "pytdx",
                }
        except Exception:
            continue
    return None


# ===================== K线 kline =====================
def get_kline(code: str, period: str = "daily", n: int = 130) -> Optional[List[Dict]]:
    """获取日/周/月K收盘序列（前复权）。

    新浪源只提供日线；周线、月线由日线本地重采样得到。
    取数根数动态：默认 130（满足 MA60 + 近5日斜率 + BOLL20 的余量）。
    """
    code = _norm_code(code)
    period = period if period in ("daily", "weekly", "monthly") else "daily"
    n = max(int(n or 130), 70)
    ck = "kline:%s:%s:%d" % (code, period, n)
    cached = cache.get(ck, 12 * 60 * 60)
    if cached:
        return cached

    # 始终先拉日线（新浪），再按需重采样为周线/月线
    daily = _kline_daily_sina(code)
    if not daily:
        # 东财备选
        daily = _kline_ak_em(code, "daily", n)
    if not daily:
        return None

    if period == "weekly":
        res = _resample(daily, n, "W")
    elif period == "monthly":
        res = _resample(daily, n, "ME")
    else:
        res = daily[-n:]
    if not res:
        return None
    cache.set(ck, res)
    return res


def _kline_daily_sina(code: str) -> Optional[List[Dict]]:
    """新浪源日线（前复权），返回标准化记录列表。"""
    if not AK_OK:
        return None
    try:
        df = ak.stock_zh_a_daily(symbol=_sina_symbol(code), adjust="qfq")
        if df is None or len(df) == 0:
            return None
        df = df.copy()
        df["date"] = df["date"].astype(str)
        out = []
        for _, r in df.iterrows():
            out.append({
                "date": str(r["date"]),
                "open": float(r.get("open", 0) or 0),
                "high": float(r.get("high", 0) or 0),
                "low": float(r.get("low", 0) or 0),
                "close": float(r.get("close", 0) or 0),
                "vol": float(r.get("volume", 0) or 0),
                "pct": 0.0,
            })
        return out
    except Exception:
        return None


def _kline_ak_em(code: str, period: str, n: int) -> Optional[List[Dict]]:
    """东财源K线（备选，本环境可能不通）。"""
    if not AK_OK:
        return None
    try:
        end = datetime.now().strftime("%Y%m%d")
        cal_days = n * 5 if period == "weekly" else n * 3
        start = (datetime.now() - timedelta(days=cal_days)).strftime("%Y%m%d")
        df = ak.stock_zh_a_hist(
            symbol=code, period=period, adjust="qfq",
            start_date=start, end_date=end,
        )
        if df is None or len(df) == 0:
            return None
        rename = {
            "日期": "date", "开盘": "open", "收盘": "close",
            "最高": "high", "最低": "low", "成交量": "vol", "涨跌幅": "pct",
        }
        df = df.rename(columns=rename)
        df["date"] = df["date"].astype(str)
        df = df.tail(n)
        cols = ["date", "open", "high", "low", "close", "vol", "pct"]
        cols = [c for c in cols if c in df.columns]
        return df[cols].to_dict("records")
    except Exception:
        return None


def _resample(daily: List[Dict], n: int, rule: str = "W") -> List[Dict]:
    """日线重采样为周线/月线（收盘用最后一根、最高取max、最低取min）。

    rule: pandas resample 频率，"W"=周，"ME"=月末=月线。
    """
    if not daily or not pd:
        return []
    try:
        df = pd.DataFrame(daily)
        df["date"] = pd.to_datetime(df["date"])
        df = df.set_index("date").sort_index()
        w = df.resample(rule).agg({
            "open": "first", "high": "max", "low": "min",
            "close": "last", "vol": "sum",
        }).dropna(subset=["close"])
        w = w.tail(n).reset_index()
        w["date"] = w["date"].dt.strftime("%Y-%m-%d")
        out = []
        for _, r in w.iterrows():
            out.append({
                "date": str(r["date"]),
                "open": float(r.get("open", 0) or 0),
                "high": float(r.get("high", 0) or 0),
                "low": float(r.get("low", 0) or 0),
                "close": float(r.get("close", 0) or 0),
                "vol": float(r.get("vol", 0) or 0),
                "pct": 0.0,
            })
        return out
    except Exception:
        return []


# ===================== 分红 dividend =====================
def get_dividend(code: str) -> Optional[Dict]:
    """获取年化股息(TTM)及近12个月实发分红明细。

    口径（PRD 6.4）：近12个月实发分红(每股)累加 = TTM；
    A 股公告「每10股派X元」需 ÷10 换算每股。
    多源容错：AkShare 历史分红(主) → Tushare(可选) → None。
    """
    code = _norm_code(code)
    ck = "div:" + code
    cached = cache.get(ck, 24 * 60 * 60)
    if cached:
        return cached

    res = _div_ak_hist(code)
    if (not res) or (res.get("ttm_div_per_share", 0) <= 0):
        if TS_OK and TUSHARE_TOKEN:
            t = _div_tushare(code)
            if t and t.get("ttm_div_per_share", 0) > 0:
                res = t
    if res:
        cache.set(ck, res)
    return res


def _div_ak_hist(code: str) -> Optional[Dict]:
    """AkShare 历史分红明细（新浪/同花顺源，本环境可用）。

    列：公告日期/送股/转增/派息/进度/除权除息日/股权登记日/红股上市日
    「派息」为「每10股派X元」，需 ÷10 换算每股。
    """
    if not AK_OK:
        return None
    try:
        df = ak.stock_history_dividend_detail(symbol=code, indicator="分红")
        if df is None or len(df) == 0:
            return None
        cols = list(df.columns)
        # 用公告日期做时间过滤（预案的除权除息日为空，按除权除息日会漏掉）
        ann_col = "公告日期" if "公告日期" in cols else None
        ex_date_col = next((c for c in ["除权除息日", "除息日", "股权登记日"] if c in cols), None)
        date_col = ann_col or ex_date_col  # 至少有一个可用
        cash_col = next((c for c in ["派息", "现金分红"] if c in cols), None)
        proc_col = next((c for c in ["进度", "实施状态", "状态"] if c in cols), None)
        if not (date_col and cash_col):
            return None
        df = df.copy()
        df[date_col] = pd.to_datetime(df[date_col], errors="coerce")
        # TTM 窗口取 365 天（近12个月实际分红）
        cutoff = datetime.now() - timedelta(days=365)
        recent = df[df[date_col] >= cutoff].copy()
        if proc_col and len(recent) > 0:
            # 实施 → 纳入；预案 → 公告超 120 天（4个月）也纳入（数据源延迟，实际已实施）
            now = datetime.now()
            def _impl_or_old_plan(row):
                status = str(row[proc_col]) if proc_col in row and pd.notna(row[proc_col]) else ""
                if "实施" in status:
                    return True
                if "预案" in status and row[date_col] is not None and not pd.isna(row[date_col]):
                    days_old = (now - row[date_col]).days
                    if days_old >= 120:
                        return True
                return False
            recent = recent[recent.apply(_impl_or_old_plan, axis=1)]
        recent[cash_col] = pd.to_numeric(recent[cash_col], errors="coerce").fillna(0)
        # 去重：同金额的预案+实施只算一次（预案已实施后数据源可能仍保留预案记录）
        # 按「派息金额」分组，同金额的优先保留「实施」状态那条
        if proc_col and len(recent) > 1:
            recent = recent.sort_values(by=[cash_col, proc_col], ascending=[True, False])
            recent = recent.drop_duplicates(subset=[cash_col], keep="first")
            recent = recent.sort_values(by=[date_col], ascending=False)
        total = 0.0
        details = []
        for _, r in recent.iterrows():
            per = float(r[cash_col]) / 10.0  # 每10股派X元 → 每股
            if per > 0:
                total += per
                details.append({
                    "date": str(r[date_col].date()) if r[date_col] is not None else "",
                    "per_share": per,
                    "plan": "每10股派%s元" % r[cash_col],
                    "status": str(r[proc_col]) if proc_col in r and pd.notna(r[proc_col]) else "",
                    "source": "akshare",
                })
        return {
            "ttm_div_per_share": total, "details": details,
            "source": "akshare", "window_days": 365,
        }
    except Exception:
        return None


def _div_tushare(code: str) -> Optional[Dict]:
    if not TS_OK or not TUSHARE_TOKEN:
        return None
    try:
        ts.set_token(TUSHARE_TOKEN)
        pro = ts.pro_api()
        df = pro.dividend(ts_code=_to_ts_code(code), fields=(
            "ts_code,end_date,ann_date,ex_date,div_proc,stk_div,cash_div"
        ))
        if df is None or len(df) == 0:
            return None
        cols = list(df.columns)
        date_col = "ex_date" if "ex_date" in cols else (
            "end_date" if "end_date" in cols else None
        )
        proc_col = "div_proc" if "div_proc" in cols else None
        cash_col = "cash_div" if "cash_div" in cols else None
        if not (date_col and cash_col):
            return None
        df = df.copy()
        df[date_col] = df[date_col].astype(str)
        cutoff = (datetime.now() - timedelta(days=365)).strftime("%Y%m%d")
        df = df[(df[date_col].astype(str) >= cutoff) & (df[date_col].notna())]
        if proc_col:
            df = df[df[proc_col].astype(str).str.contains("实施", na=False)]
        df[cash_col] = df[cash_col].apply(pd.to_numeric, errors="coerce").fillna(0)
        total = float(df[cash_col].sum())
        details = [
            {"date": str(r[date_col]), "per_share": float(r[cash_col]),
             "source": "tushare"}
            for _, r in df.iterrows()
        ]
        return {
            "ttm_div_per_share": total,
            "details": details,
            "source": "tushare",
            "window_days": 365,
        }
    except Exception:
        return None


# ===================== 股票列表 stock_list =====================
def stock_list(q: str, limit: int = 20) -> List[Dict]:
    """按名称/代码片段模糊检索 A 股列表。"""
    q = (q or "").strip()
    if not q:
        return []
    ck = "stocklist:%s:%d" % (q, limit)
    cached = cache.get(ck, 6 * 60 * 60)
    if cached:
        return cached

    res = _stock_list_ak_sina(q, limit)
    if not res:
        res = _stock_list_ak_em(q, limit)
    if res:
        cache.set(ck, res)
    return res


def _stock_list_ak_sina(q: str, limit: int) -> List[Dict]:
    """轻量检索：用 stock_info_a_code_name（仅 code+name，不拉实时价，稳定可达）。
    实时价由 quote 接口在确认添加后单独获取，搜索阶段无需。
    """
    if not AK_OK:
        return []
    try:
        df = ak.stock_info_a_code_name()
        if df is None or len(df) == 0:
            return []
        ql = q.lower()
        cond = df["code"].astype(str).str.startswith(ql) | df["name"].astype(str).str.contains(q, na=False)
        sub = df[cond].head(limit)
        out = []
        for _, r in sub.iterrows():
            out.append({
                "code": str(r["code"]),
                "name": str(r["name"]),
                "price": 0.0,  # 搜索阶段不取价
            })
        return out
    except Exception:
        return []


def _stock_list_ak_em(q: str, limit: int) -> List[Dict]:
    """东财源（备选，本环境可能不通）。"""
    if not AK_OK:
        return []
    try:
        df = ak.stock_zh_a_spot_em()
        if df is None or len(df) == 0:
            return []
        ql = q.lower()
        cond = df["代码"].astype(str).str.startswith(ql) | df["名称"].astype(str).str.contains(q, na=False)
        sub = df[cond].head(limit)
        out = []
        for _, r in sub.iterrows():
            out.append({
                "code": str(r["代码"]),
                "name": str(r["名称"]),
                "price": float(r.get("最新价", 0) or 0),
            })
        return out
    except Exception:
        return []
