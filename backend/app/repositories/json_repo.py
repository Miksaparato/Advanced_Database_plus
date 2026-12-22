"""Demo / 单机演示用 JSON 仓储：把 fixture（等同 HBase 快照）读入内存并可持久化覆盖。

不连接任何数据库；成员 A 不在时 B/C 用它与 mock/真实样例数据开发。
"""

from __future__ import annotations

import copy
import json
import os
import threading
from pathlib import Path
from typing import Any

from .base import StoneRepository


class JsonRepository(StoneRepository):
    mode = "json"

    def __init__(self, fixture_path: str | Path, state_file: str | Path | None = None) -> None:
        self.fixture_path = Path(fixture_path).expanduser().resolve()
        if not self.fixture_path.exists():
            raise FileNotFoundError(f"fixture not found: {self.fixture_path}")
        with self.fixture_path.open("r", encoding="utf-8") as fh:
            fixture = json.load(fh)
        self.state_file = Path(state_file).expanduser().resolve() if state_file else None
        if self.state_file and self.state_file.exists():
            with self.state_file.open("r", encoding="utf-8") as fh:
                self._db = json.load(fh)
        else:
            self._db = copy.deepcopy(fixture)
            if self.state_file:
                self._persist()
        self._lock = threading.RLock()
        self._normalize_db()

    # ------------------------------------------------------------------ storage
    def _normalize_db(self) -> None:
        self._db.setdefault("videos", {})
        self._db.setdefault("seed_bvs", [])
        self._db.setdefault("machine_map", {})
        self._db.setdefault("aggregates", {})
        self._db.setdefault("comments", [])
        self._db.setdefault("pain_index", [])
        self._db.setdefault("review_queue", [])
        self._db.setdefault("guide", {"version": "unknown", "items": []})
        self._db.setdefault("triggers", [])
        self._db.setdefault("review_audit", [])

    def _persist(self) -> None:
        if not self.state_file:
            return
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_file.with_name(self.state_file.name + f".tmp.{os.getpid()}")
        tmp.write_text(json.dumps(self._db, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.state_file)

    # ------------------------------------------------------------------ videos
    def list_videos(self) -> list[dict[str, Any]]:
        with self._lock:
            return [copy.deepcopy(video) for video in self._db["videos"].values()]

    def get_video(self, bv: str) -> dict[str, Any] | None:
        with self._lock:
            video = self._db["videos"].get(bv)
            return copy.deepcopy(video) if video is not None else None

    # ------------------------------------------------------------------ aggregates
    def list_aggregates(self, bv: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            items: list[dict[str, Any]] = []
            for video_bv, by_batch in self._db["aggregates"].items():
                if bv is not None and video_bv != bv:
                    continue
                for _batch, agg in by_batch.items():
                    item = copy.deepcopy(agg)
                    item.setdefault("bv", video_bv)
                    items.append(item)
            return items

    def get_aggregate(self, bv: str, batch: str) -> dict[str, Any] | None:
        with self._lock:
            agg = self._db["aggregates"].get(bv, {}).get(batch)
            return copy.deepcopy(agg) if agg is not None else None

    def save_aggregate(self, agg: dict[str, Any]) -> None:
        with self._lock:
            bv, batch = str(agg["bv"]), str(agg["batch"])
            self._db["aggregates"].setdefault(bv, {})[batch] = copy.deepcopy(agg)
            self._persist()

    # ------------------------------------------------------------------ comments / pain index
    def list_comments(self, bv: str, batch: str) -> list[dict[str, Any]]:
        with self._lock:
            return [
                copy.deepcopy(comment)
                for comment in self._db["comments"]
                if str(comment.get("bv")) == bv and str(comment.get("batch")) == batch
            ]

    def list_pain_index(self, pain_code: str, bv: str, batch: str) -> list[dict[str, Any]]:
        with self._lock:
            return [
                copy.deepcopy(row)
                for row in self._db["pain_index"]
                if row.get("pain_code") == pain_code
                and str(row.get("bv")) == bv
                and str(row.get("batch")) == batch
            ]

    def replace_pain_index_for_comment(
        self, bv: str, batch: str, rpid: str, rows: list[dict[str, Any]]
    ) -> None:
        with self._lock:
            self._db["pain_index"] = [
                row
                for row in self._db["pain_index"]
                if not (
                    str(row.get("bv")) == bv
                    and str(row.get("batch")) == batch
                    and str(row.get("rpid")) == str(rpid)
                )
            ]
            self._db["pain_index"].extend(copy.deepcopy(rows))
            self._persist()

    def update_comment_ai(self, bv: str, batch: str, rpid: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {
            "pain_codes",
            "sentiment",
            "conf",
            "evidence",
            "risk",
            "review_reasons",
            "label_version",
            "is_ad",
            "ad_type",
            "shill_score",
        }
        unknown = set(updates) - allowed
        if unknown:
            raise ValueError(f"update_comment_ai got unsupported fields: {sorted(unknown)}")
        with self._lock:
            for comment in self._db["comments"]:
                if (
                    str(comment.get("bv")) == bv
                    and str(comment.get("batch")) == batch
                    and str(comment.get("rpid")) == str(rpid)
                ):
                    comment.update(copy.deepcopy(updates))
                    self._persist()
                    return copy.deepcopy(comment)
            return None

    # ------------------------------------------------------------------ review queue
    def list_review_queue(self, batch: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            items = []
            for item in self._db["review_queue"]:
                if batch is not None and str(item.get("batch")) != batch:
                    continue
                if status is not None and status != "all" and str(item.get("status")) != status:
                    continue
                items.append(copy.deepcopy(item))
            items.sort(key=lambda it: (str(it.get("batch", "")), float(it.get("conf") or 0), str(it.get("rpid"))), reverse=True)
            return items

    def save_review_item(self, item: dict[str, Any]) -> None:
        with self._lock:
            for idx, existing in enumerate(self._db["review_queue"]):
                if str(existing.get("batch")) == str(item.get("batch")) and str(existing.get("rpid")) == str(item.get("rpid")):
                    self._db["review_queue"][idx] = copy.deepcopy(item)
                    self._persist()
                    return
            self._db["review_queue"].append(copy.deepcopy(item))
            self._persist()

    # ------------------------------------------------------------------ admin extensions
    def list_seed_bvs(self) -> list[dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self._db["seed_bvs"])

    def upsert_seed(self, item: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            for idx, existing in enumerate(self._db["seed_bvs"]):
                if str(existing.get("bv")) == str(item["bv"]):
                    merged = {**existing, **copy.deepcopy(item)}
                    self._db["seed_bvs"][idx] = merged
                    self._persist()
                    return copy.deepcopy(merged)
            new_item = copy.deepcopy(item)
            self._db["seed_bvs"].append(new_item)
            self._persist()
            return copy.deepcopy(new_item)

    def delete_seed(self, bv: str) -> bool:
        with self._lock:
            before = len(self._db["seed_bvs"])
            self._db["seed_bvs"] = [item for item in self._db["seed_bvs"] if str(item.get("bv")) != bv]
            changed = len(self._db["seed_bvs"]) != before
            if changed:
                self._persist()
            return changed

    def list_machine_map(self) -> dict[str, str]:
        with self._lock:
            return dict(self._db["machine_map"])

    def set_machine(self, bv: str, machine: str) -> None:
        with self._lock:
            self._db["machine_map"][bv] = machine
            self._persist()

    def delete_machine(self, bv: str) -> bool:
        with self._lock:
            if bv in self._db["machine_map"]:
                del self._db["machine_map"][bv]
                self._persist()
                return True
            return False

    def list_triggers(self) -> list[dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self._db["triggers"])

    def add_trigger(self, trigger: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._db["triggers"].append(copy.deepcopy(trigger))
            self._persist()
            return copy.deepcopy(trigger)

    def get_guide(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._db["guide"])

    def append_review_audit(self, entry: dict[str, Any]) -> None:
        with self._lock:
            self._db["review_audit"].append(copy.deepcopy(entry))
            self._persist()
