"""轻量本地文件缓存（带 TTL）。

设计目标：避免短时间内重复请求 AkShare/Tushare，降低被限流风险。
不做强一致，仅作为可选优化层；缓存失效或读取失败均向上返回 None，
调用方再回源取数，绝不因缓存异常阻断主流程。
"""
import json
import time
from pathlib import Path
from config import CACHE_DIR


def _path(key: str) -> Path:
    safe = key.replace("/", "_").replace(":", "_").replace(" ", "_")
    return CACHE_DIR / f"{safe}.json"


def get(key: str, ttl: int):
    """命中返回值；未命中/过期/损坏返回 None。"""
    p = _path(key)
    try:
        if not p.exists():
            return None
        data = json.loads(p.read_text(encoding="utf-8"))
        ts = data.get("ts", 0)
        if time.time() - ts < ttl:
            return data.get("v")
    except Exception:
        # 缓存损坏不阻断业务
        return None
    return None


def set(key: str, value) -> None:
    """写入缓存；写入失败静默忽略。"""
    p = _path(key)
    try:
        p.write_text(
            json.dumps({"ts": time.time(), "v": value}, default=str, ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception:
        pass


def clear() -> int:
    """清空全部缓存（供调试用）。返回清理数量。"""
    n = 0
    try:
        for f in CACHE_DIR.glob("*.json"):
            try:
                f.unlink()
                n += 1
            except Exception:
                pass
    except Exception:
        pass
    return n
