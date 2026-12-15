# -*- coding: utf-8 -*-
"""
本地金融终端启动入口
  python run.py            # 默认 127.0.0.1:8000，自动打开浏览器
  PORT=3000 HOST=0.0.0.0 NO_OPEN=1 python run.py   # 自定义
"""
import os
import threading
import time
import webbrowser

import uvicorn

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    host = os.environ.get("HOST", "127.0.0.1")
    if os.environ.get("NO_OPEN") != "1":
        threading.Timer(1.5, lambda: webbrowser.open(f"http://127.0.0.1:{port}")).start()
    print(f"\n  A股·期货 金融终端  http://{'localhost' if host=='127.0.0.1' else host}:{port}\n"
          "  数据来源：腾讯/新浪/东方财富公开行情接口（免费，仅供研究参考）\n")
    uvicorn.run("app.main:app", host=host, port=port, log_level="warning")
