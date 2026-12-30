"""
遁言（Dunyan）v2.0 统一核心调度引擎（观己 / 读人）：
- 观己 (guan_ji_encrypt)：
  1. 强制校验口令熵底线，拦截极弱暗号
  2. 离线读取北京时间（或指定北京时间）并转四柱八字
  3. 经 X25519 混合密钥 + 干支八宫均匀跳频密码库加密为跨八宫锚点词序列
  4. 调用外部 LLM 编织回调（若配置）或离线古风模板兜底，生成纯汉字命理范文
  5. 强制执行本地 100% 试解/对齐自检（Self-Check），确保无损才输出
- 读人 (du_ren_decrypt)：
  1. 全程离线零 LLM 调用，从纯汉字命理范文中提取锚点词
  2. 检查单机阅后即焚黑名单，已读直接拦截
  3. 结合本机硬件封存的 X25519 私钥、输入北京时间、所选入口与姓名暗号进行均匀跳频逆向解密
  4. 解密成功后立刻锁死指纹（阅后即焚），100% 原样返回原始英文字符（绝不解读）
"""

from __future__ import annotations

import hmac
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional

from .bazi import Bazi, calc_bazi, get_current_beijing_time, parse_beijing_time_str
from .burn_store import BurnedMessageError, LocalBurnStore
from .device import LocalIdentityStore, decode_public_key_hanzi, get_hardware_salt
from .ganzhi_vault import GanzhiBaguaVault
from .lexicon_builder import PALACE_NAMES
from .name_generator import validate_passphrase_for_encrypt

# LLM 编织器签名：(anchors, entry_name, bazi_text) -> 纯汉字批命文本
LLMWeaverFn = Callable[[List[str], str, str], str]


@dataclass(frozen=True)
class EncryptResult:
    fortune_text: str            # 输出的纯汉字命理范文
    beijing_time_str: str        # 发送时北京时间（供发送方知晓同一时辰规则）
    bazi_text: str               # 对应四柱八字
    entry_name: str              # 所选入口名
    anchor_count: int            # 锚点词数量（短档 89~104，长档 130~144）
    palace_distribution: Dict[str, int]  # 八宫均匀交叉路由命中统计
    self_check_passed: bool      # 本地 100% 无损自检结果


@dataclass(frozen=True)
class DecryptResult:
    english_plaintext: str       # 100% 原样还原的英文字符
    bazi_text: str               # 推算出的四柱八字
    entry_name: str              # 所选入口名
    burned_fingerprint: str      # 已永久锁死的阅后即焚指纹


# 纯离线古风批命多套散文句式（经数学级边界校验与 4096 词海 0 冲突，支持完全无大模型独立运行）
_HEADER_SETS = (
    ("【总论】", "【运势】", "【详批】", "【寄语】"),
    ("【初断】", "【流年】", "【细推】", "【规诫】"),
    ("【命局】", "【时序】", "【观象】", "【总诀】"),
)
_SENTENCE_TEMPLATES = (
    "观此造之象，{a}与{b}共映，又见{c}、{d}之势。",
    "细察其局，{a}居前而{b}在后，兼逢{c}，亦主{d}。",
    "再推其理，{a}既显，则{b}渐起，其间{c}与{d}互为表里。",
    "然则流转之际，{a}之机可期，{b}之象亦明，更得{c}、{d}同辅。",
    "由是观之，{a}不失其度，{b}自有其序，复见{c}，终归{d}。",
    "若逢此时，{a}可守，{b}可进，纵有{c}之变，亦得{d}以承。",
)
_TAIL_TEMPLATES = (
    "凡此种种，宜静观其变，切莫急躁冒进。",
    "大抵顺势而行，守正持中，久则自见分晓。",
    "若能谨言慎行，蓄力待时，日后自当渐佳。",
    "切忌贪功近利，稳步推进，方为长久之道。",
)


OFFLINE_STYLES = ("classic", "epistle", "oracle")
_EPISTLE_OPENERS = ("近来观象，", "细推时序，", "复察其局，", "总而言之，")
_ORACLE_HEADERS = ("其一：", "其二：", "其三：", "其四：")


