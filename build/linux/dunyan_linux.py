#!/usr/bin/env python3
"""
遁言（Dunyan）Linux 原生桌面轻壳：
- 启动内置 run_dunyan.py --no-browser --port 0（附 256-bit 随机 Session Token）
- 优先使用 GTK3 + WebKit2GTK（无痕存储、原生 copyText 30s 自动清剪贴板）
- 若精简环境未安装 WebKit2GTK，则自动回退系统默认浏览器打开，确保开箱可用
"""

from __future__ import annotations

import os
import secrets
import signal
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from urllib.parse import urlencode, urlunparse


def _find_app_dir() -> Path:
    here = Path(__file__).resolve().parent
    candidate = here / "app"
    if (candidate / "run_dunyan.py").exists():
        return candidate
    if (here / "run_dunyan.py").exists():
        return here
    raise FileNotFoundError("未找到内置 run_dunyan.py")


def _start_backend(app_dir: Path, token: str):
    data_dir = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "dunyan"
    data_dir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["DUNYAN_DATA_DIR"] = str(data_dir)
    env["DUNYAN_SESSION_TOKEN"] = token
    env["PYTHONUNBUFFERED"] = "1"
    proc = subprocess.Popen(
        [sys.executable, str(app_dir / "run_dunyan.py"), "--no-browser", "--port", "0"],
        cwd=str(app_dir),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        line = proc.stdout.readline() if proc.stdout else ""
        if not line:
            if proc.poll() is not None:
                err = proc.stderr.read() if proc.stderr else ""
                raise RuntimeError(f"本地服务异常退出：{err}")
            time.sleep(0.05)
            continue
        if line.startswith("DUNYAN_READY "):
            port = int(line.replace("DUNYAN_READY ", "").strip())
            return proc, port
    proc.terminate()
    raise TimeoutError("本地加密引擎启动超时")


def _stop_backend(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=1.5)
    except subprocess.TimeoutExpired:
        proc.kill()


def _try_gtk_window(url: str, proc: subprocess.Popen) -> bool:
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        try:
            gi.require_version("WebKit2", "4.1")
        except ValueError:
            gi.require_version("WebKit2", "4.0")
        from gi.repository import Gdk, GLib, Gtk, WebKit2
    except Exception:
        return False

    win = Gtk.Window(title="遁言")
    win.set_default_size(1160, 820)
    win.set_size_request(920, 640)
    win.set_position(Gtk.WindowPosition.CENTER)

    icon_path = Path("/usr/share/icons/hicolor/256x256/apps/dunyan.png")
    if icon_path.exists():
        try:
            win.set_icon_from_file(str(icon_path))
        except Exception:
            pass

    data_mgr = WebKit2.WebsiteDataManager.new_ephemeral()
    web_ctx = WebKit2.WebContext.new_with_website_data_manager(data_mgr)
    ucm = WebKit2.UserContentManager()
    ucm.register_script_message_handler("copyText")

    last_copy = {"text": "", "seq": 0}

    def _on_copy(_ucm, js_result):
        try:
            val = js_result.get_js_value()
            if val.is_object():
                text = val.object_get_property("text").to_string()
                sensitive = bool(val.object_get_property("sensitive").to_boolean())
                clear_sec = int(val.object_get_property("clearAfterSeconds").to_int32() or 30)
            else:
                text = val.to_string()
                sensitive = False
                clear_sec = 30
            cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
            cb.set_text(text, -1)
            cb.store()
            if sensitive:
                last_copy["seq"] += 1
                cur_seq = last_copy["seq"]
                last_copy["text"] = text
                delay = max(5, min(clear_sec, 120))

                def _clear():
                    if last_copy["seq"] == cur_seq:
                        cur = cb.wait_for_text() or ""
                        if cur == last_copy["text"]:
                            cb.clear()
                    return False

                GLib.timeout_add_seconds(delay, _clear)
        except Exception:
            pass

    ucm.connect("script-message-received::copyText", _on_copy)

    webview = WebKit2.WebView.new_with_user_content_manager(ucm)
    webview.get_settings().set_enable_developer_extras(False)
    web_ctx_unused = web_ctx  # keep reference alive
    _ = web_ctx_unused

    def _on_decide_policy(_wv, decision, decision_type):
        if decision_type == WebKit2.PolicyDecisionType.NAVIGATION_ACTION:
            uri = decision.get_navigation_action().get_request().get_uri() or ""
            lower = uri.lower()
            if lower.startswith(("http://127.0.0.1:", "http://localhost:", "about:", "data:")):
                return False
            if lower.startswith(("https://", "mailto:")):
                try:
                    Gtk.show_uri_on_window(win, uri, Gdk.CURRENT_TIME)
                except Exception:
                    webbrowser.open(uri)
            decision.ignore()
            return True
        return False

    webview.connect("decide-policy", _on_decide_policy)
    webview.load_uri(url)
    win.add(webview)

    def _on_destroy(*_args):
        _stop_backend(proc)
        Gtk.main_quit()

    win.connect("destroy", _on_destroy)
    win.show_all()
    Gtk.main()
    return True


def main() -> None:
    app_dir = _find_app_dir()
    token = secrets.token_hex(32)
    proc, port = _start_backend(app_dir, token)
    url = urlunparse(("http", f"127.0.0.1:{port}", "/", "", urlencode({"auth": token}), ""))

    def _handle_sig(_sig, _frame):
        _stop_backend(proc)
        sys.exit(0)

    signal.signal(signal.SIGTERM, _handle_sig)
    signal.signal(signal.SIGINT, _handle_sig)

    try:
        if not _try_gtk_window(url, proc):
            print(f"【遁言】未检测到 GTK3/WebKit2GTK，已在系统浏览器中打开：http://127.0.0.1:{port}/")
            print("关闭本终端窗口或按 Ctrl+C 可安全退出。")
            threading.Timer(0.3, lambda: webbrowser.open(url)).start()
            proc.wait()
    finally:
        _stop_backend(proc)


if __name__ == "__main__":
    main()
