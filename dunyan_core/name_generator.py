"""
遁言（Dunyan）高熵名讳生成器（基于操作系统 CSPRNG `secrets`）：
- ascii 模式：21 位字母 + 数字 + 安全符号组合（字符集 82，熵值 ≈ 133.5 bit）
- zh 模式：12 位纯规范汉字组合（GB2312 一级常用字 3755 字池，熵值 ≈ 142.5 bit）
全程零落盘、零日志、无偏采样，满足抗全球算力与 AI 字典攻击的最高规格。
"""

from __future__ import annotations

import math
import secrets
import string
from functools import lru_cache
from typing import Tuple

_UPPER = string.ascii_uppercase
_LOWER = string.ascii_lowercase
_DIGITS = string.digits
# 避开易在聊天软件转义或截断的引号、反斜杠与空格，保留 20 个高辨识度安全符号
_SYMBOLS = "!@#$%^&*-_=+?:;~()[]"
_ASCII_POOL = _UPPER + _LOWER + _DIGITS + _SYMBOLS  # 26 + 26 + 10 + 20 = 82


@lru_cache(maxsize=1)
def _load_gb2312_level1_hanzi() -> Tuple[str, ...]:
    """加载 GB2312 一级常用规范汉字池（3755 字），确保跨系统字体清晰渲染。"""
    chars = []
    seen = set()
    for qu in range(16, 56):
        for wei in range(1, 95):
            try:
                ch = bytes([qu + 0xA0, wei + 0xA0]).decode("gb2312")
            except UnicodeDecodeError:
                continue
            if len(ch) == 1 and "\u4e00" <= ch <= "\u9fff" and ch not in seen:
                seen.add(ch)
                chars.append(ch)
    return tuple(chars)


def _csprng_shuffle(items: list[str]) -> None:
    """基于 secrets.randbelow 的无偏 Fisher-Yates 洗牌。"""
    for i in range(len(items) - 1, 0, -1):
        j = secrets.randbelow(i + 1)
        items[i], items[j] = items[j], items[i]


def generate_high_entropy_ascii_name(length: int = 21) -> Tuple[str, float]:
    """生成高熵字母/数字/符号组合名讳（默认 21 位，≈133.5 bit）。"""
    if length < 16:
        raise ValueError("高熵字符名讳长度不得低于 16 位")
    chars = [
        secrets.choice(_UPPER),
        secrets.choice(_LOWER),
        secrets.choice(_DIGITS),
        secrets.choice(_SYMBOLS),
    ]
    chars.extend(secrets.choice(_ASCII_POOL) for _ in range(length - 4))
    _csprng_shuffle(chars)
    entropy_bits = length * math.log2(len(_ASCII_POOL))
    return "".join(chars), round(entropy_bits, 1)


def generate_high_entropy_chinese_name(length: int = 12) -> Tuple[str, float]:
    """生成高熵纯汉字组合名讳（默认 12 字，从 3755 常用字中无偏采样，≈142.5 bit）。"""
    if length < 10:
        raise ValueError("高熵纯汉字名讳长度不得低于 10 字")
    pool = _load_gb2312_level1_hanzi()
    chars = [secrets.choice(pool) for _ in range(length)]
    entropy_bits = length * math.log2(len(pool))
    return "".join(chars), round(entropy_bits, 1)


# ============================================================
# 口令熵底线评估与弱口令拦截（封死人类弱口令短板）
# ============================================================

MIN_PASSPHRASE_ENTROPY_BITS = 52.0

_WEAK_BLOCKLIST = {
    "123456", "1234567", "12345678", "123456789", "1234567890", "00000000",
    "11111111", "66666666", "88888888", "password", "password123", "qwerty",
    "qwertyui", "qwerty123", "admin", "admin123", "administrator", "dunyan",
    "dunyan123", "test1234", "letmein", "welcome", "abc12345", "1q2w3e4r",
    "张三", "李四", "王五", "赵六", "测试", "密码", "暗号", "名讳", "遁言",
    "无名", "匿名", "求测", "测试暗号", "默认密码",
}


def _has_obvious_sequence(text: str) -> bool:
    """检测纯连续递增/递减字符序列或大面积重复字符。"""
    if len(text) < 4:
        return True
    s = text.lower()
    if len(set(s)) <= 2:
        return True
    run = 1
    for i in range(1, len(s)):
        diff = ord(s[i]) - ord(s[i - 1])
        if diff in (1, -1, 0):
            run += 1
            if run >= 5:
                return True
        else:
            run = 1
    return False


