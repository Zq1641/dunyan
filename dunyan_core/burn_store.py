"""
遁言（Dunyan）单机阅后即焚指纹黑名单：
- 以提取出的“锚点词序列”计算 SHA-256 指纹（即使对方修改标点或增删连接虚词也无法绕过）
- 指纹与本机硬件盐值做 HMAC 绑定后持久化至本地 SQLite 数据库（权限 0600）
- 内置线程锁防止并发重放竞态，同一加密信息在本机严格仅限阅读一次
"""

from __future__ import annotations

import hashlib
import hmac
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Iterable


class BurnedMessageError(Exception):
    """此卦天机已泄，不可复测（阅后即焚拦截异常）。"""


class LocalBurnStore:
    def __init__(self, db_path: Path, device_salt: bytes) -> None:
        self.db_path = db_path
        self._device_salt = device_salt
        self._lock = threading.Lock()
        self._init_db()

    def _init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            with sqlite3.connect(self.db_path, timeout=10.0) as conn:
                try:
                    conn.execute("PRAGMA journal_mode=WAL")
                    conn.execute("PRAGMA synchronous=FULL")
                except sqlite3.OperationalError:
                    pass
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS burned_hexagrams (
                        fingerprint TEXT PRIMARY KEY,
                        burned_at   INTEGER NOT NULL
                    )
                    """
                )
                conn.commit()
            try:
                os.chmod(self.db_path, 0o600)
            except OSError:
                pass

    def compute_anchor_fingerprint(self, anchors: Iterable[str]) -> str:
        joined = "|".join(anchors).encode("utf-8")
        return hmac.new(self._device_salt, b"DUNYAN_BURN_V1|" + joined, hashlib.sha256).hexdigest()

    def is_burned(self, anchors: Iterable[str]) -> bool:
        fp = self.compute_anchor_fingerprint(anchors)
        with self._lock:
            with sqlite3.connect(self.db_path, timeout=10.0) as conn:
                row = conn.execute(
                    "SELECT 1 FROM burned_hexagrams WHERE fingerprint = ?", (fp,)
                ).fetchone()
                return row is not None

    def mark_burned(self, anchors: Iterable[str]) -> str:
        fp = self.compute_anchor_fingerprint(anchors)
        with self._lock:
            with sqlite3.connect(self.db_path, timeout=10.0) as conn:
                conn.execute(
                    "INSERT OR IGNORE INTO burned_hexagrams (fingerprint, burned_at) VALUES (?, ?)",
                    (fp, int(time.time())),
                )
                conn.commit()
        return fp

    def claim_once(self, anchors: Iterable[str]) -> str:
        """原子级抢占并锁死指纹：若已存在则立即抛出 BurnedMessageError（彻底消除并发竞态）。"""
        fp = self.compute_anchor_fingerprint(anchors)
        with self._lock:
            with sqlite3.connect(self.db_path, timeout=10.0) as conn:
                cur = conn.execute(
                    "INSERT OR IGNORE INTO burned_hexagrams (fingerprint, burned_at) VALUES (?, ?)",
                    (fp, int(time.time())),
                )
                conn.commit()
                if cur.rowcount == 0:
                    raise BurnedMessageError("此卦天机已泄，同一密文不可复测")
        return fp
