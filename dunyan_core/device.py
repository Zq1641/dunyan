"""
遁言（Dunyan）v2.0 本机 X25519 身份印信与硬件封存密钥库：
- 本机首次启动自动生成 256-bit X25519 身份密钥对 (sk_B, pk_B)
- 私钥 sk_B 永不外发，经本机不可变硬件特征（IOPlatformUUID / MachineGuid / machine-id）
  派生的封存密钥通过 ChaCha20-Poly1305 AEAD 加密落盘（权限 0o600）
- 256-bit 公钥 + 24-bit SHA-256 校验和无损编码为 30 字纯汉字「命盘印信」：
  玄印·XXXX·XXXX·XXXX·XXXX·XXXX·XXXX·XXXX
- 支持随时「轮换本机印信」，立即销毁旧私钥实现前向保密
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import platform
import re
import subprocess
import time
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Optional, Tuple

from .cipher_primitives import (
    chacha20_poly1305_decrypt,
    chacha20_poly1305_encrypt,
    x25519_generate_keypair,
    x25519_public_key,
)
from .name_generator import _load_gb2312_level1_hanzi

_KEY_PREFIX = "玄印"
_EXCLUDED_HANZI = set("啊哦嗯嘛呢吧呀哎唉么的了是在有和")


@lru_cache(maxsize=1)
def _build_hanzi_1024() -> Tuple[Tuple[str, ...], dict[str, int]]:
    pool = [ch for ch in _load_gb2312_level1_hanzi() if ch not in _EXCLUDED_HANZI]
    selected: list[str] = []
    seen: set[str] = set()
    idx = 0
    step = 3
    while len(selected) < 1024:
        ch = pool[idx % len(pool)]
        if ch not in seen:
            seen.add(ch)
            selected.append(ch)
        idx += step
    table = tuple(selected)
    rev = {ch: i for i, ch in enumerate(table)}
    return table, rev


def _read_raw_hardware_id() -> str:
    sys_name = platform.system()
    if sys_name == "Darwin":
        try:
            out = subprocess.check_output(
                ["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=3,
            )
            m = re.search(r'"IOPlatformUUID"\s*=\s*"([^"]+)"', out)
            if m:
                return f"MAC:{m.group(1).strip()}"
        except Exception:
            pass
    elif sys_name == "Windows":
        try:
            out = subprocess.check_output(
                [
                    "reg",
                    "query",
                    r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Cryptography",
                    "/v",
                    "MachineGuid",
                ],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=3,
            )
            m = re.search(r"MachineGuid\s+REG_SZ\s+(\S+)", out)
            if m:
                return f"WIN:{m.group(1).strip()}"
        except Exception:
            pass
    else:
        for path in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    val = f.read().strip()
                    if val:
                        return f"LNX:{val}"
            except OSError:
                continue

    return f"FALLBACK:{uuid.getnode():012x}"


def get_hardware_salt() -> bytes:
    """获取本机 32 字节硬件绑定盐值（用于阅后即焚库 HMAC 与本地密文防迁移）。"""
    raw = _read_raw_hardware_id().encode("utf-8")
    return hashlib.sha256(b"DUNYAN_HW_SALT_V2|" + raw).digest()


def _get_identity_seal_key() -> bytes:
    raw = _read_raw_hardware_id().encode("utf-8")
    return hashlib.sha256(b"DUNYAN_IDENTITY_SEAL_V2|" + raw).digest()


def seal_local_secret(plaintext: str, aad: bytes = b"DUNYAN_CFG_SECRET_V3") -> str:
    """复用本机硬件特征派生密钥与 ChaCha20-Poly1305 AEAD 加密封存本地敏感配置字段。"""
    if not plaintext:
        return ""
    seal_key = _get_identity_seal_key()
    nonce = os.urandom(12)
    ct, tag = chacha20_poly1305_encrypt(seal_key, nonce, plaintext.encode("utf-8"), aad=aad)
    return "ENC_V1:" + base64.b64encode(nonce + tag + ct).decode("ascii")


def unseal_local_secret(blob: str, aad: bytes = b"DUNYAN_CFG_SECRET_V3") -> str:
    """解封本机硬件加密的敏感配置字段；若为旧版明文则原样透传兼容。"""
    if not blob:
        return ""
    if not blob.startswith("ENC_V1:"):
        return blob
    try:
        raw = base64.b64decode(blob[len("ENC_V1:") :].encode("ascii"))
        if len(raw) < 28:
            return ""
        nonce, tag, ct = raw[:12], raw[12:28], raw[28:]
        seal_key = _get_identity_seal_key()
        pt = chacha20_poly1305_decrypt(seal_key, nonce, ct, tag, aad=aad)
        return pt.decode("utf-8")
    except Exception:
        return ""


def _pk_checksum(public_key: bytes) -> bytes:
    return hashlib.sha256(b"DUNYAN_PK_CHK_V2|" + public_key).digest()[:3]


def encode_public_key_hanzi(public_key: bytes) -> str:
    """将 32 字节 X25519 公钥无损编码为 30 字纯汉字「命盘印信」（含 24-bit 校验和）。"""
    if len(public_key) != 32 or hmac.compare_digest(public_key, b"\x00" * 32):
        raise ValueError("无效的 32 字节 X25519 公钥")
    table, _ = _build_hanzi_1024()
    payload = public_key + _pk_checksum(public_key)  # 35 bytes = 280 bits
    val = int.from_bytes(payload, "big")
    chars = []
    for shift in range(270, -1, -10):
        chars.append(table[(val >> shift) & 0x3FF])
    groups = ["".join(chars[i : i + 4]) for i in range(0, 28, 4)]
    return f"{_KEY_PREFIX}·" + "·".join(groups)


def decode_public_key_hanzi(code: str) -> bytes:
    """
    解析并校验纯汉字「命盘印信」，返回 32 字节 X25519 公钥。
    兼容带点（·）、短横线（-）、空格或无分隔符写法，自动拦截旧版 v1.0 12 字道号与抄写笔误。
    """
    pure = re.sub(r"[\s·•.\-—_/、，,]+", "", (code or "").strip())
    if len(pure) == 12:
        raise ValueError(
            "检测到旧版 v1.0 12 字道号，v2.0 已升级为 30 字 X25519 纯汉字命盘印信（玄印·...），请向对方获取新版印信"
        )
    if len(pure) == 30:
        if not pure.startswith(_KEY_PREFIX):
            raise ValueError(f"命盘印信前缀无效（应以「{_KEY_PREFIX}」开头）")
        body = pure[2:]
    elif len(pure) == 28:
        body = pure
    else:
        raise ValueError("缘主印信长度无效（应为「玄印·...」共 30 个纯汉字）")

    _, rev = _build_hanzi_1024()
    val = 0
    for ch in body:
        idx = rev.get(ch)
        if idx is None:
            raise ValueError(f"命盘印信包含非编码池汉字：{ch}")
        val = (val << 10) | idx

    raw = val.to_bytes(35, "big")
    pk = raw[:32]
    chk = raw[32:35]
    if hmac.compare_digest(pk, b"\x00" * 32):
        raise ValueError("无效的全零公钥")
    if not hmac.compare_digest(chk, _pk_checksum(pk)):
        raise ValueError("缘主印信校验不符，请检查是否抄写有误")
    return pk


class LocalIdentityStore:
    """管理本机硬件封存的 X25519 身份密钥对（.dunyan_identity.json，权限 0600）。"""

    def __init__(self, identity_path: Path) -> None:
        self.identity_path = identity_path

    def load_or_create(self) -> Tuple[bytes, bytes, str]:
        if not self.identity_path.exists():
            return self.rotate()

        try:
            data = json.loads(self.identity_path.read_text(encoding="utf-8"))
            if int(data.get("version", 0)) != 2:
                raise ValueError("身份文件版本不匹配")
            pk = bytes.fromhex(data["public_key_hex"])
            nonce = bytes.fromhex(data["nonce_hex"])
            ct = bytes.fromhex(data["sealed_private_key_hex"])
            tag = bytes.fromhex(data["tag_hex"])
        except Exception as exc:
            raise RuntimeError(
                f"本机命盘印信文件损坏，请在设置中点击「轮换印信」重建：{exc}"
            ) from exc

        seal_key = _get_identity_seal_key()
        try:
            sk = chacha20_poly1305_decrypt(seal_key, nonce, ct, tag, aad=b"DUNYAN_SK_V2|" + pk)
            if not hmac.compare_digest(x25519_public_key(sk), pk):
                raise ValueError("公钥推导不一致")
        except Exception as exc:
            raise RuntimeError(
                "本机命盘私钥解封失败（可能来自其他设备或文件已损坏），请在设置中轮换或重新生成本机印信"
            ) from exc

        return sk, pk, encode_public_key_hanzi(pk)

    def load_grace_keypair(self) -> Optional[Tuple[bytes, bytes, int]]:
        """读取宽限期内的旧 X25519 密钥对；若已过期则自动从磁盘清除并返回 None。"""
        if not self.identity_path.exists():
            return None
        try:
            data = json.loads(self.identity_path.read_text(encoding="utf-8"))
        except Exception:
            return None
        grace = data.get("grace")
        if not isinstance(grace, dict):
            return None

        expires_at = int(grace.get("expires_at", 0))
        if int(time.time()) >= expires_at:
            data.pop("grace", None)
            try:
                tmp_path = self.identity_path.with_suffix(".tmp")
                tmp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                os.chmod(tmp_path, 0o600)
                os.replace(tmp_path, self.identity_path)
                os.chmod(self.identity_path, 0o600)
            except OSError:
                pass
            return None

        try:
            g_pk = bytes.fromhex(grace["public_key_hex"])
            g_nonce = bytes.fromhex(grace["nonce_hex"])
            g_ct = bytes.fromhex(grace["sealed_private_key_hex"])
            g_tag = bytes.fromhex(grace["tag_hex"])
            seal_key = _get_identity_seal_key()
            g_sk = chacha20_poly1305_decrypt(seal_key, g_nonce, g_ct, g_tag, aad=b"DUNYAN_SK_V2|" + g_pk)
            if not hmac.compare_digest(x25519_public_key(g_sk), g_pk):
                return None
            return g_sk, g_pk, expires_at
        except Exception:
            return None

    def rotate(self, grace_hours: int = 0) -> Tuple[bytes, bytes, str]:
        """
        生成全新 X25519 身份密钥对并使用本机硬件密钥封存落盘。
        - grace_hours == 0（默认）：立即永久销毁旧私钥（严格前向保密）
        - grace_hours > 0：将旧私钥暂存入过渡槽，到期后自动清除
        """
        prev_grace: Optional[dict] = None
        if grace_hours > 0 and self.identity_path.exists():
            try:
                old_data = json.loads(self.identity_path.read_text(encoding="utf-8"))
                if int(old_data.get("version", 0)) == 2 and old_data.get("sealed_private_key_hex"):
                    prev_grace = {
                        "public_key_hex": old_data["public_key_hex"],
                        "nonce_hex": old_data["nonce_hex"],
                        "sealed_private_key_hex": old_data["sealed_private_key_hex"],
                        "tag_hex": old_data["tag_hex"],
                        "expires_at": int(time.time()) + int(grace_hours) * 3600,
                    }
            except Exception:
                prev_grace = None

        sk, pk = x25519_generate_keypair()
        seal_key = _get_identity_seal_key()
        nonce = os.urandom(12)
        ct, tag = chacha20_poly1305_encrypt(seal_key, nonce, sk, aad=b"DUNYAN_SK_V2|" + pk)

        payload: dict = {
            "version": 2,
            "created_at": int(time.time()),
            "public_key_hex": pk.hex(),
            "nonce_hex": nonce.hex(),
            "sealed_private_key_hex": ct.hex(),
            "tag_hex": tag.hex(),
        }
        if prev_grace is not None:
            payload["grace"] = prev_grace

        self.identity_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.identity_path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp_path, 0o600)
        except OSError:
            pass
        os.replace(tmp_path, self.identity_path)
        try:
            os.chmod(self.identity_path, 0o600)
        except OSError:
            pass

        return sk, pk, encode_public_key_hanzi(pk)
