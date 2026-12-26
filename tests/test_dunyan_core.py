"""
遁言（Dunyan）v2.0 核心密码库全链路自动化测试套件：
1. RFC 8439 ChaCha20-Poly1305 官方测试向量校验
2. RFC 7748 X25519 椭圆曲线官方测试向量校验
3. 离线北京时间与节气四柱八字边界测试
4. 八宫 4096 词纯汉字词海与随机长度模糊填充校验
5. 八宫严格均匀跳频分布检验（确认无主宫偏置，均等 ~12.5%）
6. 口令熵底线拦截、X25519 跨设备隔离、轮换印信前向保密与单机阅后即焚测试
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dunyan_core.bazi import calc_bazi, parse_beijing_time_str
from dunyan_core.burn_store import BurnedMessageError
from dunyan_core.cipher_primitives import (
    MAX_FUZZY_PAD_BYTES,
    chacha20_poly1305_decrypt,
    chacha20_poly1305_encrypt,
    pack_ascii_message,
    unpack_ascii_message,
    x25519,
    x25519_dh,
)
from dunyan_core.device import (
    decode_public_key_hanzi,
    encode_public_key_hanzi,
)
from dunyan_core.engine import DunyanEngine
from dunyan_core.lexicon_builder import PALACE_NAMES, save_lexicon
from dunyan_core.name_generator import (
    evaluate_passphrase_strength,
    generate_high_entropy_ascii_name,
    generate_high_entropy_chinese_name,
    validate_passphrase_for_encrypt,
)


def test_rfc8439_official_vector() -> None:
    """RFC 8439 Section 2.8.2 官方 AEAD 测试向量。"""
    key = bytes.fromhex(
        "808182838485868788898a8b8c8d8e8f909192939495969798999a9b9c9d9e9f"
    )
    nonce = bytes.fromhex("070000004041424344454647")
    aad = bytes.fromhex("50515253c0c1c2c3c4c5c6c7")
    pt = (
        b"Ladies and Gentlemen of the class of '99: "
        b"If I could offer you only one tip for the future, sunscreen would be it."
    )
    expected_ct = bytes.fromhex(
        "d31a8d34648e60db7b86afbc53ef7ec2"
        "a4aded51296e08fea9e2b5a736ee62d6"
        "3dbea45e8ca9671282fafb69da92728b"
        "1a71de0a9e060b2905d6a5b67ecd3b36"
        "92ddbd7f2d778b8c9803aee328091b58"
        "fab324e4fad675945585808b4831d7bc"
        "3ff4def08e4b7a9de576d26586cec64b"
        "6116"
    )
    expected_tag = bytes.fromhex("1ae10b594f09e26a7e902ecbd0600691")

    ct, tag = chacha20_poly1305_encrypt(key, nonce, pt, aad)
    assert ct == expected_ct
    assert tag == expected_tag
    recovered = chacha20_poly1305_decrypt(key, nonce, ct, tag, aad)
    assert recovered == pt
    print("[PASS] 1. RFC 8439 ChaCha20-Poly1305 官方测试向量 100% 匹配")


def test_rfc7748_x25519_official_vector() -> None:
    """RFC 7748 Section 6.1 官方 X25519 测试向量。"""
    alice_sk = bytes.fromhex("77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a")
    alice_pk_exp = bytes.fromhex("8520f0098930a754748b7ddcb43ef75a0dbf3a0d26381af4eba4a98eaa9b4e6a")
    bob_sk = bytes.fromhex("5dab087e624a8a4b79e17f8b83800ee66f3bb1292618b6fd1c2f8b27ff88e0eb")
    bob_pk_exp = bytes.fromhex("de9edb7d7b7dc1b4d35b61c2ece435373f8343c85b78674dadfc7e146f882b4f")
    shared_exp = bytes.fromhex("4a5d9d5ba4ce2de1728e3bf480350f25e07e21c947d19e3376f09b3c1e161742")

    basepoint = bytes([9]) + b"\x00" * 31
    assert x25519(alice_sk, basepoint) == alice_pk_exp
    assert x25519(bob_sk, basepoint) == bob_pk_exp
    assert x25519_dh(alice_sk, bob_pk_exp) == shared_exp
    assert x25519_dh(bob_sk, alice_pk_exp) == shared_exp

    try:
        x25519_dh(alice_sk, b"\x00" * 32)
        raise AssertionError("应拒绝全零低阶点")
    except ValueError:
        pass
    print("[PASS] 2. RFC 7748 X25519 官方测试向量 100% 匹配")


def test_bazi_solar_terms_and_boundaries() -> None:
    b1 = calc_bazi(parse_beijing_time_str("2000-01-01 12:00"))
    assert b1.year.text == "己卯" and b1.month.text == "丙子" and b1.day.text == "戊午" and b1.hour.text == "戊午"

    before_lc = calc_bazi(parse_beijing_time_str("2026-02-03 22:00"))
    after_lc = calc_bazi(parse_beijing_time_str("2026-02-04 12:00"))
    assert before_lc.year.text == "乙巳"
    assert after_lc.year.text == "丙午" and after_lc.month.text == "庚寅"

    t_a = calc_bazi(parse_beijing_time_str("2026-12-19 13:05"))
    t_b = calc_bazi(parse_beijing_time_str("2026-12-19 14:55"))
    t_c = calc_bazi(parse_beijing_time_str("2026-12-19 15:05"))
    assert t_a.compact == t_b.compact
    assert t_a.compact != t_c.compact
    print(f"[PASS] 3. 离线节气八字边界校验通过（示例：{t_a.text}）")


def test_lexicon_and_fuzzy_ascii_packing() -> None:
    lex_path = save_lexicon()
    assert lex_path.exists()

    full_100 = "Meet@Dock#7 at 21:30! Bring_Key(v2.5) & $99.50; Pass=[AbC!~`^%*-+/?<>] | OK."
    full_100 = (full_100 + "0123456789abcdefghijklmnopqrstuvwxyz")[:100]
    assert len(full_100) == 100
    long_lengths = set()
    for _ in range(12):
        p = pack_ascii_message(full_100)
        assert 89 <= len(p) <= 89 + MAX_FUZZY_PAD_BYTES
        long_lengths.add(len(p))
        assert unpack_ascii_message(p) == full_100
    assert len(long_lengths) >= 2, "长档应具备随机长度抖动"

    short_msg = "Hi, Bob! 09:00."
    short_lengths = set()
    for _ in range(12):
        p = pack_ascii_message(short_msg)
        assert 43 <= len(p) <= 43 + MAX_FUZZY_PAD_BYTES
        short_lengths.add(len(p))
        assert unpack_ascii_message(p) == short_msg
    assert len(short_lengths) >= 2, "短档应具备随机长度抖动"

    for bad in ("你好世界", "a" * 101, ""):
        try:
            pack_ascii_message(bad)
            raise AssertionError(f"应当拒绝非法明文: {bad!r}")
        except ValueError:
            pass
    print("[PASS] 4. 八宫 4096 词海与随机长度模糊填充校验通过")


def test_passphrase_floor_and_hanzi_pk() -> None:
    for weak in ("123456", "password12", "张三", "aaaaaaaaaaaa", "abc123"):
        res = evaluate_passphrase_strength(weak)
        assert res["meets_floor"] is False, f"弱口令应被拦截: {weak} -> {res}"
        try:
            validate_passphrase_for_encrypt(weak)
            raise AssertionError(f"应当拒绝弱口令: {weak}")
        except ValueError:
            pass

    a_name, a_bits = generate_high_entropy_ascii_name()
    z_name, z_bits = generate_high_entropy_chinese_name()
    assert a_bits >= 130.0 and z_bits >= 140.0
    assert evaluate_passphrase_strength(a_name)["meets_floor"] is True
    assert evaluate_passphrase_strength(z_name)["meets_floor"] is True

    pk = bytes(range(1, 33))
    hanzi_pk = encode_public_key_hanzi(pk)
    assert hanzi_pk.startswith("玄印·")
    assert decode_public_key_hanzi(hanzi_pk) == pk
    assert decode_public_key_hanzi(hanzi_pk.replace("·", "")) == pk

    try:
        decode_public_key_hanzi("艮山·甲子·丙寅·戊辰·庚午·壬申")
        raise AssertionError("应拒绝旧版 v1.0 12 字道号")
    except ValueError:
        pass
    print(f"[PASS] 5. 口令熵底线拦截与 30 字纯汉字 X25519 印信编解码通过（{hanzi_pk[:14]}...）")


def test_end_to_end_v2_uniform_and_pfs() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        alice = DunyanEngine(
            burn_db_path=tmp / "alice_burn.sqlite3",
            identity_path=tmp / "alice_id.json",
            scrypt_n=2**12,
        )
        bob = DunyanEngine(
            burn_db_path=tmp / "bob_burn.sqlite3",
            identity_path=tmp / "bob_id.json",
            scrypt_n=2**12,
        )
        eve = DunyanEngine(
            burn_db_path=tmp / "eve_burn.sqlite3",
            identity_path=tmp / "eve_id.json",
            scrypt_n=2**12,
        )

        msg_100 = (
            "Operation Dunyan: Meet at Pier 9, 23:15 UTC+8. Code=K9#xQ!2026_v2. "
            "Do NOT reply on SMS. Confirm OK!!"
        )
        assert len(msg_100) == 100
        secret_name, _ = generate_high_entropy_chinese_name()
        sent_time = "2026-12-19 21:18"

        # 1) 统计 20 次加密，验证八宫严格均匀分布（主宫“事业”绝不再是 ~37.5%）
        agg_dist = {p: 0 for p in PALACE_NAMES}
        anchor_counts = set()
        sample_res = None
        for idx in range(20):
            res = alice.guan_ji_encrypt(
                english_plaintext=msg_100,
                entry="事业",
                name_secret=secret_name,
                target_device_code=bob.local_device_code,
                beijing_time=sent_time,
            )
            assert res.self_check_passed is True
            assert 130 <= res.anchor_count <= 144
            anchor_counts.add(res.anchor_count)
            for p, c in res.palace_distribution.items():
                agg_dist[p] += c
            if idx == 0:
                sample_res = res

        assert sample_res is not None
        assert len(anchor_counts) >= 2, "同明文多次加密锚点词数应有模糊抖动"
        total_hops = sum(agg_dist.values())
        entry_ratio = agg_dist["事业"] / total_hops
        assert 0.08 <= entry_ratio <= 0.18, (
            f"八宫应呈均匀分布(~12.5%)，当前主宫占比异常: {entry_ratio:.3f} ({agg_dist})"
        )
        for p, c in agg_dist.items():
            ratio = c / total_hops
            assert 0.08 <= ratio <= 0.18, f"宫殿 {p} 占比失衡: {ratio:.3f}"

        # 2) 错时辰 / 错入口 / 错暗号均不可解
        for label, kw in [
            ("错时辰", dict(entry="事业", name_secret=secret_name, sent_beijing_time="2026-12-19 23:18")),
            ("错入口", dict(entry="财运", name_secret=secret_name, sent_beijing_time=sent_time)),
            ("错姓名暗号", dict(entry="事业", name_secret=secret_name + "!", sent_beijing_time=sent_time)),
        ]:
            try:
                bob.du_ren_decrypt(sample_res.fortune_text, **kw)
                raise AssertionError(f"安全校验失效：{label} 居然解开了！")
            except ValueError:
                pass

        # 3) 第三台设备（即使知道全部口令、八字、入口与 Bob 公钥）无 Bob 私钥绝对解不开
        try:
            eve.du_ren_decrypt(
                sample_res.fortune_text,
                entry="事业",
                name_secret=secret_name,
                sent_beijing_time=sent_time,
            )
            raise AssertionError("第三台设备居然解开了发给 Bob 公钥的密文！")
        except ValueError:
            pass

        # 4) Bob 正确解密，100% 原样还原 100 个英文字符
        dec = bob.du_ren_decrypt(
            fortune_text=sample_res.fortune_text,
            entry="事业",
            name_secret=secret_name,
            sent_beijing_time="2026-12-19 21:00",
        )
        assert dec.english_plaintext == msg_100

        # 5) 阅后即焚二次拦截（即便改动标点与空格）
        tampered = sample_res.fortune_text.replace("、", "，").replace("\n", " ")
        for attempt_text in (sample_res.fortune_text, tampered):
            try:
                bob.du_ren_decrypt(
                    fortune_text=attempt_text,
                    entry="事业",
                    name_secret=secret_name,
                    sent_beijing_time=sent_time,
                )
                raise AssertionError("阅后即焚失效：同一密文被第二次读取！")
            except BurnedMessageError:
                pass

        # 6) Bob 轮换印信后（销毁旧私钥），轮换前截获的旧密文永久不可解（前向保密）
        pre_rotate_msg = alice.guan_ji_encrypt(
            english_plaintext="Before key rotation secret #2026",
            entry="运程",
            name_secret=secret_name,
            target_device_code=bob.local_device_code,
            beijing_time=sent_time,
        )
        old_code = bob.local_device_code
        new_code = bob.rotate_local_identity()
        assert new_code != old_code
        try:
            bob.du_ren_decrypt(
                fortune_text=pre_rotate_msg.fortune_text,
                entry="运程",
                name_secret=secret_name,
                sent_beijing_time=sent_time,
            )
            raise AssertionError("轮换印信后旧私钥应已销毁，历史密文不应还能解开！")
        except ValueError:
            pass

        print("[PASS] 6. 端到端 v2.0 均匀跳频 / X25519 跨设备隔离 / 轮换前向保密 / 阅后即焚全部通过！")
        print(f"       八宫累计均匀分布 (N={total_hops}): {agg_dist}")


def test_local_llm_helpers_and_discovery() -> None:
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from dunyan_core.llm_weaver import (
        LLMConfig,
        _resolve_openai_url,
        _strip_markers,
        discover_llm_models,
    )

    # 1. <think>...</think> 思考段剥离测试
    raw_think = "<think>我先检查这些二字词：勋峻、朋契...</think>此造观之，《勋峻》之象已显，复得《朋契》相辅。"
    assert _strip_markers(raw_think) == "此造观之，勋峻之象已显，复得朋契相辅。"
    unclosed = "此造观之，《勋峻》已显。<think>未闭合尾注"
    assert _strip_markers(unclosed) == "此造观之，勋峻已显。"

    # 2. 本机 URL 智能补全 /v1 测试
    assert _resolve_openai_url("http://127.0.0.1:11434") == "http://127.0.0.1:11434/v1/chat/completions"
    assert _resolve_openai_url("http://127.0.0.1:1234/") == "http://127.0.0.1:1234/v1/chat/completions"
    assert _resolve_openai_url("http://127.0.0.1:11434/v1") == "http://127.0.0.1:11434/v1/chat/completions"
    assert _resolve_openai_url("http://127.0.0.1:11434/api/chat") == "http://127.0.0.1:11434/api/chat"
    assert _resolve_openai_url("https://api.deepseek.com") == "https://api.deepseek.com/chat/completions"

    # 3. 本地 Mock 服务测试 OpenAI /v1/models 与 Ollama /api/tags 探测
    class _MockHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self):
            if self.path == "/v1/models":
                body = json.dumps({"data": [{"id": "qwen2.5:7b"}, {"id": "deepseek-r1:8b"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/api/tags":
                body = json.dumps({"models": [{"name": "llama3.1:8b"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_error(404)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _MockHandler)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        ok, models, msg = discover_llm_models(
            LLMConfig(mode="llm", protocol="openai", base_url=f"http://127.0.0.1:{port}")
        )
        assert ok is True and models == ["qwen2.5:7b", "deepseek-r1:8b"], (ok, models, msg)

        ok2, models2, _ = discover_llm_models(
            LLMConfig(mode="llm", protocol="openai", base_url=f"http://127.0.0.1:{port}/nonexistent")
        )
        assert ok2 is True and models2 == ["llama3.1:8b"], (ok2, models2)
    finally:
        srv.shutdown()
        srv.server_close()

    print("[PASS] 7. 本地模型 <think> 剥离、URL 自动补 /v1 与模型探测全部通过！")


def test_chinese_and_mixed_packing_and_shichen() -> None:
    from datetime import datetime
    from dunyan_core.bazi import BEIJING_TZ, shichen_remaining_minutes
    from dunyan_core.cipher_primitives import pack_message, unpack_message

    # 1. 纯中文、中英混排、可压缩重复中文、纯 ASCII 向后兼容
    for sample in (
        "今晚八点老地方见。",
        "Meet at 20:00，带好U盘和钥匙！",
        "一二三四五六七八九十一二三四五六七八九十",
        "遁言遁言遁言遁言遁言遁言遁言遁言遁言遁言遁言遁言遁言遁言遁言遁言",
        "Backward-compatible ASCII v2.0 message #2026!",
    ):
        packed = pack_message(sample)
        assert unpack_message(packed) == sample, f"往返失败: {sample!r}"

    # 2. 严格拦截 Emoji、不可见控制字符与超容量不可压缩中文
    incompressible_long = "".join(chr(0x4E00 + i * 7) for i in range(40))
    for bad in ("你好😀", "Test🔥", "中文\u200d测试", "换行\n不允许", incompressible_long):
        try:
            pack_message(bad)
            raise AssertionError(f"非法明文应被拒绝: {bad!r}")
        except ValueError:
            pass

    # 3. 端到端中文密文加解密往返
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        eng = DunyanEngine(
            burn_db_path=tdp / "zh_burn.sqlite3",
            identity_path=tdp / "zh_id.json",
            scrypt_n=2**12,
        )
        secret, _ = generate_high_entropy_chinese_name()
        msg = "明早九点城南茶馆见面，暗号不变。"
        enc = eng.guan_ji_encrypt(msg, "亲友", secret, eng.local_device_code, "2026-12-25 22:05")
        dec = eng.du_ren_decrypt(enc.fortune_text, "亲友", secret, "2026-12-25 22:30", enforce_burn=True)
        assert dec.english_plaintext == msg

    # 4. 时辰剩余分钟数边界校验
    assert shichen_remaining_minutes(datetime(2026, 12, 25, 12, 55, tzinfo=BEIJING_TZ)) == 5
    assert shichen_remaining_minutes(datetime(2026, 12, 25, 13, 5, tzinfo=BEIJING_TZ)) == 115
    assert shichen_remaining_minutes(datetime(2026, 12, 25, 22, 59, tzinfo=BEIJING_TZ)) == 1
    print("[PASS] 8. 中文/中英混排 UTF-8+zlib（禁 Emoji）与时辰边界校验通过！")


def test_p1_styles_zero_collision_grace_and_secret_seal() -> None:
    import json
    import time

    from dunyan_core.device import seal_local_secret, unseal_local_secret
    from dunyan_core.ganzhi_vault import GanzhiBaguaVault
    from dunyan_core.engine import (
        OFFLINE_STYLES,
        _EPISTLE_OPENERS,
        _HEADER_SETS,
        _ORACLE_HEADERS,
        _SENTENCE_TEMPLATES,
        _TAIL_TEMPLATES,
        format_anchors_with_style,
    )

    # 1. CI 0 冲突门禁：所有模板静态汉字片段与 4096 词海内部/边界零冲突
    vault = GanzhiBaguaVault()
    all_words = set(vault.word_to_palace.keys())
    all_frags = (
        [h for hs in _HEADER_SETS for h in hs]
        + list(_EPISTLE_OPENERS)
        + list(_ORACLE_HEADERS)
        + list(_TAIL_TEMPLATES)
        + [p for tpl in _SENTENCE_TEMPLATES for p in tpl.replace("{a}", "|").replace("{b}", "|").replace("{c}", "|").replace("{d}", "|").split("|")]
    )
    for frag in all_frags:
        buf = ""
        for ch in frag:
            if "\u4e00" <= ch <= "\u9fff":
                buf += ch
            else:
                for i in range(len(buf) - 1):
                    assert buf[i : i + 2] not in all_words, f"模板冲突: {frag} -> {buf[i:i+2]}"
                buf = ""
        for i in range(len(buf) - 1):
            assert buf[i : i + 2] not in all_words, f"模板冲突: {frag} -> {buf[i:i+2]}"

    # 2. 三套排版样式往返 100% 保持锚点词序列与顺序不变
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        eng = DunyanEngine(
            burn_db_path=tdp / "p1_burn.sqlite3",
            identity_path=tdp / "p1_id.json",
            scrypt_n=2**12,
        )
        secret, _ = generate_high_entropy_ascii_name()
        msg = "Style switch & grace rotation check #2026"
        t_str = "2026-12-25 22:20"
        enc = eng.guan_ji_encrypt(msg, "事业", secret, eng.local_device_code, t_str)
        orig_anchors = vault.extract_anchors_from_text(enc.fortune_text)

        for st in OFFLINE_STYLES:
            reformatted = eng.reformat_fortune_text(enc.fortune_text, style=st)
            assert vault.extract_anchors_from_text(reformatted) == orig_anchors, f"样式 {st} 破坏了锚点词"

        # 3. 印信轮换宽限期（24h 可解旧密文，过期后自动清除）
        eng.rotate_local_identity(grace_hours=24)
        dec_grace = eng.du_ren_decrypt(
            format_anchors_with_style(orig_anchors, "oracle"),
            "事业",
            secret,
            t_str,
            enforce_burn=False,
        )
        assert dec_grace.english_plaintext == msg

        # 强制将宽限期改为已过期，验证自动清除并拒绝旧密文
        id_path = tdp / "p1_id.json"
        id_data = json.loads(id_path.read_text(encoding="utf-8"))
        id_data["grace"]["expires_at"] = int(time.time()) - 5
        id_path.write_text(json.dumps(id_data), encoding="utf-8")
        try:
            eng.du_ren_decrypt(enc.fortune_text, "事业", secret, t_str, enforce_burn=False)
            raise AssertionError("过期过渡槽应已清除并拒绝解密")
        except ValueError:
            pass
        assert "grace" not in json.loads(id_path.read_text(encoding="utf-8"))

    # 4. 本地配置敏感字段硬件 AEAD 封存与旧明文兼容
    sample_key = "sk-test-hardware-sealed-2026"
    sealed = seal_local_secret(sample_key)
    assert sealed.startswith("ENC_V1:") and sample_key not in sealed
    assert unseal_local_secret(sealed) == sample_key
    assert unseal_local_secret("legacy-plain-key") == "legacy-plain-key"
    assert unseal_local_secret("") == ""
    print("[PASS] 9. P1 三套古风排版 0 冲突门禁、轮换宽限期与硬件 AEAD 封存全部通过！")


def test_local_llm_proxy_bypass_400_fallback_and_budget():
    import io
    import json
    import urllib.error
    import urllib.request
    from unittest import mock

    from dunyan_core import llm_weaver

    # 1) 验证本机回环地址绕过系统代理（使用 ProxyHandler({})）
    seen_proxy = []
    class _FakeResp:
        def __init__(self, body: str):
            self._body = body.encode("utf-8")
        def read(self):
            return self._body
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    class _FakeOpener:
        def open(self, req, timeout=None):
            seen_proxy.append((req.full_url, timeout))
            return _FakeResp(json.dumps({"choices": [{"message": {"content": "连通"}}]}))

    def _fake_build_opener(handler):
        assert isinstance(handler, urllib.request.ProxyHandler)
        assert handler.proxies == {}, f"Expected empty proxy map, got {handler.proxies}"
        return _FakeOpener()

    cfg = llm_weaver.LLMConfig(
        mode="llm", protocol="openai", base_url="http://127.0.0.1:11434/v1", model="qwen2.5:7b"
    )
    with mock.patch("urllib.request.build_opener", side_effect=_fake_build_opener):
        ok, msg = llm_weaver.test_llm_connection(cfg)
    assert ok and "连通" in msg, f"Expected success, got {(ok, msg)}"
    assert seen_proxy and seen_proxy[0][0].startswith("http://127.0.0.1:11434/")

    # 2) 验证本地 OpenAI payload 包含 think=False/max_tokens，且遇到 HTTP 400 自动回退最小 payload
    payloads = []
    class _RetryOpener:
        def open(self, req, timeout=None):
            data = json.loads(req.data.decode("utf-8"))
            payloads.append(data)
            if len(payloads) == 1:
                raise urllib.error.HTTPError(
                    req.full_url, 400, "Bad Request", {}, io.BytesIO(b"unknown field think")
                )
            return _FakeResp(json.dumps({"choices": [{"message": {"content": "ok"}}]}))

    with mock.patch("urllib.request.build_opener", return_value=_RetryOpener()):
        reply = llm_weaver._http_call(cfg, [{"role": "user", "content": "hi"}], timeout_override=10.0)
    assert reply == "ok"
    assert payloads[0].get("think") is False and payloads[0].get("reasoning_effort") == "none"
    assert payloads[0].get("max_tokens") == 2048
    assert "think" not in payloads[1] and "reasoning_effort" not in payloads[1]

    # 3) 验证空正文但含 reasoning 的思考模型返回精准中文提示
    class _ThinkingOnlyOpener:
        def open(self, req, timeout=None):
            return _FakeResp(
                json.dumps({"choices": [{"message": {"content": "", "reasoning": "long thought"}}]})
            )

    try:
        with mock.patch("urllib.request.build_opener", return_value=_ThinkingOnlyOpener()):
            llm_weaver._http_call(cfg, [{"role": "user", "content": "hi"}], timeout_override=10.0)
        raise AssertionError("Expected RuntimeError for thinking-only empty content")
    except RuntimeError as exc:
        assert "内部思考" in str(exc), f"Unexpected error: {exc}"

    # 4) 验证本地锚点锁定槽位润色：自动剔除撞词、100% 保留锚点顺序
    diag = {}
    sample_anchors = ["柄然", "政骋", "谋固", "货敛", "朋散", "儒精", "疆然", "疆振"]
    def _fake_extract(txt: str):
        return [w for w in sample_anchors if w in txt]

    def _fake_slot_http(c, msgs, temperature=0.35, timeout_override=None):
        return (
            "段首：命局，时序，观象，总诀\n"
            "起句：观此命格之象，细察其气机，柄然撞词，再推其脉络\n"
            "衔接：气象交融，自有其韵，再逢，终归\n"
            "收束：循势而行守正以待机，凡此种种宜静观其变，谨言慎行蓄力待时，守正持中终成栋梁"
        )

    weaver = llm_weaver.make_smart_llm_weaver(
        cfg,
        extract_fn=_fake_extract,
        diagnostics_out=diag,
        total_budget_sec=20.0,
    )
    with mock.patch.object(llm_weaver, "_http_call", side_effect=_fake_slot_http):
        out = weaver(sample_anchors, "事业", "甲子年")
    assert out and _fake_extract(out) == sample_anchors
    assert "观此命格之象" in out and "气象交融" in out
    assert diag.get("status") == "ok_slot_pack"
    print("[PASS] 10. 本地 LLM 绕过代理、400 回退、空正文诊断与锚点锁定槽位润色全部通过！")


if __name__ == "__main__":
    test_rfc8439_official_vector()
    test_rfc7748_x25519_official_vector()
    test_bazi_solar_terms_and_boundaries()
    test_lexicon_and_fuzzy_ascii_packing()
    test_passphrase_floor_and_hanzi_pk()
    test_end_to_end_v2_uniform_and_pfs()
    test_local_llm_helpers_and_discovery()
    test_chinese_and_mixed_packing_and_shichen()
    test_p1_styles_zero_collision_grace_and_secret_seal()
    test_local_llm_proxy_bypass_400_fallback_and_budget()
    print("\nALL TESTS PASSED (100% OK)")
