"""job3_risk：带标签 Parquet → 按 bv×batch 汇总 risk_score / credibility / conclusion / top_defects。

输出：
  agg/{batch}/{bv}.json
  hbase_plans/{batch}/job3_agg/part-00000.jsonl  （t_agg 初始列，publish_status=pending_review）
  run_reports/{batch}_job3.json
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "spark" / "src"))

from pyspark.sql import functions as F  # noqa: E402

from stone_core.contracts import LABEL_VERSION, RISK_MODEL_VERSION  # noqa: E402
from stone_core.hbase_plans import agg_plan  # noqa: E402
from stone_core.pain_dict import load_pain_dict  # noqa: E402
from stone_core.scoring import compute_metrics, load_guide  # noqa: E402
from stone_spark.paths import JobPaths, default_output_root, previous_batch  # noqa: E402
from stone_spark.spark_utils import (  # noqa: E402
    create_spark,
    now_iso,
    write_json,
    write_single_jsonl,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="stone job3 risk")
    parser.add_argument("--batch", required=True)
    parser.add_argument("--output-root", default=str(default_output_root()))
    parser.add_argument("--prev-batch", default="auto", help="auto | none | yyyyMMdd")
    parser.add_argument("--master", default=None)
    return parser.parse_args()


def run(args: argparse.Namespace) -> dict:
    started_wall = now_iso()
    t0 = time.time()
    pd = load_pain_dict()
    guide = load_guide()
    paths = JobPaths(Path("."), Path(args.output_root))
    batch = args.batch
    labeled_dir = paths.labeled_comment_batch(batch)
    if not labeled_dir.exists():
        raise SystemExit(f"[job3] labeled comment batch not found: {labeled_dir}")

    if args.prev_batch == "none":
        prev_batch = None
    elif args.prev_batch and args.prev_batch != "auto":
        prev_batch = args.prev_batch
    else:
        prev_batch = previous_batch(paths.output_root, batch)
    prev_dir = paths.labeled_comment_batch(prev_batch) if prev_batch else None
    if prev_dir is not None and not prev_dir.exists():
        raise SystemExit(f"[job3] previous batch not found: {prev_dir}")

    spark = create_spark(f"stone-job3-risk-{batch}", args.master)
    try:
        labeled = spark.read.parquet(str(labeled_dir)).cache()
        prev_df = spark.read.parquet(str(prev_dir)).cache() if prev_dir is not None else None
        bvs = sorted(row["bv"] for row in labeled.select("bv").distinct().collect())
        lines: list[str] = []
        level_counter: Counter[str] = Counter()
        total_rows = 0
        for bv in bvs:
            rows = [row.asDict(recursive=True) for row in labeled.filter(F.col("bv") == bv).collect()]
            prev_rows = (
                [row.asDict(recursive=True) for row in prev_df.filter(F.col("bv") == bv).collect()]
                if prev_df is not None
                else None
            )
            metrics = compute_metrics(rows, prev_rows, pd, guide)
            computed_at = now_iso()
            agg = {"bv": bv, "batch": batch, "computed_at": computed_at, **metrics}
            write_json(paths.agg_file(batch, bv), agg)
            plan = agg_plan(bv, batch, metrics, computed_at)
            lines.append(json.dumps(plan, ensure_ascii=False, separators=(",", ":")))
            level_counter[str(metrics["risk_level"])] += 1
            total_rows += len(rows)
        write_single_jsonl(lines, paths.plans_dir(batch, "job3_agg"))
        report = {
            "job": "job3_risk",
            "batch": batch,
            "prev_batch": prev_batch,
            "started_at": started_wall,
            "finished_at": now_iso(),
            "duration_ms": int((time.time() - t0) * 1000),
            "videos": len(bvs),
            "rows": total_rows,
            "risk_levels": dict(level_counter),
            "outputs": {
                "agg": str(paths.output_root / "agg" / batch),
                "plans": str(paths.plans_dir(batch, "job3_agg")),
            },
            "label_version": LABEL_VERSION,
            "risk_model_version": RISK_MODEL_VERSION,
        }
        write_json(paths.report_file("job3", batch), report)
        print(json.dumps(report, ensure_ascii=False))
        labeled.unpersist()
        if prev_df is not None:
            prev_df.unpersist()
        return report
    finally:
        spark.stop()


if __name__ == "__main__":
    run(parse_args())
