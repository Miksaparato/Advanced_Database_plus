"""仓储接口：API 服务只依赖这组方法；成员 A 在 HBase 适配器中实现它们。

返回值约定（所有键都是对外/服务内部使用的脱敏前领域字段；脱敏只在服务/出口层做）见
docs/HANDOFF_MEMBER_A.md 的“方法契约”。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class StoneRepository(ABC):
    mode: str = "abstract"

    def health(self) -> dict[str, Any]:
        return {"ok": True, "mode": self.mode}

    # ---------- t_bv_meta / 视频 ----------
    @abstractmethod
    def list_videos(self) -> list[dict[str, Any]]: ...

    @abstractmethod
    def get_video(self, bv: str) -> dict[str, Any] | None: ...

    # ---------- t_agg ----------
    @abstractmethod
    def list_aggregates(self, bv: str | None = None) -> list[dict[str, Any]]: ...

    @abstractmethod
    def get_aggregate(self, bv: str, batch: str) -> dict[str, Any] | None: ...

    @abstractmethod
    def save_aggregate(self, agg: dict[str, Any]) -> None: ...

    # ---------- t_comment / t_pain_index ----------
    @abstractmethod
    def list_comments(self, bv: str, batch: str) -> list[dict[str, Any]]: ...

    @abstractmethod
    def list_pain_index(self, pain_code: str, bv: str, batch: str) -> list[dict[str, Any]]: ...

    @abstractmethod
    def replace_pain_index_for_comment(
        self, bv: str, batch: str, rpid: str, rows: list[dict[str, Any]]
    ) -> None: ...

    @abstractmethod
    def update_comment_ai(self, bv: str, batch: str, rpid: str, updates: dict[str, Any]) -> dict[str, Any] | None: ...

    # ---------- t_review_queue ----------
    @abstractmethod
    def list_review_queue(self, batch: str | None = None, status: str | None = None) -> list[dict[str, Any]]: ...

    @abstractmethod
    def save_review_item(self, item: dict[str, Any]) -> None: ...

    # ---------- admin 扩展：种子 BV / 机型映射 / 批次触发 / 审计 ----------
    @abstractmethod
    def list_seed_bvs(self) -> list[dict[str, Any]]: ...

    @abstractmethod
    def upsert_seed(self, item: dict[str, Any]) -> dict[str, Any]: ...

    @abstractmethod
    def delete_seed(self, bv: str) -> bool: ...

    @abstractmethod
    def list_machine_map(self) -> dict[str, str]: ...

    @abstractmethod
    def set_machine(self, bv: str, machine: str) -> None: ...

    @abstractmethod
    def delete_machine(self, bv: str) -> bool: ...

    @abstractmethod
    def list_triggers(self) -> list[dict[str, Any]]: ...

    @abstractmethod
    def add_trigger(self, trigger: dict[str, Any]) -> dict[str, Any]: ...

    @abstractmethod
    def get_guide(self) -> dict[str, Any]: ...

    @abstractmethod
    def append_review_audit(self, entry: dict[str, Any]) -> None: ...
