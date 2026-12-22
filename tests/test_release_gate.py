"""
遁言（Dunyan）v2.0 发布前最终门禁测试套件（Release Gate）：
覆盖密码学、边界天文八字、30 字 X25519 印信校验、高熵生成器与弱口令拦截、
并发阅后即焚竞态、本地 Session Token 鉴权、macOS 硬编码防截屏、零 XSS 与开源隐私巡检。
"""

from __future__ import annotations

import stat
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlunparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dunyan_app.server import AppState, make_handler
from dunyan_core.bazi import BEIJING_TZ, calc_bazi, parse_beijing_time_str
from dunyan_core.burn_store import BurnedMessageError
from dunyan_core.cipher_primitives import (
    MAX_FUZZY_PAD_BYTES,
    pack_ascii_message,
    unpack_ascii_message,
    x25519_generate_keypair,
)
from dunyan_core.device import (
    decode_public_key_hanzi,
    encode_public_key_hanzi,
)
from dunyan_core.engine import DunyanEngine
from dunyan_core.llm_weaver import _build_ssl_context, _validate_http_url
from dunyan_core.name_generator import (
    generate_high_entropy_ascii_name,
    generate_high_entropy_chinese_name,
    validate_passphrase_for_encrypt,
)


def test_bazi_boundaries() -> None:
    b1 = calc_bazi(datetime(2026, 12, 19, 22, 59, tzinfo=BEIJING_TZ))
    b2 = calc_bazi(datetime(2026, 12, 19, 23, 0, tzinfo=BEIJING_TZ))
    assert b1.day.text != b2.day.text
    assert b1.hour.text.endswith("亥") and b2.hour.text.endswith("子")

    pre_lc = calc_bazi(datetime(2026, 2, 4, 3, 0, tzinfo=BEIJING_TZ))
    post_lc = calc_bazi(datetime(2026, 2, 4, 5, 0, tzinfo=BEIJING_TZ))
    assert pre_lc.year.text == "乙巳" and post_lc.year.text == "丙午"
    assert pre_lc.month.text.endswith("丑") and post_lc.month.text.endswith("寅")

    for s in ("2026-12-19 21", "2026-12-19 21:18", "2026-12-19 21:18:45"):
        dt = parse_beijing_time_str(s)
        assert dt.hour == 21
    print("[PASS] 1. 节气立春边界、23:00 换日边界与多格式时间解析通过")


def test_hanzi_public_key_validation() -> None:
    _, pk = x25519_generate_keypair()
    code = encode_public_key_hanzi(pk)
    assert decode_public_key_hanzi(code) == pk
    assert decode_public_key_hanzi(code.replace("·", "")) == pk
    assert decode_public_key_hanzi(code.replace("·", "-")) == pk

    bad_char = "中" if code[-1] != "中" else "国"
    try:
        decode_public_key_hanzi(code[:-1] + bad_char)
        raise AssertionError("篡改印信校验和应被拒绝")
    except ValueError:
        pass

    try:
        decode_public_key_hanzi("艮山·甲子·丙寅·戊辰·庚午·壬申")
        raise AssertionError("旧版 v1.0 12 字道号应被拒绝")
    except ValueError:
        pass
    print(f"[PASS] 2. 纯汉字 30 字 X25519 印信编解码与校验位拦截通过（样例：{code[:14]}...）")


def test_ascii_edge_lengths() -> None:
    for length in (1, 48, 49, 100):
        sample = ("A!0?z~" * 20)[:length]
        packed = pack_ascii_message(sample)
        if length <= 48:
            assert 43 <= len(packed) <= 43 + MAX_FUZZY_PAD_BYTES
        else:
            assert 89 <= len(packed) <= 89 + MAX_FUZZY_PAD_BYTES
        assert unpack_ascii_message(packed) == sample

    for bad in ("", "A" * 101, "Hello中文"):
        try:
            pack_ascii_message(bad)
            raise AssertionError(f"非法明文应被拒绝: {bad!r}")
        except ValueError:
            pass
    print("[PASS] 3. 1/48/49/100 边界长度 7-bit + 随机模糊打包校验通过")


