"""
遁言（Dunyan）v2.0 干支八宫动态密码库核心引擎（Ganzhi-Bagua Hybrid X25519 Vault）：
1. 静态基底：十天干[10]、十二地支[12]、六十甲子[60]、八宫入口[8] 独立 256-bit 密码常量矩阵
2. 天干五行生克路由 + 地支刑冲合害扰动 -> S_bazi, S_entry
3. 双层混合密钥体系：
   - 外层上下文密钥 K_ctx：Scrypt(N=2^16, 64MB) 绑定 姓名暗号 + 四柱八字 + 八宫入口 + 接收方 X25519 公钥
   - 内层前向保密密钥 ss：发送方每条消息现场生成一次性 X25519 临时密钥对 (esk_A, epk_A)，计算 ECDH(esk_A, pk_B)
   - epk_A 与包长均经 K_hdr 流密码掩码混淆后藏入锚点词流，外人无法识别公钥特征
4. 八宫严格均匀跳频（每宫严格 12.5% 均等概率，彻底消灭词频侧信道，同时保留八宫入口作为隐藏随机因子）
5. 双档位 + 0~16 字节随机长度模糊抖动（短档 89~104 词，长档 130~144 词）
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from typing import Dict, List, Tuple

from .bazi import Bazi, GAN_WUXING
from .cipher_primitives import (
    ChaCha20StreamRNG,
    chacha20_poly1305_decrypt,
    chacha20_poly1305_encrypt,
    derive_master_key_scrypt,
    hkdf_sha256,
    pack_ascii_message,
    unpack_ascii_message,
    x25519_dh,
    x25519_generate_keypair,
)
from .lexicon_builder import PALACE_NAMES, load_lexicon


# ============================================================
# 1. 干支八宫静态高熵矩阵（v2.0 域分离确定性展开）
# ============================================================

_VAULT_MASTER_DOMAIN = b"DUNYAN_GANZHI_BAGUA_VAULT_V2::QI_MEN_DUN_YAN_2026"


def _expand_constant(tag: str, index: int) -> bytes:
    return hmac.new(
        _VAULT_MASTER_DOMAIN,
        f"{tag}::{index:03d}".encode("utf-8"),
        hashlib.sha256,
    ).digest()


TIAN_GAN_VAULT: Tuple[bytes, ...] = tuple(_expand_constant("TIANGAN", i) for i in range(10))
DI_ZHI_VAULT: Tuple[bytes, ...] = tuple(_expand_constant("DIZHI", i) for i in range(12))
JIA_ZI_VAULT: Tuple[bytes, ...] = tuple(_expand_constant("JIAZI", i) for i in range(60))
ENTRY_PALACE_VAULT: Tuple[bytes, ...] = tuple(_expand_constant("PALACE", i) for i in range(8))

# 地支六冲集合（子午、丑未、寅申、卯酉、辰戌、巳亥）
_ZHI_LIUCHONG = {(0, 6), (1, 7), (2, 8), (3, 9), (4, 10), (5, 11)}
# 地支六合集合（子丑、寅亥、卯戌、辰酉、巳申、午未）
_ZHI_LIUHE = {(0, 1), (2, 11), (3, 10), (4, 9), (5, 8), (6, 7)}
# 地支三合局（申子辰水、亥卯未木、寅午戌火、巳酉丑金）
_ZHI_SANHE_GROUPS = ({8, 0, 4}, {11, 3, 7}, {2, 6, 10}, {5, 9, 1})


@dataclass(frozen=True)
class DerivedContextKeys:
    k_ctx: bytes       # 32 bytes: 外层 Scrypt 主上下文密钥
    k_route: bytes     # 32 bytes: 八宫均匀跳频路由基础流
    k_perm: bytes      # 32 bytes: 八宫词表动态洗牌基础流
    k_hdr: bytes       # 32 bytes: 临时公钥与包长掩码密钥
    master_salt: bytes # 32 bytes: 干支八宫与接收方公钥主盐


def compute_bazi_wuxing_seed(bazi: Bazi) -> bytes:
    """天干五行生克折叠路由 -> 四柱时间种子 S_bazi。"""
    gans = bazi.gan_tuple
    jiazis = bazi.jiazi_tuple

    acc = hmac.new(TIAN_GAN_VAULT[gans[0]], JIA_ZI_VAULT[jiazis[0]], hashlib.sha256).digest()
    for idx in range(1, 4):
        prev_wx = GAN_WUXING[gans[idx - 1]]
        curr_wx = GAN_WUXING[gans[idx]]
        rel = (curr_wx - prev_wx) % 5
        pillar_mix = hmac.new(
            TIAN_GAN_VAULT[gans[idx]],
            JIA_ZI_VAULT[jiazis[idx]] + bytes([rel, idx]),
            hashlib.sha256,
        ).digest()
        if rel in (1, 4):
            acc = hmac.new(acc, pillar_mix + b"SHENG", hashlib.sha256).digest()
        elif rel in (2, 3):
            acc = hmac.new(pillar_mix, acc + b"KE", hashlib.sha256).digest()
        else:
            acc = hashlib.sha256(acc + pillar_mix + b"BIHE").digest()
    return acc


def compute_dizhi_entry_salt(bazi: Bazi, entry_id: int) -> bytes:
    """地支刑冲合害扰动矩阵 + 所选八宫入口常量 -> S_entry。"""
    if entry_id < 0 or entry_id >= 8:
        raise ValueError(f"非法八宫入口编号: {entry_id}")

    zhis = bazi.zhi_tuple
    clash_bits = 0
    harmony_bits = 0
    bit_pos = 0
    for i in range(4):
        for j in range(i + 1, 4):
            pair = (min(zhis[i], zhis[j]), max(zhis[i], zhis[j]))
            if pair in _ZHI_LIUCHONG:
                clash_bits |= 1 << bit_pos
            if pair in _ZHI_LIUHE:
                harmony_bits |= 1 << bit_pos
            bit_pos += 1

    zhi_set = set(zhis)
    sanhe_mask = 0
    for idx, grp in enumerate(_ZHI_SANHE_GROUPS):
        if len(zhi_set & grp) >= 2:
            sanhe_mask |= 1 << idx

    branch_chain = b"".join(DI_ZHI_VAULT[z] for z in zhis)
    relation_tag = bytes([entry_id, clash_bits, harmony_bits, sanhe_mask])
    return hmac.new(
        ENTRY_PALACE_VAULT[entry_id],
        branch_chain + relation_tag,
        hashlib.sha256,
    ).digest()


def derive_context_keys(
    bazi: Bazi,
    entry_id: int,
    name_secret: str,
    target_public_key: bytes,
    scrypt_n: int = 2**16,
) -> DerivedContextKeys:
    """从 四柱八字 + 八宫入口 + 姓名暗号 + 接收方 X25519 公钥 派生外层上下文密钥。"""
    if not name_secret or not name_secret.strip():
        raise ValueError("姓名框（双方暗号）不能为空")
    if len(target_public_key) != 32:
        raise ValueError("接收方 X25519 公钥必须为 32 字节")

    s_bazi = compute_bazi_wuxing_seed(bazi)
    s_entry = compute_dizhi_entry_salt(bazi, entry_id)

    master_salt = hashlib.sha256(
        s_bazi + s_entry + target_public_key + _VAULT_MASTER_DOMAIN
    ).digest()

    k_ctx = derive_master_key_scrypt(
        password=name_secret,
        salt=master_salt,
        n=scrypt_n,
        r=8,
        p=1,
        dklen=32,
    )

    k_route = hkdf_sha256(k_ctx, master_salt, b"DUNYAN_K_ROUTE_V2", 32)
    k_perm = hkdf_sha256(k_ctx, master_salt, b"DUNYAN_K_PERM_V2", 32)
    k_hdr = hkdf_sha256(k_ctx, master_salt, b"DUNYAN_K_HDR_V2", 32)

    return DerivedContextKeys(
        k_ctx=k_ctx,
        k_route=k_route,
        k_perm=k_perm,
        k_hdr=k_hdr,
        master_salt=master_salt,
    )


# ============================================================
# 2. 八宫严格均匀跳频路由与 9-bit 词海编解码器
# ============================================================

def _bytes_to_9bit_chunks(data: bytes) -> List[int]:
    """将字节流切分为 9-bit 整数序列（每项 0..511），末尾不足 9 bit 低位补 0。"""
    chunks: List[int] = []
    acc = 0
    bits = 0
    for b in data:
        acc = (acc << 8) | b
        bits += 8
        while bits >= 9:
            bits -= 9
            chunks.append((acc >> bits) & 0x1FF)
    if bits > 0:
        chunks.append((acc << (9 - bits)) & 0x1FF)
    return chunks


def _9bit_chunks_to_bytes(chunks: List[int], expected_byte_len: int) -> bytes:
    """将 9-bit 整数序列无损还原为指定字节长度的原始字节流。"""
    out = bytearray()
    acc = 0
    bits = 0
    for val in chunks:
        acc = (acc << 9) | (val & 0x1FF)
        bits += 9
        while bits >= 8 and len(out) < expected_byte_len:
            bits -= 8
            out.append((acc >> bits) & 0xFF)
    if len(out) != expected_byte_len:
        raise ValueError(f"比特流还原长度异常: got={len(out)}, expected={expected_byte_len}")
    return bytes(out)


class GanzhiBaguaVault:
    """遁言 v2.0 核心密码库：X25519 混合加密 + 八宫严格均匀跳频隐写编解码。"""

    # 9 字节前缀（8B hdr_salt + 1B 掩码包长）= 72 bits = 精确 8 个 9-bit 锚点词
    PREFIX_BYTES = 9
    PREFIX_WORD_COUNT = 8
    # body_len = 32B(masked epk) + packed(43..59 / 89..105) + 16B(tag)
    SHORT_BODY_RANGE = range(91, 108)
    LONG_BODY_RANGE = range(137, 154)

    def __init__(self, lexicon: Dict[str, List[str]] | None = None) -> None:
        self.lexicon = lexicon if lexicon is not None else load_lexicon()
        self.word_to_palace: Dict[str, Tuple[int, int]] = {}
        self.palace_words: List[List[str]] = []
        for p_idx, pname in enumerate(PALACE_NAMES):
            wlist = self.lexicon[pname]
            if len(wlist) != 512:
                raise ValueError(f"词海 {pname} 长度非 512")
            self.palace_words.append(wlist)
            for w_idx, w in enumerate(wlist):
                if w in self.word_to_palace:
                    raise ValueError(f"词海存在跨宫重复词: {w}")
                self.word_to_palace[w] = (p_idx, w_idx)

    def _build_shuffled_tables(
        self,
        k_perm: bytes,
        nonce: bytes = b"PERM_8PAL_V2",
    ) -> Tuple[List[List[str]], List[Dict[str, int]]]:
        """利用洗牌密钥对八宫词海分别做 Fisher-Yates 动态洗牌。"""
        rng = ChaCha20StreamRNG(k_perm, nonce=nonce)
        enc_tables: List[List[str]] = []
        dec_tables: List[Dict[str, int]] = []
        for p_idx in range(8):
            perm = rng.shuffle_indices(512)
            base = self.palace_words[p_idx]
            shuffled = [base[i] for i in perm]
            enc_tables.append(shuffled)
            dec_tables.append({w: idx for idx, w in enumerate(shuffled)})
        return enc_tables, dec_tables

    def _generate_hop_sequence(
        self,
        k_route: bytes,
        length: int,
        nonce: bytes = b"HOP_8PAL_V20",
    ) -> List[int]:
        """
        八宫严格均匀跳频序列生成器（v2.0 去偏置）：
        - 彻底消除主宫 37.5% 统计偏置，每座宫殿命中概率严格均等为 12.5% (1/8)
        - 所选八宫入口仍作为高敏感随机因子锁死于 Scrypt 盐、AEAD AAD 与路由种子中
        """
        rng = ChaCha20StreamRNG(k_route, nonce=nonce)
        return [rng.randbelow(8) for _ in range(length)]

    def encrypt_to_anchors(
        self,
        english_plaintext: str,
        bazi: Bazi,
        entry_id: int,
        name_secret: str,
        target_public_key: bytes,
        scrypt_n: int = 2**16,
    ) -> Tuple[List[str], List[int]]:
        """
        观己 v2.0 核心加密：
        100 英文字符 -> 7-bit + 随机模糊填充 -> X25519 临时协商 + ChaCha20-Poly1305 -> 八宫均匀跳频锚点词
        """
        packed = pack_ascii_message(english_plaintext)
        ctx = derive_context_keys(bazi, entry_id, name_secret, target_public_key, scrypt_n)

        hdr_salt = secrets.token_bytes(8)
        esk_a, epk_a = x25519_generate_keypair()
        shared_secret = x25519_dh(esk_a, target_public_key)

        msg_salt = hashlib.sha256(
            ctx.master_salt + hdr_salt + epk_a + target_public_key
        ).digest()
        ikm = ctx.k_ctx + shared_secret
        k_enc = hkdf_sha256(ikm, msg_salt, b"DUNYAN_K_ENC_V2", 32)
        nonce = hkdf_sha256(ikm, msg_salt, b"DUNYAN_NONCE_V2", 12)

        body_len = 32 + len(packed) + 16
        aad = hashlib.sha256(
            b"DUNYAN_AAD_V2|"
            + bazi.compact.encode("utf-8")
            + bytes([entry_id])
            + target_public_key
            + epk_a
            + hdr_salt
            + bytes([body_len])
        ).digest()

        ciphertext, tag = chacha20_poly1305_encrypt(k_enc, nonce, packed, aad)

        len_mask = hmac.new(ctx.k_hdr, b"LEN|" + hdr_salt, hashlib.sha256).digest()[0]
        prefix_bytes = hdr_salt + bytes([body_len ^ len_mask])

        epk_mask = ChaCha20StreamRNG(ctx.k_hdr, nonce=b"EPK2" + hdr_salt).next_bytes(32)
        masked_epk = bytes(a ^ b for a, b in zip(epk_a, epk_mask))
        body_bytes = masked_epk + ciphertext + tag

        chunks_0 = _bytes_to_9bit_chunks(prefix_bytes)
        enc_tables_0, _ = self._build_shuffled_tables(ctx.k_perm)
        hops_0 = self._generate_hop_sequence(ctx.k_route, len(chunks_0))
        prefix_anchors = [enc_tables_0[hops_0[i]][chunks_0[i]] for i in range(len(chunks_0))]

        k_perm_msg = hkdf_sha256(ctx.k_perm, hdr_salt, b"DUNYAN_MSG_PERM_V2", 32)
        k_route_msg = hkdf_sha256(ctx.k_route, hdr_salt, b"DUNYAN_MSG_HOP_V2", 32)
        chunks_msg = _bytes_to_9bit_chunks(body_bytes)
        enc_tables_msg, _ = self._build_shuffled_tables(k_perm_msg)
        hops_msg = self._generate_hop_sequence(k_route_msg, len(chunks_msg))
        body_anchors = [enc_tables_msg[hops_msg[i]][chunks_msg[i]] for i in range(len(chunks_msg))]

        return prefix_anchors + body_anchors, hops_0 + hops_msg

    def extract_anchors_from_text(self, fortune_text: str) -> List[str]:
        """从纯汉字命理范文中 100% 确定性提取所有属于 4096 词海的二字锚点词。"""
        anchors: List[str] = []
        buf: List[str] = []

        def flush_buf() -> None:
            seg = "".join(buf)
            buf.clear()
            i = 0
            n = len(seg)
            while i + 1 < n:
                w = seg[i : i + 2]
                if w in self.word_to_palace:
                    anchors.append(w)
                    i += 2
                else:
                    i += 1

        for ch in fortune_text:
            if "\u4e00" <= ch <= "\u9fff":
                buf.append(ch)
            else:
                if buf:
                    flush_buf()
        if buf:
            flush_buf()
        return anchors

    def decrypt_from_anchors(
        self,
        anchors: List[str],
        bazi: Bazi,
        entry_id: int,
        name_secret: str,
        receiver_private_key: bytes,
        receiver_public_key: bytes,
        scrypt_n: int = 2**16,
    ) -> str:
        """
        读人 v2.0 核心解密：
        1. 校验锚点词数量落入合理模糊区间 (89..150)
        2. 复现外层上下文密钥，解开 8 词掩码前缀获取 hdr_salt 与 body_len
        3. 复现每条独立跳频路由与洗牌词表，还原掩码临时公钥与 AEAD 密文
        4. 执行本机 X25519 私钥协商 + Poly1305 认证解密，100% 原样还原英文字符
        """
        if not (89 <= len(anchors) <= 150):
            raise ValueError(
                f"锚点词数量异常（提取到 {len(anchors)} 词，v2.0 期望 89~144 词），密文可能不完整、被篡改或为旧版 v1.0 格式"
            )
        if len(receiver_private_key) != 32 or len(receiver_public_key) != 32:
            raise ValueError("本机 X25519 密钥对长度异常")

        ctx = derive_context_keys(bazi, entry_id, name_secret, receiver_public_key, scrypt_n)
        _, dec_tables_0 = self._build_shuffled_tables(ctx.k_perm)
        hops_0 = self._generate_hop_sequence(ctx.k_route, self.PREFIX_WORD_COUNT)

        chunks_0: List[int] = []
        for idx in range(self.PREFIX_WORD_COUNT):
            val = dec_tables_0[hops_0[idx]].get(anchors[idx])
            if val is None:
                raise ValueError("八宫路由校验失败：八字时间、所选入口、姓名暗号或本机命盘印信不匹配")
            chunks_0.append(val)

        prefix_bytes = _9bit_chunks_to_bytes(chunks_0, self.PREFIX_BYTES)
        hdr_salt = prefix_bytes[:8]
        len_mask = hmac.new(ctx.k_hdr, b"LEN|" + hdr_salt, hashlib.sha256).digest()[0]
        body_len = prefix_bytes[8] ^ len_mask

        if body_len not in self.SHORT_BODY_RANGE and body_len not in self.LONG_BODY_RANGE:
            raise ValueError("认证校验失败：密钥、八字、入口或命盘印信不匹配")

        body_anchors = anchors[self.PREFIX_WORD_COUNT :]
        if (body_len * 8 + 8) // 9 != len(body_anchors):
            raise ValueError("密文体长度校验不匹配，密文可能被截断或参数有误")

        k_perm_msg = hkdf_sha256(ctx.k_perm, hdr_salt, b"DUNYAN_MSG_PERM_V2", 32)
        k_route_msg = hkdf_sha256(ctx.k_route, hdr_salt, b"DUNYAN_MSG_HOP_V2", 32)
        _, dec_tables_msg = self._build_shuffled_tables(k_perm_msg)
        hops_msg = self._generate_hop_sequence(k_route_msg, len(body_anchors))

        chunks_msg: List[int] = []
        for idx, word in enumerate(body_anchors):
            val = dec_tables_msg[hops_msg[idx]].get(word)
            if val is None:
                raise ValueError("八宫路由校验失败：八字时间、所选入口、姓名暗号或本机命盘印信不匹配")
            chunks_msg.append(val)

        body_bytes = _9bit_chunks_to_bytes(chunks_msg, body_len)
        masked_epk = body_bytes[:32]
        ciphertext = body_bytes[32:-16]
        tag = body_bytes[-16:]

        epk_mask = ChaCha20StreamRNG(ctx.k_hdr, nonce=b"EPK2" + hdr_salt).next_bytes(32)
        epk_a = bytes(a ^ b for a, b in zip(masked_epk, epk_mask))

        shared_secret = x25519_dh(receiver_private_key, epk_a)
        msg_salt = hashlib.sha256(
            ctx.master_salt + hdr_salt + epk_a + receiver_public_key
        ).digest()
        ikm = ctx.k_ctx + shared_secret
        k_enc = hkdf_sha256(ikm, msg_salt, b"DUNYAN_K_ENC_V2", 32)
        nonce = hkdf_sha256(ikm, msg_salt, b"DUNYAN_NONCE_V2", 12)
        aad = hashlib.sha256(
            b"DUNYAN_AAD_V2|"
            + bazi.compact.encode("utf-8")
            + bytes([entry_id])
            + receiver_public_key
            + epk_a
            + hdr_salt
            + bytes([body_len])
        ).digest()

        packed = chacha20_poly1305_decrypt(k_enc, nonce, ciphertext, tag, aad)
        return unpack_ascii_message(packed)
