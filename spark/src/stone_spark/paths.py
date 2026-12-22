"""批次输出目录约定；Spark 作业与本地演示管线、A 的加载器共同遵守。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from stone_core.config_paths import project_root


def default_raw_root() -> Path:
    return Path(os.environ.get("STONE_RAW_DIR") or (project_root() / "raw"))


def default_output_root() -> Path:
    return Path(os.environ.get("STONE_OUTPUT_DIR") or (project_root() / "spark" / "output"))


@dataclass(frozen=True)
class JobPaths:
    raw_root: Path
    output_root: Path

    @property
    def ods_comment(self) -> Path:
        return self.output_root / "ods" / "comment"

    @property
    def ods_danmaku(self) -> Path:
        return self.output_root / "ods" / "danmaku"

    @property
    def labeled_comment(self) -> Path:
        return self.output_root / "labeled" / "comment"

    @property
    def labeled_danmaku(self) -> Path:
        return self.output_root / "labeled" / "danmaku"

    def raw_comment_dir(self, batch: str) -> Path:
        return self.raw_root / "comment" / batch

    def raw_danmaku_dir(self, batch: str) -> Path:
        return self.raw_root / "danmaku" / batch

    def raw_meta_file(self, batch: str) -> Path:
        return self.raw_root / "bv_meta" / f"{batch}.jsonl"

    def ods_comment_batch(self, batch: str) -> Path:
        return self.ods_comment / f"batch={batch}"

    def ods_danmaku_batch(self, batch: str) -> Path:
        return self.ods_danmaku / f"batch={batch}"

    def labeled_comment_batch(self, batch: str) -> Path:
        return self.labeled_comment / f"batch={batch}"

    def labeled_danmaku_batch(self, batch: str) -> Path:
        return self.labeled_danmaku / f"batch={batch}"

    def plans_dir(self, batch: str, artifact: str) -> Path:
        return self.output_root / "hbase_plans" / batch / artifact

    def reports_dir(self) -> Path:
        return self.output_root / "run_reports"

    def report_file(self, job: str, batch: str) -> Path:
        return self.reports_dir() / f"{batch}_{job}.json"

    def agg_file(self, batch: str, bv: str) -> Path:
        return self.output_root / "agg" / batch / f"{bv}.json"

    def diff_file(self, batch: str, bv: str) -> Path:
        return self.output_root / "diffs" / batch / f"{bv}.json"


def list_batches(root: Path, prefix: str = "batch=") -> list[str]:
    if not root.exists():
        return []
    return sorted(
        p.name[len(prefix) :]
        for p in root.iterdir()
        if p.is_dir() and p.name.startswith(prefix)
    )


def previous_batch(output_root: Path, batch: str) -> str | None:
    candidates = [b for b in list_batches(output_root / "labeled" / "comment") if b < batch]
    return candidates[-1] if candidates else None