def test_concurrent_burn_race() -> None:
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        eng = DunyanEngine(
            burn_db_path=tdp / "race.sqlite3",
            identity_path=tdp / "race_id.json",
            scrypt_n=2**12,
        )
        pt = "Concurrent burn race check #2026"
        t_str = "2026-12-19 22:10"
        secret, _ = generate_high_entropy_ascii_name()
        res = eng.guan_ji_encrypt(pt, "运程", secret, eng.local_device_code, t_str)

        successes = []
        burned_hits = []
        barrier = threading.Barrier(6)

        def worker():
            barrier.wait()
            try:
                dec = eng.du_ren_decrypt(res.fortune_text, "运程", secret, t_str, enforce_burn=True)
                successes.append(dec.english_plaintext)
            except BurnedMessageError:
                burned_hits.append(1)

        threads = [threading.Thread(target=worker) for _ in range(6)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()

        assert len(successes) == 1 and successes[0] == pt
        assert len(burned_hits) == 5
    print("[PASS] 4. 6 线程并发阅后即焚竞态测试通过（严格仅放行 1 次，其余 5 次全部原子拦截）")


def test_security_hardening() -> None:
    ctx = _build_ssl_context()
    assert ctx.verify_mode != 0, "TLS 证书校验绝不可关闭"

    valid_api = urlunparse(("https", "api.deepseek.com", "/chat/completions", "", "", ""))
    assert _validate_http_url(valid_api) == valid_api
    for scheme, netloc, path in [
        ("file", "", "/etc/passwd"),
        ("ftp", "example.com", "/a"),
        ("javascript", "", "alert(1)"),
    ]:
        bad_url = urlunparse((scheme, netloc, path, "", "", ""))
        try:
            _validate_http_url(bad_url)
            raise AssertionError(f"非法协议应被拒绝: {bad_url}")
        except ValueError:
            pass

    class _Req:
        def __init__(self, headers):
            self.headers = headers

    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        st = AppState(
            burn_db_path=tdp / "h_burn.sqlite3",
            identity_path=tdp / "h_id.json",
            scrypt_n=2**12,
            session_token="GateSecretToken_2026_XYZ",
        )
        assert stat.S_IMODE((tdp / "h_id.json").stat().st_mode) == 0o600
        hcls = make_handler(st)
        evil_origin = urlunparse(("https", "evil.example", "", "", "", ""))
        assert hcls._is_valid_local_request(_Req({"Host": "127.0.0.1:18926"})) is True
        assert hcls._is_valid_local_request(_Req({"Host": "evil.example:18926"})) is False
        assert hcls._is_valid_local_request(_Req({"Host": "127.0.0.1:18926", "Origin": evil_origin})) is False

        assert hcls._has_valid_token(_Req({"X-Dunyan-Token": "GateSecretToken_2026_XYZ"}), require_header=True) is True
        assert hcls._has_valid_token(_Req({"Cookie": "dunyan_sid=GateSecretToken_2026_XYZ"}), require_header=True) is False
        assert hcls._has_valid_token(_Req({"Cookie": "dunyan_sid=GateSecretToken_2026_XYZ"}), require_header=False) is True

    app_js = (ROOT / "dunyan_app/static/app.js").read_text(encoding="utf-8")
    for line in app_js.splitlines():
        if ".innerHTML" in line and '= ""' not in line:
            raise AssertionError(f"发现非空 innerHTML 赋值（XSS 风险）: {line.strip()}")

    swift_src = (ROOT / "build/macos/DunyanApp.swift").read_text(encoding="utf-8")
    assert "window.sharingType = .none" in swift_src, "macOS 原生壳必须硬编码开启防截屏"
    assert "org.nspasteboard.ConcealedType" in swift_src, "剪贴板敏感复制必须写入隐私标记"

    gitignore_txt = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".dunyan_identity.json" in gitignore_txt, ".gitignore 必须屏蔽本机私钥文件"

    for req_file in (".gitignore", "README.md", "LICENSE"):
        assert (ROOT / req_file).is_file(), f"缺少开源必备文件: {req_file}"
    cfg = ROOT / ".dunyan_config.json"
    if cfg.exists():
        assert stat.S_IMODE(cfg.stat().st_mode) == 0o600, ".dunyan_config.json 权限必须为 0600"
    print("[PASS] 5. TLS、SSRF、Session Token、硬编码防截屏、隐私剪贴板、零 XSS 与开源文件巡检全部通过")


def test_full_n16_roundtrip() -> None:
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        eng = DunyanEngine(
            burn_db_path=tdp / "n16.sqlite3",
            identity_path=tdp / "n16_id.json",
        )
        assert eng.scrypt_n == 2**16
        a_name, a_bits = generate_high_entropy_ascii_name()
        z_name, z_bits = generate_high_entropy_chinese_name()
        assert a_bits >= 130.0 and z_bits >= 140.0
        assert validate_passphrase_for_encrypt(a_name)["meets_floor"]
        assert validate_passphrase_for_encrypt(z_name)["meets_floor"]

        for palace, secret, pt in [
            ("事业", a_name, "Final Release Gate v2: 100% ASCII OK! [0-9a-zA-Z]"),
            ("健康", z_name, "X" * 100),
        ]:
            t0 = time.perf_counter()
            enc = eng.guan_ji_encrypt(pt, palace, secret, eng.local_device_code, "2026-12-19 23:30")
            dec = eng.du_ren_decrypt(enc.fortune_text, palace, secret, "2026-12-19 23:30", enforce_burn=True)
            elapsed = (time.perf_counter() - t0) * 1000
            assert dec.english_plaintext == pt
            print(f"  -> {palace}宫 ({len(pt)}字符, {enc.anchor_count}词) N=2^16 往返成功 ({elapsed:.0f} ms)")
    print("[PASS] 6. Scrypt N=2^16 (64 MB) + X25519 + 高熵随机名讳全链路往返通过")


def main() -> None:
    test_bazi_boundaries()
    test_hanzi_public_key_validation()
    test_ascii_edge_lengths()
    test_concurrent_burn_race()
    test_security_hardening()
    test_full_n16_roundtrip()
    print("\nALL RELEASE GATE CHECKS PASSED (100% READY FOR OPEN-SOURCE)")


if __name__ == "__main__":
    main()
