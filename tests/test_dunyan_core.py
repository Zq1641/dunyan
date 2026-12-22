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


if __name__ == "__main__":
    test_rfc8439_official_vector()
    test_rfc7748_x25519_official_vector()
    test_bazi_solar_terms_and_boundaries()
    test_lexicon_and_fuzzy_ascii_packing()
    test_passphrase_floor_and_hanzi_pk()
    test_end_to_end_v2_uniform_and_pfs()
    print("\nALL TESTS PASSED (100% OK)")
