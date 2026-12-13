#!/usr/bin/env python3
"""
LeetGPU.exe 的入口: 双击 -> 起 server -> 开浏览器。关掉这个黑窗口 = 关 server。

exe 只是个壳: server.py / scaffold.py / fsrs.py 运行时从仓库里 import(不打进 exe),
所以改后端不用重新打包; 数据照旧在 problems/ 和 dashboard/*.jsonl。
前端产物优先用仓库里的 dashboard/web/dist/, 没有就用打包时塞进 exe 的那份。

仓库位置: 环境变量 LGPU_ROOT, 否则从 exe 所在目录往上找含 dashboard/server.py 的目录。

打包: npm run build:exe   (= npm run build && pyinstaller ... , 产物 ./LeetGPU.exe)
"""
from __future__ import annotations

import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

# server.py 运行时才 import, PyInstaller 看不见它的依赖 —— 在这里显式 import 一遍, 让它们进 exe
import ast, json, math, mimetypes, re, shutil, sqlite3, subprocess  # noqa: E401,F401
import http.server, urllib.error, urllib.parse, urllib.request  # noqa: E401,F401
from datetime import date, timedelta  # noqa: F401


def find_root() -> Path | None:
    env = os.environ.get("LGPU_ROOT")
    starts = [Path(env)] if env else []
    base = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
    starts += [base, Path.cwd()]
    for s in starts:
        for d in [s, *s.parents]:
            if (d / "dashboard" / "server.py").is_file():
                return d
    return None


def port_in_use(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def fail(msg: str):
    print(msg)
    input("\n按回车退出 ")
    sys.exit(1)


def main():
    root = find_root()
    if root is None:
        fail("找不到 leetgpu-tracker 仓库 —— 把 LeetGPU.exe 放进仓库目录, 或者设环境变量 LGPU_ROOT=仓库路径")
    os.chdir(root)
    sys.path.insert(0, str(root / "dashboard"))
    import server

    url = f"http://localhost:{server.PORT}"
    if port_in_use(server.PORT):
        print(f"{url} 已经有 server 在跑了, 直接打开浏览器")
        webbrowser.open(url)
        time.sleep(1.5)
        return

    bundled = Path(getattr(sys, "_MEIPASS", "")) / "web_dist"
    if not (server.WEB_DIST / "index.html").is_file() and (bundled / "index.html").is_file():
        server.WEB_DIST = bundled

    print(f"仓库: {root}")

    def open_when_ready():
        for _ in range(100):
            if port_in_use(server.PORT):
                webbrowser.open(url)
                return
            time.sleep(0.1)

    threading.Thread(target=open_when_ready, daemon=True).start()
    try:
        server.main()
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001  双击启动时报错别一闪而过
        import traceback
        traceback.print_exc()
        fail(f"\nserver 起不来: {e}")


if __name__ == "__main__":
    main()