def format_anchors_with_style(anchors: List[str], style: str = "classic") -> str:
    """
    按指定古风排版样式编织锚点词（不动锚点词主干与顺序，零外部依赖）：
    - classic（典藏四段体）：标准【总论】【运势】【详批】【寄语】四段
    - epistle（尺牍札记体）：无方括号标题，短句换行如古人书信札记
    - oracle（签文断语体）：其一/其二/其三/其四分条眉批，逐句缩进排布
    """
    import secrets

    chosen = style if style in OFFLINE_STYLES else "classic"
    headers = _HEADER_SETS[secrets.randbelow(len(_HEADER_SETS))]
    n = len(anchors)
    chunk_size = (n + 3) // 4
    paragraphs: List[str] = []

    for sec_idx in range(4):
        part = anchors[sec_idx * chunk_size : (sec_idx + 1) * chunk_size]
        if not part:
            continue
        sentences: List[str] = []
        i = 0
        while i < len(part):
            group = part[i : i + 4]
            if len(group) == 4:
                tpl = _SENTENCE_TEMPLATES[secrets.randbelow(len(_SENTENCE_TEMPLATES))]
                sentences.append(tpl.format(a=group[0], b=group[1], c=group[2], d=group[3]))
            elif len(group) == 3:
                sentences.append(f"又见{group[0]}、{group[1]}同随，亦主{group[2]}。")
            elif len(group) == 2:
                sentences.append(f"兼见{group[0]}与{group[1]}之象。")
            else:
                sentences.append(f"更得{group[0]}以助。")
            i += 4
        tail = _TAIL_TEMPLATES[(sec_idx + secrets.randbelow(len(_TAIL_TEMPLATES))) % len(_TAIL_TEMPLATES)]

        if chosen == "epistle":
            paragraphs.append(_EPISTLE_OPENERS[sec_idx] + "\n" + "\n".join(sentences) + "\n" + tail)
        elif chosen == "oracle":
            indented = ["  " + s for s in sentences] + ["  " + tail]
            paragraphs.append(_ORACLE_HEADERS[sec_idx] + "\n" + "\n".join(indented))
        else:
            paragraphs.append(headers[sec_idx] + "".join(sentences) + tail)

    return "\n\n".join(paragraphs) if chosen in ("epistle", "oracle") else "\n".join(paragraphs)


def default_offline_weaver(
    anchors: List[str], entry_name: str, bazi_text: str, style: str = "classic"
) -> str:
    """纯本地离线古风批命编织器（零大模型依赖）。"""
    return format_anchors_with_style(anchors, style=style)


def _default_data_dir() -> Path:
    import os
    import platform

    env_dir = os.environ.get("DUNYAN_DATA_DIR", "").strip()
    if env_dir:
        p = Path(env_dir).expanduser()
        p.mkdir(parents=True, exist_ok=True)
        return p
    root = Path(__file__).resolve().parent.parent
    if os.access(root, os.W_OK):
        return root
    sys_name = platform.system()
    if sys_name == "Darwin":
        p = Path.home() / "Library" / "Application Support" / "Dunyan"
    elif sys_name == "Windows":
        p = Path(os.environ.get("APPDATA", str(Path.home()))) / "Dunyan"
    else:
        p = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))) / "dunyan"
    p.mkdir(parents=True, exist_ok=True)
    return p


