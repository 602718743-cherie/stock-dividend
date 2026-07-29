"""全局配置（MVP 策略参数固定，对齐 PRD 4.10）。

- 不写死业务状态，仅承载可调参数与环境变量。
- 策略参数 MVP 固定，V1.0 再开放可配置。
"""
import os
from pathlib import Path

# ---- 路径 ----
BASE_DIR = Path(__file__).resolve().parent.parent
CACHE_DIR = BASE_DIR / ".cache"
CACHE_DIR.mkdir(exist_ok=True)

# ---- 服务 ----
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8000"))
CORS_ORIGINS = ["*"]  # 本地开发：允许 file:// 前端直接 fetch

# ---- 可选数据源 Token ----
# Tushare Pro 分红数据可选源；未配置时自动降级为 AkShare 分红数据
TUSHARE_TOKEN = os.environ.get("TUSHARE_TOKEN", "").strip()

# ---- 策略参数（对齐 PRD 4.10，MVP 固定）----
BOLL_PERIOD = 20            # 布林线周期（日/周一致）
BOLL_STD_MULT = 2           # 布林线标准差倍数
MA_PERIOD = 60              # 均线 MA60
TREND_SLOPE_DAYS = 5        # 近5日斜率
TREND_UP_THR = 0.002        # 斜率 > +0.2% 视为上升
TREND_DOWN_THR = -0.002      # 斜率 < -0.2% 视为下降
REMIT_LEAVE_PCT = 0.01       # 提醒去重：离开 ±1% 重新触发

# 买入/卖出目标股息率与仓位（PRD 4.4 / 4.5）
BUY_LEVELS = [0.06, 0.055, 0.05]      # 6% / 5.5% / 5%（越跌越买）
SELL_LEVELS = [0.045, 0.04]            # 4.5% / 4%
BUY_RATIO = [0.30, 0.30, 0.40]         # 30% / 30% / 40%
SELL_RATIO = [0.50, 0.50]              # 50% / 50%

# ---- 缓存 TTL（秒）----
QUOTE_TTL = 60 * 60           # 1h
KLINE_TTL = 12 * 60 * 60      # 12h
DIVIDEND_TTL = 24 * 60 * 60   # 24h
NAME_TTL = 30 * 24 * 60 * 60  # 30d（股票简称极少变动）
STOCK_LIST_TTL = 6 * 60 * 60  # 6h
