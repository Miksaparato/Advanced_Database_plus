"""成员A · A-3：把 B 的 HBase Put 计划 JSONL 落库（日常增量 / 联调）。

计划格式见 stone_core/hbase_plans.py 与 docs/HANDOFF_MEMBER_A.md §3：
每行 {"table":"ns_stone:t_comment","row_key":"0d|BV...|20260105|...","cells":{"b:content":"..."}}。

用法（仓库根）：
  python scripts/load_hbase_plans.py --batch 20260105 --plans-root spark/output
  python scripts/load_hbase_plans.py --batch 20260105 --plans-root spark/output --dry-run

加载顺序由目录名体现（job1 → job2 → job3 → job4），脚本按目录名升序读取。
对 t_review_queue 做重复加载保护：若该 batch|rpid 已存在且 status != pending，则跳过。
首批全量建议 HFile bulkload（文档 5.6）；本脚本的逐行 Put 面向增量与联调。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.repositories.hbase_client import HappybaseClient  # noqa: E402

REVIEW_TABLE = "ns_stone:t_review_queue"


def iter_plan_files(plans_root: Path, batch: str):
    base = plans_root / "hbase_plans" / batch
    if not base.exists():
        raise FileNotFoundError(f"未找到计划目录：{base}")
    for path in sorted(base.rglob("*")):
        if path.is_file() and not path.name.startswith((".", "_")):
            yield path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", required=True, help="yyyyMMdd")
    ap.add_argument("--plans-root", default="spark/output")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--report", default=None, help="落库 run_report 输出路径")
    args = ap.parse_args()

    host = os.environ.get("STONE_HBASE_THRIFT_HOST", "localhost")
    port = int(os.environ.get("STONE_HBASE_THRIFT_PORT", "9090"))
    client = None if args.dry_run else HappybaseClient(host=host, port=port)

    counters = {"files": 0, "written": 0, "skipped_review": 0, "errors": 0}
    try:
        for path in iter_plan_files(Path(args.plans_root), args.batch):
            counters["files"] += 1
            with path.open("r", encoding="utf-8") as fh:
                for line_no, line in enumerate(fh, 1):
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        plan = json.loads(line)
                    except ValueError:
                        counters["errors"] += 1
                        print(f"[warn] {path}:{line_no} 非 JSON，跳过", file=sys.stderr)
                        continue
                    table = plan.get("table")
                    row_key = plan.get("row_key")
                    cells = plan.get("cells") or {}
                    if not table or not row_key:
                        counters["errors"] += 1
                        continue
                    if table == REVIEW_TABLE:
                        existing = client.get(table, row_key) if client else None
                        if existing and existing.get("q:status", "pending") != "pending":
                            counters["skipped_review"] += 1
                            continue
                    if client is not None:
                        client.put(table, row_key, cells)
                    counters["written"] += 1
    finally:
        if client is not None:
            client.close()

    summary = {
        "batch": args.batch,
        "dry_run": args.dry_run,
        "counters": counters,
    }
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 1 if counters["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
