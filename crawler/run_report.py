"""成员A · run_report：每任务产出成功量/失败量/风控次数/耗时/水位。"""
from __future__ import annotations

import json
import os
import time

from . import config
from .util import ensure_dir


class RunReport:
    def __init__(self, task: str, batch: str, bv: str = ""):
        self.task = task
        self.batch = batch
        self.bv = bv
        self.start = time.time()
        self.counters = {}
        self.notes = []
        self.watermark = {}

    def incr(self, key: str, n: int = 1) -> None:
        self.counters[key] = self.counters.get(key, 0) + n

    def note(self, msg: str) -> None:
        self.notes.append(msg)

    def set_watermark(self, **kw) -> None:
        self.watermark.update(kw)

    def finish(self, risk_hits: int = 0) -> dict:
        elapsed = time.time() - self.start
        summary = {
            "task": self.task,
            "batch": self.batch,
            "bv": self.bv,
            "started_at": self.start,
            "elapsed_sec": round(elapsed, 2),
            "risk_hits": risk_hits,
            "counters": self.counters,
            "watermark": self.watermark,
            "notes": self.notes,
        }
        out = ensure_dir(os.path.join(config.RAW_DIR, config.REPORT_SUBDIR))
        name = f"{self.task}_{self.batch}"
        if self.bv:
            name += f"_{self.bv}"
        path = os.path.join(out, f"{name}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
        return summary
