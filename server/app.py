"""本地轻量 Python 取数服务（FastAPI）。

接口（对齐 PRD 8.4）：
  GET /api/status                  数据源可用性
  GET /api/quote?code=600519        收盘价/名称/涨跌幅
  GET /api/kline?code=600519&period=daily&n=130
  GET /api/dividend?code=600519     年化股息(TTM)+明细
  GET /api/stock_list?q=贵州&limit=20

设计原则：
  - 任一接口异常只返回结构化错误，不抛 500；
  - 取数失败时返回 ok=false + error，前端据此做降级提示，绝不崩页；
  - 数据源库缺失（如 akshare 未装）服务照常启动，/api/status 反映降级状态。
"""
import os
import sys
from pathlib import Path

# 确保以任意 cwd 启动都能 import 同级模块
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware

from config import HOST, PORT, CORS_ORIGINS
import data_layer as dl

app = FastAPI(title="红利股取数服务", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET"],
    allow_headers=["*"],
)


def _ok(data):
    return {"ok": True, "data": data}


def _err(msg: str, source: str = ""):
    return {"ok": False, "error": msg, "source": source}


@app.get("/api/status")
def api_status():
    return _ok(dl.status())


@app.get("/api/quote")
def api_quote(code: str = Query(..., description="6位A股代码")):
    try:
        r = dl.get_quote(code)
        if not r:
            return _err("取数失败：AkShare 与 Pytdx 均未返回数据", "quote")
        return _ok(r)
    except Exception as e:
        return _err("行情接口异常: %s" % e, "quote")


@app.get("/api/kline")
def api_kline(
    code: str = Query(...),
    period: str = Query("daily", pattern="^(daily|weekly|monthly)$"),
    n: int = Query(130, ge=30, le=300),
):
    try:
        r = dl.get_kline(code, period, n)
        if not r:
            return _err("取数失败：未获取到K线数据", "kline")
        return _ok(r)
    except Exception as e:
        return _err("K线接口异常: %s" % e, "kline")


@app.get("/api/dividend")
def api_dividend(code: str = Query(...)):
    try:
        r = dl.get_dividend(code)
        if not r:
            return _err("取数失败：未获取到分红数据（可配置 TUSHARE_TOKEN 增强可靠性）", "dividend")
        return _ok(r)
    except Exception as e:
        return _err("分红接口异常: %s" % e, "dividend")


@app.get("/api/stock_list")
def api_stock_list(q: str = Query(...), limit: int = Query(20, ge=1, le=50)):
    try:
        r = dl.stock_list(q, limit)
        return _ok(r)
    except Exception as e:
        return _err("股票列表接口异常: %s" % e, "stock_list")


def main():
    import uvicorn
    print("============================================")
    print(" 红利股买卖建议系统 - 本地取数服务")
    print(" 服务地址: http://%s:%d" % (HOST, PORT))
    print(" 前端请直接打开 frontend/index.html")
    print("============================================")
    uvicorn.run(app, host=HOST, port=PORT)


if __name__ == "__main__":
    main()
