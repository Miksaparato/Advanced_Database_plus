"""成员A · HBase 客户端抽象：生产用 happybase(Thrift)，测试用内存实现。

只暴露四个原语（scan / get / put / delete / delete_prefix），HbaseRepository
不关心底层是 Thrift 还是内存，便于无集群单测与压测。
"""
from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from typing import Any


class HBaseClient(ABC):
    @abstractmethod
    def scan(self, table: str, prefix: str = "") -> list[tuple[str, dict[str, str]]]:
        """扫描表，返回 (rowkey, {family:qualifier -> value}) 列表（rowkey 升序）。"""

    @abstractmethod
    def get(self, table: str, rowkey: str) -> dict[str, str] | None:
        """单行读取，返回 {family:qualifier -> value}；不存在返回 None。"""

    @abstractmethod
    def put(self, table: str, rowkey: str, cells: dict[str, Any]) -> None:
        """写入/合并一行（只更新传入的列，不覆盖其它列）。"""

    @abstractmethod
    def delete(self, table: str, rowkey: str) -> None: ...

    @abstractmethod
    def delete_prefix(self, table: str, prefix: str) -> None:
        """删除所有以 prefix 开头的行（用于人工改判后重建索引）。"""

    @abstractmethod
    def close(self) -> None: ...


class InMemoryClient(HBaseClient):
    """无集群的内存实现：单测 / 本地联调用。表 = dict[rowkey -> {fam:qual -> value}]。"""

    def __init__(self) -> None:
        self._tables: dict[str, dict[str, dict[str, str]]] = {}
        self._lock = threading.RLock()

    def scan(self, table: str, prefix: str = "") -> list[tuple[str, dict[str, str]]]:
        with self._lock:
            rows = []
            for rk in sorted(self._tables.get(table, {})):
                if prefix and not rk.startswith(prefix):
                    continue
                rows.append((rk, dict(self._tables[table][rk])))
            return rows

    def get(self, table: str, rowkey: str) -> dict[str, str] | None:
        with self._lock:
            row = self._tables.get(table, {}).get(rowkey)
            return dict(row) if row is not None else None

    def put(self, table: str, rowkey: str, cells: dict[str, Any]) -> None:
        with self._lock:
            row = self._tables.setdefault(table, {}).setdefault(rowkey, {})
            for k, v in cells.items():
                if v is not None:
                    row[str(k)] = str(v)

    def delete(self, table: str, rowkey: str) -> None:
        with self._lock:
            self._tables.get(table, {}).pop(rowkey, None)

    def delete_prefix(self, table: str, prefix: str) -> None:
        with self._lock:
            t = self._tables.get(table, {})
            for rk in [k for k in t if k.startswith(prefix)]:
                del t[rk]

    def close(self) -> None:
        pass


class HappybaseClient(HBaseClient):
    """生产实现：Thrift 直连 HBase（happybase）。STONE_HBASE_* 环境变量配置。"""

    def __init__(self, host: str = "localhost", port: int = 9090, timeout: int = 10000) -> None:
        try:
            import happybase  # noqa: F401 - 延迟导入，未安装时给出清晰错误
        except ImportError as exc:  # pragma: no cover - 依赖安装路径
            raise RuntimeError(
                "HBaseRepository 需要 happybase：pip install -r backend/requirements-hbase.txt"
            ) from exc
        self._conn = happybase.Connection(host=host, port=port, timeout=timeout)

    def _table(self, name: str):
        return self._conn.table(name)

    def scan(self, table: str, prefix: str = "") -> list[tuple[str, dict[str, str]]]:
        out: list[tuple[str, dict[str, str]]] = []
        t = self._table(table)
        kw = {"row_prefix": prefix.encode("utf-8")} if prefix else {}
        for key, data in t.scan(**kw):
            cells = {k.decode("utf-8"): v.decode("utf-8") for k, v in data.items()}
            out.append((key.decode("utf-8"), cells))
        return out

    def get(self, table: str, rowkey: str) -> dict[str, str] | None:
        data = self._table(table).row(rowkey.encode("utf-8"))
        if not data:
            return None
        return {k.decode("utf-8"): v.decode("utf-8") for k, v in data.items()}

    def put(self, table: str, rowkey: str, cells: dict[str, Any]) -> None:
        payload = {k.encode("utf-8"): str(v).encode("utf-8") for k, v in cells.items() if v is not None}
        if payload:
            self._table(table).put(rowkey.encode("utf-8"), payload)

    def delete(self, table: str, rowkey: str) -> None:
        self._table(table).delete(rowkey.encode("utf-8"))

    def delete_prefix(self, table: str, prefix: str) -> None:
        t = self._table(table)
        for key, _ in self.scan(table, prefix):
            t.delete(key.encode("utf-8"))

    def close(self) -> None:
        self._conn.close()
