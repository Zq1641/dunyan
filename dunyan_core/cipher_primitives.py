"""
遁言（Dunyan）标准密码学原语模块（零外部依赖，严格遵循 RFC 标准）：
- Scrypt 抗暴力破解密钥派生 (RFC 7914，调用 Python OpenSSL 标准库)
- HKDF-SHA256 密钥扩展 (RFC 5869)
- ChaCha20-Poly1305 AEAD 认证加密 (RFC 8439)
- X25519 椭圆曲线密钥协商 (RFC 7748，纯标准库实现)
- ChaCha20 CSPRNG 确定性密码学伪随机流（驱动八宫均匀跳频与词表动态洗牌）
- 7-bit 紧凑 ASCII 打包与双档位随机长度模糊填充
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import struct
from typing import Tuple


# ============================================================
# 1. HKDF-SHA256 (RFC 5869) & Scrypt KDF
# ============================================================

def hkdf_extract(salt: bytes, ikm: bytes) -> bytes:
    if not salt:
        salt = b"\x00" * 32
    return hmac.new(salt, ikm, hashlib.sha256).digest()


def hkdf_expand(prk: bytes, info: bytes, length: int) -> bytes:
    if length <= 0 or length > 255 * 32:
        raise ValueError("HKDF output length out of range")
    okm = bytearray()
    t = b""
    counter = 1
    while len(okm) < length:
        t = hmac.new(prk, t + info + bytes([counter]), hashlib.sha256).digest()
        okm.extend(t)
        counter += 1
    return bytes(okm[:length])


def hkdf_sha256(ikm: bytes, salt: bytes, info: bytes, length: int = 32) -> bytes:
    return hkdf_expand(hkdf_extract(salt, ikm), info, length)


def derive_master_key_scrypt(
    password: str,
    salt: bytes,
    n: int = 2**16,
    r: int = 8,
    p: int = 1,
    dklen: int = 32,
) -> bytes:
    """使用内存困难型 Scrypt 从姓名暗号与干支硬件复合盐派生主密钥。"""
    maxmem = max(128 * 1024 * 1024, n * r * 128 * 2)
    return hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        maxmem=maxmem,
        dklen=dklen,
    )


# ============================================================
# 2. ChaCha20 (RFC 8439 Section 2.3)
# ============================================================

def _rotl32(v: int, c: int) -> int:
    return ((v << c) & 0xFFFFFFFF) | (v >> (32 - c))


def _quarter_round(state: list[int], a: int, b: int, c: int, d: int) -> None:
    state[a] = (state[a] + state[b]) & 0xFFFFFFFF
    state[d] = _rotl32(state[d] ^ state[a], 16)
    state[c] = (state[c] + state[d]) & 0xFFFFFFFF
    state[b] = _rotl32(state[b] ^ state[c], 12)
    state[a] = (state[a] + state[b]) & 0xFFFFFFFF
    state[d] = _rotl32(state[d] ^ state[a], 8)
    state[c] = (state[c] + state[d]) & 0xFFFFFFFF
    state[b] = _rotl32(state[b] ^ state[c], 7)


def chacha20_block(key: bytes, counter: int, nonce: bytes) -> bytes:
    if len(key) != 32:
        raise ValueError("ChaCha20 key must be 32 bytes")
    if len(nonce) != 12:
        raise ValueError("ChaCha20 nonce must be 12 bytes")

    constants = (0x61707865, 0x3320646E, 0x79622D32, 0x6B206574)
    key_words = struct.unpack("<8I", key)
    nonce_words = struct.unpack("<3I", nonce)
    initial = list(constants) + list(key_words) + [counter & 0xFFFFFFFF] + list(nonce_words)
    working = initial.copy()

    for _ in range(10):
        # 列轮
        _quarter_round(working, 0, 4, 8, 12)
        _quarter_round(working, 1, 5, 9, 13)
        _quarter_round(working, 2, 6, 10, 14)
        _quarter_round(working, 3, 7, 11, 15)
        # 对角轮
        _quarter_round(working, 0, 5, 10, 15)
        _quarter_round(working, 1, 6, 11, 12)
        _quarter_round(working, 2, 7, 8, 13)
        _quarter_round(working, 3, 4, 9, 14)

    out = [(working[i] + initial[i]) & 0xFFFFFFFF for i in range(16)]
    return struct.pack("<16I", *out)


def chacha20_xor(key: bytes, counter: int, nonce: bytes, data: bytes) -> bytes:
    out = bytearray(len(data))
    block_count = (len(data) + 63) // 64
    for i in range(block_count):
        keystream = chacha20_block(key, counter + i, nonce)
        start = i * 64
        end = min(start + 64, len(data))
        for j in range(end - start):
            out[start + j] = data[start + j] ^ keystream[j]
    return bytes(out)


# ============================================================
# 3. Poly1305 MAC (RFC 8439 Section 2.5)
# ============================================================

_POLY1305_P = (1 << 130) - 5


def poly1305_mac(msg: bytes, one_time_key: bytes) -> bytes:
    if len(one_time_key) != 32:
        raise ValueError("Poly1305 key must be 32 bytes")

    r = int.from_bytes(one_time_key[:16], "little")
    # RFC 8439 clamp
    r &= 0x0FFFFFFC0FFFFFFC0FFFFFFC0FFFFFFF
    s = int.from_bytes(one_time_key[16:32], "little")

    acc = 0
    for i in range(0, len(msg), 16):
        chunk = msg[i : i + 16]
        n = int.from_bytes(chunk + b"\x01", "little")
        acc = ((acc + n) * r) % _POLY1305_P

    acc = (acc + s) & ((1 << 128) - 1)
    return acc.to_bytes(16, "little")


# ============================================================
# 4. ChaCha20-Poly1305 AEAD (RFC 8439 Section 2.8)
# ============================================================

def _pad16(data: bytes) -> bytes:
    rem = len(data) % 16
    return b"" if rem == 0 else b"\x00" * (16 - rem)


def chacha20_poly1305_encrypt(
    key: bytes,
    nonce: bytes,
    plaintext: bytes,
    aad: bytes = b"",
) -> Tuple[bytes, bytes]:
    otk = chacha20_block(key, 0, nonce)[:32]
    ciphertext = chacha20_xor(key, 1, nonce, plaintext)
    mac_data = (
        aad
        + _pad16(aad)
        + ciphertext
        + _pad16(ciphertext)
        + struct.pack("<QQ", len(aad), len(ciphertext))
    )
    tag = poly1305_mac(mac_data, otk)
    return ciphertext, tag


def chacha20_poly1305_decrypt(
    key: bytes,
    nonce: bytes,
    ciphertext: bytes,
    tag: bytes,
    aad: bytes = b"",
) -> bytes:
    if len(tag) != 16:
        raise ValueError("Invalid authentication tag length")
    otk = chacha20_block(key, 0, nonce)[:32]
    mac_data = (
        aad
        + _pad16(aad)
        + ciphertext
        + _pad16(ciphertext)
        + struct.pack("<QQ", len(aad), len(ciphertext))
    )
    expected_tag = poly1305_mac(mac_data, otk)
    if not hmac.compare_digest(expected_tag, tag):
        raise ValueError("认证校验失败：密钥、八字、入口或设备指纹不匹配，或密文已被篡改")
    return chacha20_xor(key, 1, nonce, ciphertext)


# ============================================================
# 5. ChaCha20 确定性伪随机流（驱动八宫跳频与动态洗牌）
# ============================================================

class ChaCha20StreamRNG:
    """确定性密码学伪随机流，用于八宫动态洗牌与跨宫跳频路由。"""

    def __init__(self, key: bytes, nonce: bytes = b"\x00" * 12) -> None:
        self._key = key
        self._nonce = nonce
        self._counter = 0
        self._buf = bytearray()

    def next_bytes(self, n: int) -> bytes:
        while len(self._buf) < n:
            self._buf.extend(chacha20_block(self._key, self._counter, self._nonce))
            self._counter += 1
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def next_u32(self) -> int:
        return struct.unpack("<I", self.next_bytes(4))[0]

    def randbelow(self, upper: int) -> int:
        """无偏拒绝采样，返回 [0, upper) 内的均匀随机整数。"""
        if upper <= 0:
            raise ValueError("upper must be positive")
        limit = (0x100000000 // upper) * upper
        while True:
            v = self.next_u32()
            if v < limit:
                return v % upper

    def shuffle_indices(self, n: int) -> list[int]:
        """Fisher-Yates 确定性洗牌。"""
        arr = list(range(n))
        for i in range(n - 1, 0, -1):
            j = self.randbelow(i + 1)
            arr[i], arr[j] = arr[j], arr[i]
        return arr


# ============================================================
# 6. X25519 椭圆曲线密钥协商 (RFC 7748，纯 Python 标准库)
# ============================================================

_X25519_P = (1 << 255) - 19
_X25519_A24 = 121665
X25519_BASEPOINT = bytes([9]) + b"\x00" * 31


def _clamp_x25519_scalar(scalar: bytes) -> int:
    k = bytearray(scalar)
    k[0] &= 248
    k[31] &= 127
    k[31] |= 64
    return int.from_bytes(k, "little")


def x25519(scalar: bytes, u_coord: bytes) -> bytes:
    """RFC 7748 Section 5 Montgomery 梯子标量乘法。"""
    if len(scalar) != 32:
        raise ValueError("X25519 私钥标量必须为 32 字节")
    if len(u_coord) != 32:
        raise ValueError("X25519 公钥坐标必须为 32 字节")

    k = _clamp_x25519_scalar(scalar)
    u_bytes = bytearray(u_coord)
    u_bytes[31] &= 127
    u = int.from_bytes(u_bytes, "little") % _X25519_P

    x_1 = u
    x_2 = 1
    z_2 = 0
    x_3 = u
    z_3 = 1
    swap = 0

    for t in range(254, -1, -1):
        k_t = (k >> t) & 1
        swap ^= k_t
        if swap:
            x_2, x_3 = x_3, x_2
            z_2, z_3 = z_3, z_2
        swap = k_t

        a = (x_2 + z_2) % _X25519_P
        aa = (a * a) % _X25519_P
        b = (x_2 - z_2) % _X25519_P
        bb = (b * b) % _X25519_P
        e = (aa - bb) % _X25519_P
        c = (x_3 + z_3) % _X25519_P
        d = (x_3 - z_3) % _X25519_P
        da = (d * a) % _X25519_P
        cb = (c * b) % _X25519_P
        x_3 = pow((da + cb) % _X25519_P, 2, _X25519_P)
        z_3 = (x_1 * pow((da - cb) % _X25519_P, 2, _X25519_P)) % _X25519_P
        x_2 = (aa * bb) % _X25519_P
        z_2 = (e * (aa + _X25519_A24 * e)) % _X25519_P

    if swap:
        x_2, x_3 = x_3, x_2
        z_2, z_3 = z_3, z_2

    res = (x_2 * pow(z_2, _X25519_P - 2, _X25519_P)) % _X25519_P
    return res.to_bytes(32, "little")


def x25519_public_key(private_key: bytes) -> bytes:
    """由 32 字节私钥派生对应的 32 字节 X25519 公钥。"""
    return x25519(private_key, X25519_BASEPOINT)


def x25519_generate_keypair() -> Tuple[bytes, bytes]:
    """生成一对 CSPRNG 随机 X25519 密钥对 (private_key, public_key)。"""
    sk = secrets.token_bytes(32)
    pk = x25519_public_key(sk)
    return sk, pk


def x25519_dh(private_key: bytes, peer_public_key: bytes) -> bytes:
    """计算 X25519 共享密钥，并校验非全零低阶异常点。"""
    shared = x25519(private_key, peer_public_key)
    if hmac.compare_digest(shared, b"\x00" * 32):
        raise ValueError("非法公钥或全零共享密钥")
    return shared


# ============================================================
# 7. 100 字符纯英文 ASCII 7-bit 紧凑打包（双档位 + 随机模糊填充）
# ============================================================

MAX_ASCII_CHARS = 100
_SHORT_BUCKET_CHARS = 48  # 短消息档位：≤48 字符
_LONG_BUCKET_CHARS = 100  # 长消息档位：49~100 字符
MAX_FUZZY_PAD_BYTES = 16


def pack_ascii_message(text: str) -> bytes:
    """
    严格校验并打包 ≤100 个可打印英文 ASCII 字符（0x20-0x7E）。
    采用 7-bit 紧凑打包 + 双档位随机填充 + 0~16 字节随机长度模糊抖动：
    - ≤48 字符：43 ~ 59 字节
    - 49~100 字符：89 ~ 105 字节
    """
    if not isinstance(text, str):
        raise ValueError("明文必须为字符串")
    if len(text) == 0:
        raise ValueError("明文不能为空")
    if len(text) > MAX_ASCII_CHARS:
        raise ValueError(f"明文超出限制：当前 {len(text)} 字符，最多允许 {MAX_ASCII_CHARS} 个英文字符")

    codes = []
    for ch in text:
        code = ord(ch)
        if code < 0x20 or code > 0x7E:
            raise ValueError(f"仅允许标准英文可见 ASCII 字符（含空格与英文标点），发现非法字符: {ch!r}")
        codes.append(code)

    bucket_chars = _SHORT_BUCKET_CHARS if len(codes) <= _SHORT_BUCKET_CHARS else _LONG_BUCKET_CHARS
    while len(codes) < bucket_chars:
        codes.append(secrets.randbelow(95) + 0x20)

    bit_acc = 0
    bit_len = 0
    packed = bytearray([len(text)])
    for code in codes:
        bit_acc = (bit_acc << 7) | (code & 0x7F)
        bit_len += 7
        while bit_len >= 8:
            bit_len -= 8
            packed.append((bit_acc >> bit_len) & 0xFF)
    if bit_len > 0:
        packed.append((bit_acc << (8 - bit_len)) & 0xFF)

    # 追加 0..16 字节密码学随机长度抖动，抹除固定 64/104 词指纹
    jitter_len = secrets.randbelow(MAX_FUZZY_PAD_BYTES + 1)
    if jitter_len > 0:
        packed.extend(secrets.token_bytes(jitter_len))

    return bytes(packed)


def unpack_ascii_message(packed: bytes) -> str:
    """将 7-bit 紧凑打包（含随机模糊尾部填充）的字节流 100% 逐字符无损还原为原始英文字符串。"""
    n = len(packed)
    if not ((43 <= n <= 43 + MAX_FUZZY_PAD_BYTES) or (89 <= n <= 89 + MAX_FUZZY_PAD_BYTES)):
        raise ValueError(f"非法打包长度: {n}")

    msg_len = packed[0]
    if msg_len == 0 or msg_len > MAX_ASCII_CHARS:
        raise ValueError(f"非法明文长度头: {msg_len}")
    if msg_len <= _SHORT_BUCKET_CHARS and not (43 <= n <= 43 + MAX_FUZZY_PAD_BYTES):
        raise ValueError("明文长度头与短档打包区间不符")
    if msg_len > _SHORT_BUCKET_CHARS and not (89 <= n <= 89 + MAX_FUZZY_PAD_BYTES):
        raise ValueError("明文长度头与长档打包区间不符")

    bit_acc = 0
    bit_len = 0
    chars: list[str] = []
    for byte in packed[1:]:
        bit_acc = (bit_acc << 8) | byte
        bit_len += 8
        while bit_len >= 7 and len(chars) < msg_len:
            bit_len -= 7
            code = (bit_acc >> bit_len) & 0x7F
            if code < 0x20 or code > 0x7E:
                raise ValueError("还原数据包含非法 ASCII 字节")
            chars.append(chr(code))

    if len(chars) != msg_len:
        raise ValueError("明文还原长度不匹配")
    return "".join(chars)
