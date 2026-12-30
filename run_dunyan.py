#!/usr/bin/env python3
"""
遁言（Dunyan APP）启动入口：
- 仅在 127.0.0.1 本地启动服务，强制随机 Session Token 会话鉴权
- 默认自动打开浏览器（附一次性 ?auth= 引导换取 HttpOnly Cookie）；--no-browser 供原生壳托管
"""

from __future__ import annotations

import argparse
import os
import signal
import socket
import sys
import threading
import webbrowser
from urllib.parse import urlencode, urlunparse

from dunyan_app.server import create_server


def _find_port(preferred: int = 18926) -> int:
    if preferred > 0:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", preferred)) != 0:
                return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

    parser = argparse.ArgumentParser(description="遁言本地服务")
    parser.add_argument("--no-browser", action="store_true", help="不自动拉起外部浏览器（供原生桌面壳托管）")
    parser.add_argument("--port", type=int, default=18926, help="监听端口（0 表示自动分配空闲端口）")
    args = parser.parse_args()

    host = "127.0.0.1"
    port = _find_port(args.port)
    env_token = os.environ.get("DUNYAN_SESSION_TOKEN", "").strip() or None
    try:
        server = create_server(host=host, port=port, session_token=env_token)
    except OSError:
        server = create_server(host=host, port=0, session_token=env_token)
    actual_port = int(server.server_address[1])
    token = getattr(server, "session_token", "")
    auth_target = urlunparse(("http", f"{host}:{actual_port}", "/", "", urlencode({"auth": token}), ""))

    def _handle_sigterm(_signum, _frame):
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _handle_sigterm)

    print(f"DUNYAN_READY {actual_port}", flush=True)
    if not args.no_browser:
        print(f"【遁言 APP】本地服务已启动：http://{host}:{actual_port}/（已开启本地会话令牌鉴权）", flush=True)
        print("按 Ctrl+C 可随时安全退出。", flush=True)
        threading.Timer(0.5, lambda: webbrowser.open(auth_target)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
