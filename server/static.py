"""前端静态文件服务（带 no-cache 头，避免浏览器缓存旧版 HTML）。

用法：python server/static.py [port] [dir]
默认端口 8080，目录 frontend/
"""
import sys
import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer


class NoCacheHandler(SimpleHTTPRequestHandler):
    def end_headers(self):
        # 禁止缓存：每次都拉最新 HTML/JS
        self.send_header("Cache-Control", "no-store, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        super().end_headers()

    def log_message(self, *args, **kwargs):
        # 静默日志，避免刷屏
        pass


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    web_dir = sys.argv[2] if len(sys.argv) > 2 else "frontend"
    if os.path.isdir(web_dir):
        os.chdir(web_dir)
    handler = partial(NoCacheHandler, directory="." if os.path.isdir(".") else "/")
    srv = ThreadingHTTPServer(("127.0.0.1", port), handler)
    print("前端静态服务: http://127.0.0.1:%d  (no-cache)" % port)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.shutdown()


if __name__ == "__main__":
    main()