def evaluate_passphrase_strength(secret: str) -> dict:
    """
    评估姓名暗号的有效熵值与安全等级：
    - 强制识别常见弱口令、单调递增/重复序列、低字符集短串
    - 返回 entropy_bits / level / label / meets_floor / reason
    """
    raw = (secret or "").strip()
    if not raw:
        return {
            "entropy_bits": 0.0,
            "level": "weak",
            "label": "未填写",
            "meets_floor": False,
            "reason": "请填写高熵名讳暗号，建议使用「随机符」或「随机字」一键生成。",
        }

    lowered = raw.lower()
    if lowered in _WEAK_BLOCKLIST:
        return {
            "entropy_bits": 8.0,
            "level": "weak",
            "label": "过弱（黑名单）",
            "meets_floor": False,
            "reason": "检测到常见弱口令，请改用「随机符（133.5 bit）」或「随机字（142.5 bit）」。",
        }

    cjk_chars = [ch for ch in raw if "\u4e00" <= ch <= "\u9fff"]
    other_chars = [ch for ch in raw if not ("\u4e00" <= ch <= "\u9fff")]

    has_lower = any("a" <= ch <= "z" for ch in other_chars)
    has_upper = any("A" <= ch <= "Z" for ch in other_chars)
    has_digit = any("0" <= ch <= "9" for ch in other_chars)
    has_symbol = any(not ch.isalnum() for ch in other_chars)
    has_other_unicode = any(ord(ch) > 127 for ch in other_chars)
    class_count = sum((has_lower, has_upper, has_digit, has_symbol, bool(cjk_chars)))

    unique_count = len(set(raw))
    unique_cjk = len(set(cjk_chars))

    # 汉字部分按保守熵估：长且高去重（>=10字）按 11.87 bit/字，常规自拟词组按 8.5 bit/去重字折算
    if cjk_chars:
        ratio = unique_cjk / len(cjk_chars)
        per_hanzi = 11.87 if (len(cjk_chars) >= 10 and ratio >= 0.8) else 8.5
        cjk_eff = unique_cjk + 0.35 * (len(cjk_chars) - unique_cjk)
        cjk_bits = cjk_eff * per_hanzi
    else:
        cjk_bits = 0.0

    # 非汉字部分按活跃字符池估算，并对重复/连续序列打折
    if other_chars:
        pool_size = (
            (26 if has_lower else 0)
            + (26 if has_upper else 0)
            + (10 if has_digit else 0)
            + (22 if has_symbol else 0)
            + (64 if has_other_unicode else 0)
        )
        pool_size = max(pool_size, 10)
        uniq_other = len(set(other_chars))
        other_eff = uniq_other + 0.5 * (len(other_chars) - uniq_other)
        other_bits = other_eff * math.log2(pool_size)
        if _has_obvious_sequence("".join(other_chars)):
            other_bits *= 0.45
    else:
        other_bits = 0.0

    entropy_bits = round(cjk_bits + other_bits, 1)

    reasons: list[str] = []
    if cjk_chars:
        if len(raw) < 6 or unique_count < 5:
            reasons.append("含汉字暗号至少需 6 字且包含 5 个以上不重复字符")
    else:
        if len(raw) < 10:
            reasons.append("纯英文/数字暗号至少需 10 位")
        if unique_count < 6:
            reasons.append("不重复字符至少需 6 个")
        if class_count < 2 and len(raw) < 14:
            reasons.append("需混合大小写/数字/符号至少两类（或满 14 位以上）")
        if _has_obvious_sequence(raw):
            reasons.append("检测到连续递进或高重复弱模式")

    if entropy_bits < MIN_PASSPHRASE_ENTROPY_BITS and not reasons:
        reasons.append(f"当前估算强度约 {entropy_bits} bit，低于安全底线 {MIN_PASSPHRASE_ENTROPY_BITS:.0f} bit")

    meets_floor = (len(reasons) == 0) and (entropy_bits >= MIN_PASSPHRASE_ENTROPY_BITS)

    if not meets_floor:
        level, label = "weak", f"过弱（{entropy_bits} bit）"
    elif entropy_bits < 80.0:
        level, label = "medium", f"中等（{entropy_bits} bit）"
    elif entropy_bits < 120.0:
        level, label = "strong", f"较强（{entropy_bits} bit）"
    else:
        level, label = "extreme", f"极强（{entropy_bits} bit）"

    reason_text = (
        "；".join(reasons) + "，强烈建议点击「随机符」或「随机字」一键生成高熵名讳。"
        if reasons
        else "已达到安全熵值门槛"
    )
    return {
        "entropy_bits": entropy_bits,
        "level": level,
        "label": label,
        "meets_floor": meets_floor,
        "reason": reason_text,
    }


def validate_passphrase_for_encrypt(secret: str) -> dict:
    """观己加密前强制检验口令熵底线，不达标则抛出明确报错。"""
    res = evaluate_passphrase_strength(secret)
    if not res["meets_floor"]:
        raise ValueError(f"名讳暗号强度不足：{res['reason']}")
    return res
