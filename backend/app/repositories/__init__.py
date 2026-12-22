"""仓储层：demo 用 JSON fixture；成员 A 用 HBase 实现同一接口（见 hbase_repo.py）。"""

from .base import StoneRepository
from .hbase_repo import HbaseRepository
from .json_repo import JsonRepository

__all__ = ["StoneRepository", "HbaseRepository", "JsonRepository", "build_repository"]


def build_repository(settings) -> StoneRepository:
    mode = (settings.data_mode or "json").strip().lower()
    if mode == "json":
        return JsonRepository(settings.fixture_path, settings.state_file_path)
    if mode == "hbase":
        return HbaseRepository(settings)
    raise ValueError(f"unknown STONE_DATA_MODE: {settings.data_mode!r} (expected json|hbase)")
