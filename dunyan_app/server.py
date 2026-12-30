"""
遁言（Dunyan）v2.0 本地桌面应用服务（纯本地 127.0.0.1，零外部依赖）：
- 强制 256-bit 随机 Session Token 鉴权（HttpOnly SameSite=Strict Cookie + X-Dunyan-Token 请求头）
- 双模式原生支持：纯本地离线模式（mode="offline"）与自定义大模型润色模式（mode="llm"）
- 支持 X25519 本机印信轮换 (/api/identity/rotate) 与口令熵强度检测 (/api/passphrase/check)
- 读人端始终 100% 纯离线解码 + 单机阅后即焚拦截
"""

from __future__ import annotations

import hmac
import json
import mimetypes
import os
import secrets
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict
from urllib.parse import parse_qs, urlparse

from dunyan_core.bazi import calc_bazi, get_current_beijing_time, shichen_remaining_minutes
from dunyan_core.burn_store import BurnedMessageError
from dunyan_core.device import seal_local_secret, unseal_local_secret
from dunyan_core.engine import DunyanEngine, _default_data_dir
from dunyan_core.lexicon_builder import PALACE_NAMES
from dunyan_core.llm_weaver import (
    LLMConfig,
    discover_llm_models,
    make_smart_llm_weaver,
    test_llm_connection,
)
from dunyan_core.name_generator import (
    evaluate_passphrase_strength,
    generate_high_entropy_ascii_name,
    generate_high_entropy_chinese_name,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = Path(__file__).resolve().parent / "static"
CONFIG_PATH = _default_data_dir() / ".dunyan_config.json"
ICON_PATH = PROJECT_ROOT / "ui_references" / "00_遁言APP图标_icon.jpg"


ALLOWED_UI_LANGS = ("zh", "en", "fr", "ja", "ko", "pt", "es", "de", "it", "ru")


class AppState:
    def __init__(
        self,
        burn_db_path: Path | None = None,
        identity_path: Path | None = None,
        scrypt_n: int = 2**16,
        session_token: str | None = None,
    ) -> None:
        self.engine = DunyanEngine(
            burn_db_path=burn_db_path,
            identity_path=identity_path,
            scrypt_n=scrypt_n,
        )
        self._config_lock = threading.Lock()
        self._crypto_sem = threading.Semaphore(2)
        env_tok = os.environ.get("DUNYAN_SESSION_TOKEN", "").strip()
        self.session_token = (session_token or env_tok or secrets.token_urlsafe(32)).strip()
        self.config: Dict[str, Any] = self._load_config()

    def _load_config(self) -> Dict[str, Any]:
        default_cfg: Dict[str, Any] = {
            "ui_lang": "zh",
            "llm": {
                "mode": "offline",
                "protocol": "openai",
                "base_url": "",
                "api_key": "",
                "model": "",
            },
            "contacts": [],
        }
        if not CONFIG_PATH.exists():
            return default_cfg
        try:
            loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            lang_in = str(loaded.get("ui_lang", "zh")).strip().lower()
            default_cfg["ui_lang"] = lang_in if lang_in in ALLOWED_UI_LANGS else "zh"
            llm_in = loaded.get("llm", {})
            if "mode" not in llm_in and "enabled" in llm_in:
                llm_in["mode"] = "llm" if llm_in.get("enabled") else "offline"
            default_cfg["llm"].update(llm_in)
            default_cfg["llm"]["api_key"] = unseal_local_secret(
                str(default_cfg["llm"].get("api_key", ""))
            )
            default_cfg["contacts"] = loaded.get("contacts", [])
            return default_cfg
        except Exception:
            return default_cfg

    def save_config(self, new_cfg: Dict[str, Any]) -> None:
        with self._config_lock:
            if "ui_lang" in new_cfg:
                lang_in = str(new_cfg.get("ui_lang", "zh")).strip().lower()
                if lang_in in ALLOWED_UI_LANGS:
                    self.config["ui_lang"] = lang_in
            if "llm" in new_cfg:
                llm_in = new_cfg["llm"]
                mode = str(llm_in.get("mode", "offline")).strip().lower()
                self.config["llm"]["mode"] = "llm" if mode == "llm" else "offline"
                proto = str(llm_in.get("protocol", "openai")).strip().lower()
                self.config["llm"]["protocol"] = (
                    proto if proto in ("openai", "anthropic", "gemini") else "openai"
                )
                self.config["llm"]["base_url"] = str(llm_in.get("base_url", "")).strip()
                self.config["llm"]["model"] = str(llm_in.get("model", "")).strip()
                key_in = str(llm_in.get("api_key", ""))
                if key_in and key_in != "********":
                    self.config["llm"]["api_key"] = key_in.strip()
                elif key_in == "":
                    self.config["llm"]["api_key"] = ""
            if "contacts" in new_cfg and isinstance(new_cfg["contacts"], list):
                cleaned = []
                for item in new_cfg["contacts"]:
                    label = str(item.get("label", "")).strip()
                    code = str(item.get("device_code", "")).strip()
                    if label and code:
                        cleaned.append({"label": label, "device_code": code})
                self.config["contacts"] = cleaned
            disk_cfg = {
                "ui_lang": self.config.get("ui_lang", "zh"),
                "llm": dict(self.config["llm"]),
                "contacts": self.config["contacts"],
            }
            if disk_cfg["llm"].get("api_key"):
                disk_cfg["llm"]["api_key"] = seal_local_secret(disk_cfg["llm"]["api_key"])
            CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = CONFIG_PATH.with_suffix(".tmp")
            tmp_path.write_text(
                json.dumps(disk_cfg, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            try:
                os.chmod(tmp_path, 0o600)
            except OSError:
                pass
            os.replace(tmp_path, CONFIG_PATH)
            try:
                os.chmod(CONFIG_PATH, 0o600)
            except OSError:
                pass

    def get_llm_config(self, override: Dict[str, Any] | None = None) -> LLMConfig:
        llm = dict(self.config["llm"])
        if override:
            for field in ("mode", "protocol", "base_url", "model"):
                if field in override:
                    llm[field] = str(override[field]).strip()
            if "api_key" in override:
                k = str(override["api_key"]).strip()
                if k and k != "********":
                    llm["api_key"] = k
        return LLMConfig(
            mode=str(llm.get("mode", "offline")),
            protocol=str(llm.get("protocol", "openai")),
            base_url=str(llm.get("base_url", "")),
            api_key=str(llm.get("api_key", "")),
            model=str(llm.get("model", "")),
        )


def make_handler(state: AppState):
    class DunyanHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_security_headers(self) -> None:
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                "connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'",
            )

        def _is_valid_local_request(self) -> bool:
            host = (self.headers.get("Host") or "").strip().lower()
            host_only = host.split(":", 1)[0]
            if host_only not in ("127.0.0.1", "localhost"):
                return False
            origin = (self.headers.get("Origin") or "").strip()
            if origin:
                parsed_origin = urlparse(origin)
                if (parsed_origin.hostname or "").lower() not in ("127.0.0.1", "localhost"):
                    return False
            return True

        @staticmethod
        def _extract_cookie_from_header(raw_cookie: str) -> str:
            for part in raw_cookie.split(";"):
                item = part.strip()
                if item.startswith("dunyan_sid="):
                    return item[len("dunyan_sid=") :].strip()
            return ""

        def _has_valid_token(self, require_header: bool = False) -> bool:
            hdr_token = (self.headers.get("X-Dunyan-Token") or "").strip()
            if hdr_token and hmac.compare_digest(hdr_token, state.session_token):
                return True
            if require_header:
                return False
            cookie_token = DunyanHandler._extract_cookie_from_header(self.headers.get("Cookie") or "")
            return bool(cookie_token and hmac.compare_digest(cookie_token, state.session_token))

        def _send_json(self, status: int, payload: Dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self._send_security_headers()
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> Dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            if length > 256 * 1024:
                raise ValueError("请求体过大")
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8"))

        def do_GET(self) -> None:
            if not self._is_valid_local_request():
                self.send_error(HTTPStatus.FORBIDDEN, "Forbidden")
                return
            parsed = urlparse(self.path)
            path = parsed.path

            if path in ("/", ""):
                qs = parse_qs(parsed.query)
                auth_param = (qs.get("auth", [""])[0] or "").strip()
                if auth_param:
                    if not hmac.compare_digest(auth_param, state.session_token):
                        self.send_error(HTTPStatus.FORBIDDEN, "Invalid session token")
                        return
                    self.send_response(HTTPStatus.FOUND)
                    self.send_header("Location", "/")
                    self.send_header(
                        "Set-Cookie",
                        f"dunyan_sid={state.session_token}; HttpOnly; SameSite=Strict; Path=/",
                    )
                    self.send_header("Cache-Control", "no-store")
                    self._send_security_headers()
                    self.end_headers()
                    return

                if not self._has_valid_token(require_header=False):
                    self.send_error(HTTPStatus.FORBIDDEN, "Session authentication required")
                    return

                index_path = (STATIC_DIR / "index.html").resolve()
                html_text = index_path.read_text(encoding="utf-8")
                meta_tag = f'  <meta name="dunyan-token" content="{state.session_token}" />\n</head>'
                data = html_text.replace("</head>", meta_tag, 1).encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self._send_security_headers()
                self.end_headers()
                self.wfile.write(data)
                return

            if path.startswith("/api/"):
                if not self._has_valid_token(require_header=True):
                    self._send_json(
                        HTTPStatus.FORBIDDEN,
                        {"ok": False, "error": "本地会话鉴权失败"},
                    )
                    return

                if path == "/api/random-name":
                    qs = parse_qs(parsed.query)
                    kind = (qs.get("kind", ["ascii"])[0] or "ascii").strip().lower()
                    if kind == "zh":
                        name, entropy = generate_high_entropy_chinese_name()
                    else:
                        kind = "ascii"
                        name, entropy = generate_high_entropy_ascii_name()
                    self._send_json(
                        HTTPStatus.OK,
                        {"ok": True, "kind": kind, "name": name, "entropy_bits": entropy},
                    )
                    return

                if path == "/api/status":
                    now_bj = get_current_beijing_time()
                    bazi = calc_bazi(now_bj)
                    llm = state.config["llm"]
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": True,
                            "beijing_time": now_bj.strftime("%Y-%m-%d %H:%M:%S"),
                            "beijing_time_short": now_bj.strftime("%Y-%m-%d %H:%M"),
                            "shichen_minutes_left": shichen_remaining_minutes(now_bj),
                            "bazi_text": bazi.text,
                            "pillars": {
                                "year": bazi.year.text,
                                "month": bazi.month.text,
                                "day": bazi.day.text,
                                "hour": bazi.hour.text,
                            },
                            "local_device_code": state.engine.local_device_code,
                            "palaces": list(PALACE_NAMES),
                            "work_mode": llm.get("mode", "offline"),
                            "llm_model": llm.get("model", ""),
                            "ui_lang": state.config.get("ui_lang", "zh"),
                            "contacts": state.config.get("contacts", []),
                        },
                    )
                    return

                if path == "/api/settings":
                    llm = state.config["llm"]
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": True,
                            "llm": {
                                "mode": llm.get("mode", "offline"),
                                "protocol": llm.get("protocol", "openai"),
                                "base_url": llm.get("base_url", ""),
                                "api_key": "********" if llm.get("api_key") else "",
                                "has_api_key": bool(llm.get("api_key")),
                                "model": llm.get("model", ""),
                            },
                            "contacts": state.config.get("contacts", []),
                            "local_device_code": state.engine.local_device_code,
                        },
                    )
                    return

                self.send_error(HTTPStatus.NOT_FOUND, "Unknown API Endpoint")
                return

            if not self._has_valid_token(require_header=False):
                self.send_error(HTTPStatus.FORBIDDEN, "Session authentication required")
                return

            if path == "/assets/app-icon.jpg" and ICON_PATH.exists():
                data = ICON_PATH.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(data)))
                self._send_security_headers()
                self.end_headers()
                self.wfile.write(data)
                return

            rel = path.lstrip("/")
            target = (STATIC_DIR / rel).resolve()
            if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
                self.send_error(HTTPStatus.NOT_FOUND, "Not Found")
                return

            ctype, _ = mimetypes.guess_type(str(target))
            data = target.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", f"{ctype or 'application/octet-stream'}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self._send_security_headers()
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self) -> None:
            if not self._is_valid_local_request():
                self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "仅允许本机页面访问"})
                return
            if not self._has_valid_token(require_header=True):
                self._send_json(HTTPStatus.FORBIDDEN, {"ok": False, "error": "本地会话鉴权失败"})
                return

            parsed = urlparse(self.path)
            path = parsed.path

            try:
                body = self._read_json()
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": f"请求格式无效: {exc}"})
                return

            if path == "/api/settings/lang":
                try:
                    lang = str(body.get("ui_lang", "zh")).strip().lower()
                    if lang not in ALLOWED_UI_LANGS:
                        raise ValueError(f"Unsupported language: {lang}")
                    state.save_config({"ui_lang": lang})
                    self._send_json(HTTPStatus.OK, {"ok": True, "ui_lang": state.config["ui_lang"]})
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                return

            if path == "/api/settings":
                try:
                    state.save_config(body)
                    self._send_json(HTTPStatus.OK, {"ok": True})
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                return

            if path == "/api/settings/test-llm":
                cfg = state.get_llm_config(override=body.get("llm"))
                ok, msg = test_llm_connection(cfg)
                self._send_json(HTTPStatus.OK, {"ok": ok, "message": msg})
                return

            if path == "/api/settings/discover-models":
                cfg = state.get_llm_config(override=body.get("llm"))
                ok, models, msg = discover_llm_models(cfg)
                self._send_json(HTTPStatus.OK, {"ok": ok, "models": models, "message": msg})
                return

            if path == "/api/identity/rotate":
                try:
                    raw_grace = int(body.get("grace_hours", 0))
                    grace_hours = raw_grace if raw_grace in (0, 24, 168) else 0
                    new_code = state.engine.rotate_local_identity(grace_hours=grace_hours)
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": True,
                            "local_device_code": new_code,
                            "grace_hours": grace_hours,
                        },
                    )
                except Exception as exc:
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})
                return

            if path == "/api/guanji/reformat":
                try:
                    fortune_text = str(body.get("fortune_text", ""))
                    style = str(body.get("style", "classic")).strip().lower()
                    if style not in ("classic", "epistle", "oracle"):
                        style = "classic"
                    formatted = state.engine.reformat_fortune_text(fortune_text, style=style)
                    self._send_json(
                        HTTPStatus.OK,
                        {"ok": True, "fortune_text": formatted, "style": style},
                    )
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                return

            if path == "/api/passphrase/check":
                res = evaluate_passphrase_strength(str(body.get("name_secret", "")))
                self._send_json(HTTPStatus.OK, {"ok": True, **res})
                return

            if path == "/api/guanji/encrypt":
                try:
                    plaintext = str(body.get("plaintext", ""))
                    entry = str(body.get("entry", "事业"))
                    name_secret = str(body.get("name_secret", ""))
                    target_device_code = str(body.get("target_device_code", "")).strip() or None
                    allow_llm = bool(body.get("use_llm", True))

                    llm_cfg = state.get_llm_config()
                    weaver_mode = "offline"
                    llm_diagnostic = ""

                    if allow_llm and llm_cfg.is_ready():
                        diag: Dict[str, Any] = {}
                        smart_fn = make_smart_llm_weaver(
                            llm_cfg,
                            state.engine.vault.extract_anchors_from_text,
                            diagnostics_out=diag,
                        )
                        used_llm_text = {"val": ""}

                        def _safe_weaver(anchors, entry_name, bazi_text):
                            try:
                                txt = smart_fn(anchors, entry_name, bazi_text)
                                used_llm_text["val"] = txt
                                return txt
                            except Exception as exc:
                                diag["error"] = str(exc)
                                return ""

                        with state._crypto_sem:
                            res = state.engine.guan_ji_encrypt(
                                english_plaintext=plaintext,
                                entry=entry,
                                name_secret=name_secret,
                                target_device_code=target_device_code,
                                llm_weaver=_safe_weaver,
                                max_llm_retries=1,
                            )
                        if used_llm_text["val"] and res.fortune_text == used_llm_text["val"]:
                            weaver_mode = "llm"
                        else:
                            weaver_mode = "offline_fallback"
                            llm_diagnostic = diag.get("error", "模型润色未通过校核，已回退纯本地排盘")
                    else:
                        with state._crypto_sem:
                            res = state.engine.guan_ji_encrypt(
                                english_plaintext=plaintext,
                                entry=entry,
                                name_secret=name_secret,
                                target_device_code=target_device_code,
                            )

                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": True,
                            "fortune_text": res.fortune_text,
                            "beijing_time": res.beijing_time_str,
                            "bazi_text": res.bazi_text,
                            "entry_name": res.entry_name,
                            "anchor_count": res.anchor_count,
                            "palace_distribution": res.palace_distribution,
                            "self_check_passed": res.self_check_passed,
                            "weaver_mode": weaver_mode,
                            "llm_diagnostic": llm_diagnostic,
                        },
                    )
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                return

            if path == "/api/duren/inspect":
                fortune_text = str(body.get("fortune_text", ""))
                anchors = state.engine.vault.extract_anchors_from_text(fortune_text)
                cnt = len(anchors)
                if not fortune_text.strip():
                    status, msg = "empty", ""
                elif 89 <= cnt <= 150:
                    bucket = "短档" if cnt <= 104 else "长档"
                    status, msg = "ok", f"已识别 {cnt} 个有效锚点（{bucket}完整）"
                elif cnt == 0:
                    status, msg = "none", "未识别到有效卦象锚点词"
                elif cnt < 89:
                    status, msg = "too_short", f"仅识别到 {cnt} 词（正常 89~144 词），密文可能被截断"
                else:
                    status, msg = "too_long", f"识别到 {cnt} 词（超出 144 词上限），可能粘入了多余文本"
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "char_count": len(fortune_text),
                        "anchor_count": cnt,
                        "status": status,
                        "message": msg,
                    },
                )
                return

            if path == "/api/duren/decrypt":
                try:
                    fortune_text = str(body.get("fortune_text", ""))
                    entry = str(body.get("entry", "事业"))
                    name_secret = str(body.get("name_secret", ""))
                    sent_beijing_time = str(body.get("sent_beijing_time", "")).strip()

                    with state._crypto_sem:
                        res = state.engine.du_ren_decrypt(
                            fortune_text=fortune_text,
                            entry=entry,
                            name_secret=name_secret,
                            sent_beijing_time=sent_beijing_time,
                            enforce_burn=True,
                        )
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": True,
                            "english_plaintext": res.english_plaintext,
                            "bazi_text": res.bazi_text,
                            "entry_name": res.entry_name,
                        },
                    )
                except BurnedMessageError as exc:
                    self._send_json(
                        HTTPStatus.GONE,
                        {"ok": False, "burned": True, "error": str(exc)},
                    )
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
                return

            self.send_error(HTTPStatus.NOT_FOUND, "Unknown API Endpoint")

    return DunyanHandler


def create_server(
    host: str = "127.0.0.1",
    port: int = 18926,
    burn_db_path: Path | None = None,
    identity_path: Path | None = None,
    scrypt_n: int = 2**16,
    session_token: str | None = None,
) -> ThreadingHTTPServer:
    state = AppState(
        burn_db_path=burn_db_path,
        identity_path=identity_path,
        scrypt_n=scrypt_n,
        session_token=session_token,
    )
    server = ThreadingHTTPServer((host, port), make_handler(state))
    server.daemon_threads = True
    setattr(server, "session_token", state.session_token)
    return server
