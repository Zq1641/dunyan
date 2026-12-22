"""
遁言（Dunyan APP）v2.0 桌面 HTTP 服务全链路端到端测试：
1. 未携带 Session Token 访问 / 或 /api/* 强制返回 403
2. GET /?auth=<token> 换取 HttpOnly SameSite=Strict Cookie 并 302 跳转
3. 静态资源、页面注入 token 与 /api/status 验证
4. /api/passphrase/check 与 /api/guanji/encrypt 弱口令拦截 (400)
5. 观己加密 -> 读人解密 100% 原样还原 -> 二次解密 410 阅后即焚拦截
6. /api/identity/rotate 轮换印信并确认旧密文永久不可解
"""

from __future__ import annotations

import http.client
import json
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dunyan_app.server import create_server
from dunyan_core.name_generator import generate_high_entropy_ascii_name


def _raw_req(
    port: int,
    method: str,
    path: str,
    payload: dict | None = None,
    headers: dict | None = None,
):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    hdrs = dict(headers or {})
    body = None
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    conn.request(method, path, body=body, headers=hdrs)
    resp = conn.getresponse()
    data = resp.read()
    resp_headers = dict(resp.getheaders())
    conn.close()
    return resp.status, resp_headers, data


def main() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        server = create_server(
            host="127.0.0.1",
            port=0,
            burn_db_path=tmp / "e2e_burn.sqlite3",
            identity_path=tmp / "e2e_identity.json",
            scrypt_n=2**12,
        )
        port = server.server_address[1]
        token = getattr(server, "session_token")
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()

        try:
            # 1. 未鉴权直接访问必须返回 403
            code, _, _ = _raw_req(port, "GET", "/")
            assert code == 403, f"未鉴权访问 / 应返回 403，实际 {code}"
            code, _, _ = _raw_req(port, "GET", "/api/status")
            assert code == 403, f"未鉴权访问 /api/status 应返回 403，实际 {code}"
            print("[PASS] 1. 本地服务未携带 Session Token 访问全部被 403 拦截")

            # 2. ?auth=<token> 引导换取 HttpOnly Cookie + 302 跳转
            code, hdrs, _ = _raw_req(port, "GET", f"/?auth={token}")
            assert code == 302, f"期望 302，实际 {code}"
            set_cookie = hdrs.get("Set-Cookie", "")
            assert f"dunyan_sid={token}" in set_cookie and "HttpOnly" in set_cookie
            cookie_pair = f"dunyan_sid={token}"

            # 3. 携带 Cookie 加载首页与静态资源，且首页注入 dunyan-token
            code, _, body = _raw_req(port, "GET", "/", headers={"Cookie": cookie_pair})
            assert code == 200 and f'content="{token}"'.encode("utf-8") in body
            for p in ("/styles.css", "/app.js", "/assets/app-icon.jpg"):
                code, _, asset = _raw_req(port, "GET", p, headers={"Cookie": cookie_pair})
                assert code == 200 and len(asset) > 100, f"{p} failed: {code}"
            print("[PASS] 2. 会话引导 Cookie 下发、Token 注入与静态资源加载全部通过")

            api_hdrs = {"X-Dunyan-Token": token}

            # 4. /api/status 返回 30 字玄印印信
            code, _, raw = _raw_req(port, "GET", "/api/status", headers=api_hdrs)
            assert code == 200
            st = json.loads(raw.decode("utf-8"))
            assert st["ok"] and st["local_device_code"].startswith("玄印·")
            print(f"[PASS] 3. /api/status 正常：{st['beijing_time_short']} | {st['local_device_code'][:14]}...")

            # 5. 口令强度检测与弱口令拦截
            code, _, raw = _raw_req(
                port,
                "POST",
                "/api/passphrase/check",
                {"name_secret": "123456"},
                headers=api_hdrs,
            )
            assert code == 200 and json.loads(raw.decode("utf-8"))["meets_floor"] is False

            code, _, raw = _raw_req(
                port,
                "POST",
                "/api/guanji/encrypt",
                {
                    "plaintext": "Short test message",
                    "entry": "财运",
                    "name_secret": "张三",
                    "target_device_code": st["local_device_code"],
                    "use_llm": False,
                },
                headers=api_hdrs,
            )
            assert code == 400, f"弱口令应返回 400，实际 {code}: {raw}"
            print("[PASS] 4. 口令熵底线检查与弱口令起卦拦截 (HTTP 400) 生效")

            # 6. 高熵名讳 观己加密 -> 读人解密 -> 二次焚毁拦截
            strong_secret, _ = generate_high_entropy_ascii_name()
            secret_msg = "Dunyan App v2 E2E Test: Meet at South Gate 22:00! Key=#8899_OK."
            code, _, raw = _raw_req(
                port,
                "POST",
                "/api/guanji/encrypt",
                {
                    "plaintext": secret_msg,
                    "entry": "财运",
                    "name_secret": strong_secret,
                    "target_device_code": st["local_device_code"],
                    "use_llm": False,
                },
                headers=api_hdrs,
            )
            assert code == 200, raw
            enc = json.loads(raw.decode("utf-8"))
            assert enc["ok"] and enc["self_check_passed"] is True

            code, _, raw = _raw_req(
                port,
                "POST",
                "/api/duren/decrypt",
                {
                    "fortune_text": enc["fortune_text"],
                    "entry": "财运",
                    "name_secret": strong_secret,
                    "sent_beijing_time": enc["beijing_time"],
                },
                headers=api_hdrs,
            )
            assert code == 200, raw
            dec = json.loads(raw.decode("utf-8"))
            assert dec["ok"] and dec["english_plaintext"] == secret_msg

            code, _, raw = _raw_req(
                port,
                "POST",
                "/api/duren/decrypt",
                {
                    "fortune_text": enc["fortune_text"],
                    "entry": "财运",
                    "name_secret": strong_secret,
                    "sent_beijing_time": enc["beijing_time"],
                },
                headers=api_hdrs,
            )
            assert code == 410 and json.loads(raw.decode("utf-8"))["burned"] is True
            print("[PASS] 5. 高熵端到端加解密往返与 410 阅后即焚拦截生效")

            # 7. 轮换印信测试：轮换前密文不可再解
            code, _, raw = _raw_req(
                port,
                "POST",
                "/api/guanji/encrypt",
                {
                    "plaintext": "Before rotation message",
                    "entry": "事业",
                    "name_secret": strong_secret,
                    "target_device_code": st["local_device_code"],
                    "use_llm": False,
                },
                headers=api_hdrs,
            )
            assert code == 200
            pre_rot = json.loads(raw.decode("utf-8"))

            code, _, raw = _raw_req(port, "POST", "/api/identity/rotate", {}, headers=api_hdrs)
            assert code == 200
            rot = json.loads(raw.decode("utf-8"))
            assert rot["ok"] and rot["local_device_code"] != st["local_device_code"]

            code, _, _ = _raw_req(
                port,
                "POST",
                "/api/duren/decrypt",
                {
                    "fortune_text": pre_rot["fortune_text"],
                    "entry": "事业",
                    "name_secret": strong_secret,
                    "sent_beijing_time": pre_rot["beijing_time"],
                },
                headers=api_hdrs,
            )
            assert code == 400, f"轮换后旧密文不应解开，实际 HTTP {code}"
            print("[PASS] 6. /api/identity/rotate 印信轮换及前向保密拦截通过")
        finally:
            server.shutdown()
            server.server_close()

    print("\nALL E2E APP TESTS PASSED (100% OK)")


if __name__ == "__main__":
    main()
