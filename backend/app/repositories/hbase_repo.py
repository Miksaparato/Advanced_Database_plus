"""成员A · HBase 仓储适配器（A-4）。

实现 StoneRepository 全部方法，对应 docs/HANDOFF_MEMBER_A.md §4 / §6：
- RowKey 一律用 stone_core.rowkeys（MD5 首字节 salt，跨语言对齐）；
- list_comments 做 16 路 salt scan 并归并、扁平化、类型转换、缺省推导；
- 管理扩展数据（seed_bvs / machine_map / triggers / review_audit）用 JSON 侧车持久化，
  guide 直接读 config/guide.json。

依赖 happybase（Thrift）：pip install -r backend/requirements-hbase.txt。
未安装 / 连不上时 health 返回 degraded，数据方法抛 ServiceUnavailableError（503），
绝不悄悄连假数据。
"""
from __future__ import annotations

import csv
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from stone_core import contracts, rowkeys as rk

from ..errors import ServiceUnavailableError
from .base import StoneRepository
from .hbase_client import HBaseClient, HappybaseClient, InMemoryClient

_TABLE_COMMENT = rk.TABLE_COMMENT
_TABLE_DM = rk.TABLE_DM
_TABLE_PAIN_INDEX = rk.TABLE_PAIN_INDEX
_TABLE_AGG = rk.TABLE_AGG
_TABLE_REVIEW = rk.TABLE_REVIEW
_TABLE_BV_META = rk.TABLE_BV_META

_UNAVAILABLE = "HBaseRepository 不可用：{err}（请检查 STONE_HBASE_* 配置与 Thrift 服务）"


# --------------------------------------------------------------------------- helpers
def _as_int(value: Any, default: int = 0) -> int:
    try:
        if value is None or value == "":
            return default
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _fmt_float(value: Any) -> str:
    try:
        return f"{float(value):.4f}"
    except (TypeError, ValueError):
        return "0.0000"


def _bool_str(value: Any) -> str:
    return "true" if bool(value) else "false"


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _csv_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [p.strip() for p in value.split(",") if p.strip()]
    return [str(p).strip() for p in value if str(p).strip()]


def _join_csv(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return ",".join(str(p) for p in value)


def _json_dict(value: Any) -> dict[str, Any]:
    if not value:
        return {}
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, ValueError):
        return {}


def _json_list(value: Any) -> list[Any]:
    if not value:
        return []
    if isinstance(value, list):
        return value
    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, list) else []
    except (TypeError, ValueError):
        return []


def _opt_text(cells: dict[str, str], qual: str) -> str | None:
    v = cells.get(qual)
    if v is None or v == "" or v.lower() in {"none", "null"}:
        return None
    return v