class DunyanEngine:
    def __init__(
        self,
        burn_db_path: Path | None = None,
        identity_path: Path | None = None,
        scrypt_n: int = 2**16,
    ) -> None:
        self.vault = GanzhiBaguaVault()
        self.scrypt_n = scrypt_n
        data_dir = _default_data_dir()
        if identity_path is None:
            identity_path = data_dir / ".dunyan_identity.json"
        self.identity_store = LocalIdentityStore(identity_path)
        self._identity_lock = threading.RLock()
        self._private_key, self.local_public_key, self.local_device_code = (
            self.identity_store.load_or_create()
        )
        if burn_db_path is None:
            burn_db_path = data_dir / ".dunyan_burned.sqlite3"
        self.burn_store = LocalBurnStore(burn_db_path, get_hardware_salt())

    def rotate_local_identity(self, grace_hours: int = 0) -> str:
        """生成全新 X25519 本机印信；默认 grace_hours=0 立即永久销毁旧私钥。"""
        with self._identity_lock:
            sk, pk, code = self.identity_store.rotate(grace_hours=grace_hours)
            self._private_key = sk
            self.local_public_key = pk
            self.local_device_code = code
            return code

    def reformat_fortune_text(self, fortune_text: str, style: str = "classic") -> str:
        """保持密文锚点词序列 100% 不变的前提下，零开销切换排版样式或重抽措辞。"""
        anchors = self.vault.extract_anchors_from_text(fortune_text)
        if not (89 <= len(anchors) <= 150):
            raise ValueError(f"无法重排：仅提取到 {len(anchors)} 个有效锚点词（期望 89~144 词）")
        formatted = format_anchors_with_style(anchors, style=style)
        if self.vault.extract_anchors_from_text(formatted) != anchors:
            raise RuntimeError("重排自检失败：模板边界意外撞词，已中止输出")
        return formatted

    @staticmethod
    def resolve_entry_id(entry: int | str) -> int:
        if isinstance(entry, int):
            if 0 <= entry < 8:
                return entry
            raise ValueError(f"非法入口编号: {entry}")
        if entry in PALACE_NAMES:
            return PALACE_NAMES.index(entry)
        raise ValueError(f"未知入口名称: {entry}，可选：{', '.join(PALACE_NAMES)}")

    def guan_ji_encrypt(
        self,
        english_plaintext: str,
        entry: int | str,
        name_secret: str,
        target_device_code: Optional[str] = None,
        beijing_time: Optional[datetime | str] = None,
        llm_weaver: Optional[LLMWeaverFn] = None,
        max_llm_retries: int = 2,
        enforce_strength: bool = True,
    ) -> EncryptResult:
        """
        【观己】v2.0 加密入口：
        - enforce_strength：默认强制校验口令熵底线
        - target_device_code：接收方 30 字 X25519 纯汉字印信（传 None 则绑定本机公钥用于自测）
        """
        if enforce_strength:
            validate_passphrase_for_encrypt(name_secret)

        entry_id = self.resolve_entry_id(entry)
        entry_name = PALACE_NAMES[entry_id]

        if beijing_time is None:
            bj_dt = get_current_beijing_time()
        elif isinstance(beijing_time, str):
            bj_dt = parse_beijing_time_str(beijing_time)
        else:
            bj_dt = beijing_time

        bazi: Bazi = calc_bazi(bj_dt)
        with self._identity_lock:
            snap_sk = self._private_key
            snap_pk = self.local_public_key
        target_public_key = (
            decode_public_key_hanzi(target_device_code)
            if target_device_code and target_device_code.strip()
            else snap_pk
        )

        anchors, hops = self.vault.encrypt_to_anchors(
            english_plaintext=english_plaintext,
            bazi=bazi,
            entry_id=entry_id,
            name_secret=name_secret,
            target_public_key=target_public_key,
            scrypt_n=self.scrypt_n,
        )

        dist: Dict[str, int] = {name: 0 for name in PALACE_NAMES}
        for p_idx in hops:
            dist[PALACE_NAMES[p_idx]] += 1

        fortune_text: Optional[str] = None
        if llm_weaver is not None:
            for _ in range(max_llm_retries):
                candidate = llm_weaver(anchors, entry_name, bazi.text)
                if self._self_check(
                    candidate,
                    anchors,
                    english_plaintext,
                    bazi,
                    entry_id,
                    name_secret,
                    target_public_key,
                ):
                    fortune_text = candidate
                    break

        if fortune_text is None:
            candidate = default_offline_weaver(anchors, entry_name, bazi.text)
            if not self._self_check(
                candidate,
                anchors,
                english_plaintext,
                bazi,
                entry_id,
                name_secret,
                target_public_key,
            ):
                raise RuntimeError("内部兜底编织器自检失败，请检查词海与连接词冲突")
            fortune_text = candidate

        return EncryptResult(
            fortune_text=fortune_text,
            beijing_time_str=bazi.beijing_time.strftime("%Y-%m-%d %H:%M"),
            bazi_text=bazi.text,
            entry_name=entry_name,
            anchor_count=len(anchors),
            palace_distribution=dist,
            self_check_passed=True,
        )

    def _self_check(
        self,
        fortune_text: str,
        expected_anchors: List[str],
        expected_plaintext: str,
        bazi: Bazi,
        entry_id: int,
        name_secret: str,
        target_public_key: bytes,
    ) -> bool:
        """
        发送前强制本地无损自检：
        - 无论加密目标是谁，严格核验全文提取出的锚点词序列与原始加密序列 100% 一致
        - 若加密目标为本机公钥，额外执行一次完整 X25519 + AEAD 往返试解
        """
        try:
            extracted = self.vault.extract_anchors_from_text(fortune_text)
            if extracted != expected_anchors:
                return False
            with self._identity_lock:
                snap_sk = self._private_key
                snap_pk = self.local_public_key
            if hmac.compare_digest(target_public_key, snap_pk):
                recovered = self.vault.decrypt_from_anchors(
                    anchors=extracted,
                    bazi=bazi,
                    entry_id=entry_id,
                    name_secret=name_secret,
                    receiver_private_key=snap_sk,
                    receiver_public_key=snap_pk,
                    scrypt_n=self.scrypt_n,
                )
                return recovered == expected_plaintext
            return True
        except Exception:
            return False

    def du_ren_decrypt(
        self,
        fortune_text: str,
        entry: int | str,
        name_secret: str,
        sent_beijing_time: datetime | str,
        enforce_burn: bool = True,
    ) -> DecryptResult:
        """
        【读人】v2.0 解密入口（纯本地离线，零 LLM 调用）：
        - 自动使用本机硬件封存的 X25519 私钥进行协商解密
        - 自动执行阅后即焚拦截与锁死
        - 100% 原样返回原始英文字符
        """
        entry_id = self.resolve_entry_id(entry)
        entry_name = PALACE_NAMES[entry_id]

        bj_dt = (
            parse_beijing_time_str(sent_beijing_time)
            if isinstance(sent_beijing_time, str)
            else sent_beijing_time
        )
        bazi = calc_bazi(bj_dt)

        anchors = self.vault.extract_anchors_from_text(fortune_text)
        if enforce_burn and self.burn_store.is_burned(anchors):
            raise BurnedMessageError("此卦天机已泄，同一密文不可复测")

        with self._identity_lock:
            snap_sk = self._private_key
            snap_pk = self.local_public_key
        try:
            recovered = self.vault.decrypt_from_anchors(
                anchors=anchors,
                bazi=bazi,
                entry_id=entry_id,
                name_secret=name_secret,
                receiver_private_key=snap_sk,
                receiver_public_key=snap_pk,
                scrypt_n=self.scrypt_n,
            )
        except ValueError as primary_err:
            grace = self.identity_store.load_grace_keypair()
            if grace is None:
                raise
            try:
                recovered = self.vault.decrypt_from_anchors(
                    anchors=anchors,
                    bazi=bazi,
                    entry_id=entry_id,
                    name_secret=name_secret,
                    receiver_private_key=grace[0],
                    receiver_public_key=grace[1],
                    scrypt_n=self.scrypt_n,
                )
            except Exception:
                raise primary_err

        fp = (
            self.burn_store.claim_once(anchors)
            if enforce_burn
            else self.burn_store.compute_anchor_fingerprint(anchors)
        )

        return DecryptResult(
            english_plaintext=recovered,
            bazi_text=bazi.text,
            entry_name=entry_name,
            burned_fingerprint=fp,
        )
