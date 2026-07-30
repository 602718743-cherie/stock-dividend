#!/bin/zsh
# 红利股买卖建议系统 - 一键启动脚本（macOS）
# 双击本文件即可：创建虚拟环境 → 先装轻量必需依赖 → 启动取数服务 → 后台装数据源 → 打开前端
# 这样设计：服务最快速度就绪（避免前端 fetch failed），重依赖在后台装好后服务自动可用。
set -e
cd "$(dirname "$0")"
ROOT="$(pwd)"

echo "============================================"
echo " 红利股买卖建议系统 - 启动中"
echo "============================================"

# 1) 虚拟环境
if [ ! -d ".venv" ]; then
  echo "[1/6] 创建 Python 虚拟环境..."
  python3 -m venv .venv
fi

# 2) 先装「必需组」(fastapi/uvicorn/requests，体积小、安装快)
echo "[2/6] 安装必需依赖（fastapi/uvicorn，约 10-30s）..."
.venv/bin/python -m pip install -q --upgrade pip 2>/dev/null || true
.venv/bin/pip install -q fastapi "uvicorn[standard]" requests 2>&1 | tail -3 || \
  .venv/bin/pip install fastapi "uvicorn[standard]" requests

# 3) 启动取数服务（后台）
echo "[3/6] 启动本地取数服务 (端口 8000)..."
lsof -tiTCP:8000 -sTCP:LISTEN 2>/dev/null | xargs kill -9 2>/dev/null || true
.venv/bin/python server/app.py &
SERVER_PID=$!
echo "    服务进程 PID: $SERVER_PID"

# 4) 等待服务就绪 + 打开前端
echo "[4/6] 等待服务就绪..."
READY=0
for i in {1..30}; do
  if curl -s "http://127.0.0.1:8000/api/status" >/dev/null 2>&1; then
    echo "    ✅ 取数服务已就绪（数据源库仍在后台安装）"
    READY=1
    break
  fi
  sleep 1
done
if [ "$READY" = "0" ]; then
  echo "    ⚠ 服务未在预期内就绪，请检查 server/app.py 是否报错"
fi

# 5) 后台安装数据源依赖（不影响已启动的服务；装好后 data_layer 自动识别）
echo "[5/6] 后台安装数据源依赖（akshare/pandas/tushare，体积较大）..."
(
  .venv/bin/pip install -q akshare pandas tushare 2>&1 | tail -3
  echo "    ✅ 数据源依赖安装完成（取数服务将在下次刷新时自动启用 AkShare）"
) &
INSTALL_PID=$!

# 6) 启动前端静态服务（no-cache，避免浏览器缓存旧版）
echo "[6/6] 启动前端静态服务 (端口 8080，no-cache)..."
lsof -tiTCP:8080 -sTCP:LISTEN 2>/dev/null | xargs kill -9 2>/dev/null || true
.venv/bin/python server/static.py 8080 frontend &
FRONTEND_PID=$!

echo ""
echo "============================================"
echo " ✅ 启动完成"
echo " 取数服务: http://127.0.0.1:8000"
echo " 前端页面: http://127.0.0.1:8080/index.html"
LAN_IP=$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || echo "")
if [ -n "$LAN_IP" ]; then
  echo " 📱 手机访问: http://${LAN_IP}:8080/index.html"
  echo "    （手机需与电脑连同一 WiFi）"
fi
echo "============================================"
echo "（停止服务：kill $SERVER_PID $FRONTEND_PID 或关闭本终端窗口）"
echo ""

sleep 1
open "http://127.0.0.1:8080/index.html" 2>/dev/null || true
wait $SERVER_PID