class _AdminState:
    """管理扩展数据（seed_bvs / machine_map / triggers / review_audit）的 JSON 侧车。"""

    def __init__(self, path: Path | None, config_dir: Path) -> None:
        self.path = path
        self._lock = threading.RLock()
        self._db: dict[str, Any] = {
            "seed_bvs": [],
            "machine_map": {},
            "triggers": [],
            "review_audit": [],
        }
        if path and path.exists():
            try:
                with path.open("r", encoding="utf-8") as fh:
                    self._db.update(json.load(fh))
            except (OSError, ValueError):
                pass
        self._db.setdefault("seed_bvs", [])
        self._db.setdefault("machine_map", {})
        self._db.setdefault("triggers", [])
        self._db.setdefault("review_audit", [])
        if not self._db["seed_bvs"]:
            self._db["seed_bvs"] = self._load_seeds_from_csv(config_dir)
        self._persist()

    def _load_seeds_from_csv(self, config_dir: Path) -> list[dict[str, Any]]:
        seed_file = config_dir / "seed_bv.csv"
        if not seed_file.exists():
            return []
        rows: list[dict[str, Any]] = []
        with seed_file.open("r", encoding="utf-8-sig") as fh:
            for row in csv.DictReader(fh):
                bv = (row.get("bv") or "").strip()
                if not bv:
                    continue
                rows.append({
                    "bv": bv,
                    "seed_type": (row.get("seed_type") or "review").strip(),
                    "title": (row.get("title") or "").strip(),
                    "enabled": True,
                })
        return rows

    def _persist(self) -> None:
        if not self.path:
            return
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + f".tmp.{os.getpid()}")
            tmp.write_text(json.dumps(self._db, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return json.loads(json.dumps(self._db, ensure_ascii=False))

    def update(self, mutator) -> None:
        with self._lock:
            mutator(self._db)
            self._persist()


class HbaseRepository(StoneRepository):
    mode = "hbase"

    def __init__(self, settings: Any, client: HBaseClient | None = None) -> None:
        self.settings = settings
        self._client = client
        self._conn_lock = threading.Lock()
        config_dir = getattr(settings, "config_dir", None) or (settings.project_root / "config")
        # 管理扩展数据：仅当配置了 STONE_STATE_FILE 才落 JSON 侧车，否则内存态（与 JsonRepository 一致）。
        state_path = getattr(settings, "state_file_path", None)
        self._admin = _AdminState(state_path, config_dir)
        self._guide_path = config_dir / "guide.json"

    # ------------------------------------------------------------------ connection
    def _get_client(self) -> HBaseClient:
        if self._client is not None:
            return self._client
        with self._conn_lock:
            if self._client is None:
                host = os.environ.get("STONE_HBASE_THRIFT_HOST", "localhost")
                port = int(os.environ.get("STONE_HBASE_THRIFT_PORT", "9090"))
                timeout = int(os.environ.get("STONE_HBASE_THRIFT_TIMEOUT", "10000"))
                self._client = HappybaseClient(host=host, port=port, timeout=timeout)
        return self._client

    def _client_or_raise(self) -> HBaseClient:
        try:
            return self._get_client()
        except Exception as e:  # noqa: BLE001 - 统一转 503
            raise ServiceUnavailableError(_UNAVAILABLE.format(err=e)) from e

    def health(self) -> dict[str, Any]:
        try:
            self._get_client().scan(_TABLE_BV_META, "")
            return {"ok": True, "mode": self.mode}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "mode": self.mode, "detail": _UNAVAILABLE.format(err=e)}

    def _scan_salt(self, table: str, bv: str, batch: str) -> list[tuple[str, dict[str, str]]]:
        """16 路 salt scan：prefix = salt_i|bv|batch，并发发出后按 rowkey 归并。"""
        client = self._client_or_raise()
        prefixes = [f"{i:02x}|{bv}|{batch}|" for i in range(16)]
        with ThreadPoolExecutor(max_workers=16) as pool:
            chunks = list(pool.map(lambda p: client.scan(table, p), prefixes))
        rows: list[tuple[str, dict[str, str]]] = []
        for chunk in chunks:
            rows.extend(chunk)
        rows.sort(key=lambda item: item[0])
        return rows

    # ------------------------------------------------------------------ t_bv_meta
    def list_videos(self) -> list[dict[str, Any]]:
        client = self._client_or_raise()
        videos: list[dict[str, Any]] = []
        for rowkey, cells in client.scan(_TABLE_BV_META, ""):
            videos.append(self._flatten_video(rowkey, cells))
        return videos

    def get_video(self, bv: str) -> dict[str, Any] | None:
        cells = self._client_or_raise().get(_TABLE_BV_META, bv)
        if cells is None:
            return None
        return self._flatten_video(bv, cells)

    def _flatten_video(self, bv: str, cells: dict[str, str]) -> dict[str, Any]:
        video: dict[str, Any] = {
            "bv": bv,
            "aid": _as_int(cells.get("v:aid")),
            "title": cells.get("v:title", ""),
            "desc": cells.get("v:desc", ""),
            "pubdate": _as_int(cells.get("v:pubdate")),
            "duration": _as_int(cells.get("v:duration")),
            "seed_type": cells.get("v:seed_type", "review"),
            "reply_total": _as_int(cells.get("v:reply_total")),
        }
        owner_hash = cells.get("v:owner_mid_hash")
        if owner_hash:
            video["owner_mid_hash"] = owner_hash
        return video

    # ------------------------------------------------------------------ t_agg
    def list_aggregates(self, bv: str | None = None) -> list[dict[str, Any]]:
        client = self._client_or_raise()
        prefix = f"{bv}|" if bv else ""
        aggs = [self._flatten_agg(rowkey, cells) for rowkey, cells in client.scan(_TABLE_AGG, prefix)]
        if bv:
            aggs = [a for a in aggs if a.get("bv") == bv]
        return aggs

    def get_aggregate(self, bv: str, batch: str) -> dict[str, Any] | None:
        cells = self._client_or_raise().get(_TABLE_AGG, rk.agg_rowkey(bv, batch))
        if cells is None:
            return None
        return self._flatten_agg(rk.agg_rowkey(bv, batch), cells)

    def save_aggregate(self, agg: dict[str, Any]) -> None:
        bv, batch = str(agg["bv"]), str(agg["batch"])
        cells: dict[str, Any] = {}
        if "risk_score" in agg:
            cells["g:risk_score"] = str(_as_int(agg["risk_score"]))
        if "risk_level" in agg:
            cells["g:risk_level"] = str(agg["risk_level"])
        if "credibility" in agg:
            cells["g:credibility"] = _fmt_float(agg["credibility"])
        if "conclusion" in agg:
            cells["g:conclusion"] = str(agg["conclusion"] or "")
        if "top_defects" in agg:
            cells["g:top_defects"] = _json(agg["top_defects"])
        if "factors" in agg:
            cells["g:factors"] = _json(agg["factors"])
        if "trend" in agg:
            cells["g:trend"] = _json(agg["trend"])
        if "publish_status" in agg:
            cells["g:publish_status"] = str(agg["publish_status"])
        if "reviewer" in agg:
            cells["g:reviewer"] = str(agg["reviewer"] or "")
        if "published_at" in agg:
            cells["g:published_at"] = str(agg["published_at"] or "")
        if "computed_at" in agg:
            cells["g:computed_at"] = str(agg["computed_at"] or "")
        if "model_version" in agg:
            cells["g:model_version"] = str(agg["model_version"] or "")
        cells["g:batch"] = batch
        self._client_or_raise().put(_TABLE_AGG, rk.agg_rowkey(bv, batch), cells)

    def _flatten_agg(self, rowkey: str, cells: dict[str, str]) -> dict[str, Any]:
        info = rk.parse_agg_rowkey(rowkey)
        bv, batch = info["bv"], info["batch"]
        score = _as_int(cells.get("g:risk_score"))
        credibility = _as_float(cells.get("g:credibility"))
        return {
            "bv": bv,
            "batch": batch,
            "computed_at": cells.get("g:computed_at", ""),
            "risk_score": score,
            "risk_level": cells.get("g:risk_level") or contracts.risk_level_for(score),
            "credibility": credibility,
            "conclusion": cells.get("g:conclusion", ""),
            "top_defects": _json_list(cells.get("g:top_defects")),
            "factors": _json_dict(cells.get("g:factors")),
            "trend": _json_dict(cells.get("g:trend")),
            "trend_updated_at": _opt_text(cells, "g:trend_updated_at"),
            "publish_status": cells.get("g:publish_status", "pending_review"),
            "reviewer": cells.get("g:reviewer", ""),
            "published_at": cells.get("g:published_at", ""),
            "model_version": cells.get("g:model_version", ""),
        }

    # ------------------------------------------------------------------ t_comment / t_pain_index
    def list_comments(self, bv: str, batch: str) -> list[dict[str, Any]]:
        rows = self._scan_salt(_TABLE_COMMENT, bv, batch)
        return [self._flatten_comment(rowkey, cells) for rowkey, cells in rows]

    def _flatten_comment(self, rowkey: str, cells: dict[str, str]) -> dict[str, Any]:
        info = rk.parse_comment_rowkey(rowkey)
        bv, batch, rpid = info["bv"], info["batch"], info["rpid"]

        is_up_reply = cells.get("b:is_up_reply", "false").strip().lower() in {"true", "1", "yes"}
        sentiment = cells.get("a:sentiment") or "neutral"
        conf = _as_float(cells.get("a:conf"))
        shill_score = _as_float(cells.get("a:shill_score"))
        is_ad = cells.get("a:is_ad", "false").strip().lower() in {"true", "1", "yes"}

        # 缺省推导（交接文档 §4.2）
        shill_flag = shill_score >= contracts.SHILL_THRESHOLD
        shill_suspect = contracts.SHILL_SUSPECT_THRESHOLD <= shill_score < contracts.SHILL_THRESHOLD
        invalid = shill_flag or is_ad
        weight = contracts.INVALID_WEIGHT if invalid else 1.0

        return {
            "bv": bv,
            "batch": batch,
            "rpid": rpid,
            "parent": _opt_text(cells, "b:parent"),
            "root": _opt_text(cells, "b:root"),
            "reply_type": cells.get("b:reply_type") or "main",
            "mid_hash": cells.get("b:mid_hash", ""),
            "ctime": _as_int(cells.get("b:ctime")),
            "like": _as_int(cells.get("b:like")),
            "content": cells.get("b:content", ""),
            "location": cells.get("b:location", ""),
            "rcount": _as_int(cells.get("b:rcount")),
            "is_up_reply": is_up_reply,
            "sentiment": sentiment,
            "conf": conf,
            "pain_codes": _csv_list(cells.get("a:pain_codes")),
            "evidence": cells.get("a:evidence", "[]"),
            "is_ad": is_ad,
            "ad_type": _opt_text(cells, "a:ad_type"),
            "ad_confidence": 0.0,
            "shill_score": shill_score,
            "shill_flag": shill_flag,
            "shill_suspect": shill_suspect,
            "risk": _as_float(cells.get("a:risk")),
            "weight": weight,
            "invalid": invalid,
            "review_reasons": _csv_list(cells.get("a:review_reasons")),
            "label_version": cells.get("a:label_version", ""),
        }

    def list_pain_index(self, pain_code: str, bv: str, batch: str) -> list[dict[str, Any]]:
        client = self._client_or_raise()
        # t_pain_index RowKey = pain_code|salt|bv|batch|rpid；对 16 个 salt 并发前缀扫描
        prefixes = [f"{pain_code}|{i:02x}|{bv}|{batch}|" for i in range(16)]
        rows: list[tuple[str, dict[str, str]]] = []
        with ThreadPoolExecutor(max_workers=16) as pool:
            chunks = list(pool.map(lambda p: client.scan(_TABLE_PAIN_INDEX, p), prefixes))
        for chunk in chunks:
            rows.extend(chunk)
        rows.sort(key=lambda item: item[0])
        result: list[dict[str, Any]] = []
        for rowkey, cells in rows:
            info = rk.parse_pain_index_rowkey(rowkey)
            result.append({
                "pain_code": info["pain_code"],
                "bv": info["bv"],
                "batch": info["batch"],
                "rpid": info["rpid"],
                "excerpt": cells.get("i:excerpt", ""),
                "conf": _as_float(cells.get("i:conf")),
                "score": _as_float(cells.get("i:score")),
            })
        return result

    def replace_pain_index_for_comment(
        self, bv: str, batch: str, rpid: str, rows: list[dict[str, Any]]
    ) -> None:
        client = self._client_or_raise()
        # 先删除该评论在所有 pain_code 下的旧索引行（rpid 在 RowKey 末段，无法按前缀精确删，枚举 12 code）
        for code in contracts.PAIN_CODES:
            client.delete(_TABLE_PAIN_INDEX, rk.pain_index_rowkey(code, bv, batch, rpid))
        # 再写入新索引行
        for row in rows:
            code = str(row.get("pain_code"))
            if code not in contracts.PAIN_CODE_SET:
                continue
            client.put(
                _TABLE_PAIN_INDEX,
                rk.pain_index_rowkey(code, bv, batch, rpid),
                {
                    "i:excerpt": str(row.get("excerpt") or "")[:80],
                    "i:conf": _fmt_float(row.get("conf")),
                    "i:score": _fmt_float(row.get("score")),
                },
            )

    def update_comment_ai(self, bv: str, batch: str, rpid: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        rowkey = rk.comment_rowkey(bv, batch, rpid)
        client = self._client_or_raise()
        existing = client.get(_TABLE_COMMENT, rowkey)
        if existing is None:
            return None
        cells: dict[str, Any] = {}
        if "pain_codes" in updates:
            cells["a:pain_codes"] = _join_csv(updates["pain_codes"])
        if "sentiment" in updates:
            cells["a:sentiment"] = str(updates["sentiment"])
        if "conf" in updates:
            cells["a:conf"] = _fmt_float(updates["conf"])
        if "evidence" in updates:
            value = updates["evidence"]
            cells["a:evidence"] = _json(value) if isinstance(value, (list, dict)) else str(value)
        if "risk" in updates:
            cells["a:risk"] = _fmt_float(updates["risk"])
        if "review_reasons" in updates:
            cells["a:review_reasons"] = _join_csv(updates["review_reasons"])
        if "label_version" in updates:
            cells["a:label_version"] = str(updates["label_version"])
        if "is_ad" in updates:
            cells["a:is_ad"] = _bool_str(updates["is_ad"])
        if "ad_type" in updates:
            cells["a:ad_type"] = str(updates["ad_type"] or "")
        if "shill_score" in updates:
            cells["a:shill_score"] = _fmt_float(updates["shill_score"])
        if cells:
            client.put(_TABLE_COMMENT, rowkey, cells)
        merged = dict(existing)
        merged.update({k: str(v) for k, v in cells.items()})
        return self._flatten_comment(rowkey, merged)

    # ------------------------------------------------------------------ t_review_queue
    def list_review_queue(self, batch: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        client = self._client_or_raise()
        prefix = f"{batch}|" if batch else ""
        items: list[dict[str, Any]] = []
        for rowkey, cells in client.scan(_TABLE_REVIEW, prefix):
            b, rpid = self._parse_review_rowkey(rowkey)
            if batch is not None and b != batch:
                continue
            st = cells.get("q:status", "pending")
            if status is not None and status != "all" and st != status:
                continue
            items.append({
                "batch": b,
                "rpid": rpid,
                "bv": cells.get("q:bv", ""),
                "content": cells.get("q:content", ""),
                "labels": _json_dict(cells.get("q:labels")),
                "conf": _as_float(cells.get("q:conf")),
                "status": st,
                "reviewer": cells.get("q:reviewer", ""),
                "reasons": _csv_list(cells.get("q:reasons")),
                "label_version": cells.get("q:label_version", ""),
                "reviewed_at": _opt_text(cells, "q:reviewed_at"),
                "resolution": _json_dict(cells.get("q:resolution")),
            })
        items.sort(key=lambda it: (str(it.get("batch", "")), _as_float(it.get("conf")), str(it.get("rpid"))), reverse=True)
        return items

    @staticmethod
    def _parse_review_rowkey(rowkey: str) -> tuple[str, str]:
        # RowKey = batch|rpid
        parts = rowkey.split("|", 1)
        return parts[0], parts[1] if len(parts) > 1 else ""

    def save_review_item(self, item: dict[str, Any]) -> None:
        batch = str(item.get("batch"))
        rpid = str(item.get("rpid"))
        cells: dict[str, Any] = {}
        if "content" in item:
            cells["q:content"] = str(item["content"])
        if "labels" in item:
            cells["q:labels"] = _json(item["labels"])
        if "conf" in item:
            cells["q:conf"] = _fmt_float(item["conf"])
        if "status" in item:
            cells["q:status"] = str(item["status"])
        if "reviewer" in item:
            cells["q:reviewer"] = str(item["reviewer"] or "")
        if "bv" in item:
            cells["q:bv"] = str(item["bv"])
        if "reasons" in item:
            cells["q:reasons"] = _join_csv(item["reasons"])
        if "label_version" in item:
            cells["q:label_version"] = str(item["label_version"] or "")
        if "reviewed_at" in item:
            cells["q:reviewed_at"] = str(item["reviewed_at"] or "")
        if "resolution" in item:
            cells["q:resolution"] = _json(item["resolution"]) if item["resolution"] else ""
        self._client_or_raise().put(_TABLE_REVIEW, rk.review_queue_rowkey(batch, rpid), cells)

    # ------------------------------------------------------------------ admin extensions
    def list_seed_bvs(self) -> list[dict[str, Any]]:
        return self._admin.snapshot()["seed_bvs"]

    def upsert_seed(self, item: dict[str, Any]) -> dict[str, Any]:
        def _mut(db):
            for idx, existing in enumerate(db["seed_bvs"]):
                if str(existing.get("bv")) == str(item["bv"]):
                    merged = {**existing, **item}
                    db["seed_bvs"][idx] = merged
                    return
            db["seed_bvs"].append(dict(item))
        self._admin.update(_mut)
        for s in self._admin.snapshot()["seed_bvs"]:
            if str(s.get("bv")) == str(item["bv"]):
                return s
        return dict(item)

    def delete_seed(self, bv: str) -> bool:
        before = len(self._admin.snapshot()["seed_bvs"])

        def _mut(db):
            db["seed_bvs"] = [s for s in db["seed_bvs"] if str(s.get("bv")) != bv]
        self._admin.update(_mut)
        return len(self._admin.snapshot()["seed_bvs"]) != before

    def list_machine_map(self) -> dict[str, str]:
        return dict(self._admin.snapshot()["machine_map"])

    def set_machine(self, bv: str, machine: str) -> None:
        def _mut(db):
            db["machine_map"][bv] = machine
        self._admin.update(_mut)

    def delete_machine(self, bv: str) -> bool:
        before = bv in self._admin.snapshot()["machine_map"]

        def _mut(db):
            db["machine_map"].pop(bv, None)
        self._admin.update(_mut)
        return before

    def list_triggers(self) -> list[dict[str, Any]]:
        return self._admin.snapshot()["triggers"]

    def add_trigger(self, trigger: dict[str, Any]) -> dict[str, Any]:
        def _mut(db):
            db["triggers"].append(dict(trigger))
        self._admin.update(_mut)
        return dict(trigger)

    def get_guide(self) -> dict[str, Any]:
        if not self._guide_path.exists():
            return {"version": "unknown", "note": "", "items": []}
        with self._guide_path.open("r", encoding="utf-8") as fh:
            return json.load(fh)

    def append_review_audit(self, entry: dict[str, Any]) -> None:
        def _mut(db):
            db["review_audit"].append(dict(entry))
            if len(db["review_audit"]) > 5000:
                db["review_audit"] = db["review_audit"][-5000:]
        self._admin.update(_mut)

    # ------------------------------------------------------------------ t_dm（预留：爬虫/加载器写 d:，B 写 a:）
    def close(self) -> None:
        if self._client is not None:
            self._client.close()
