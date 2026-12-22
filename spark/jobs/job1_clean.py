"""job1_clean：raw JSONL → 去重/去噪/规范化 → ODS Parquet + t_comment.cf_b 写入计划。

运行示例（仓库根目录）：
  python spark/jobs/job1_clean.py --batch 20260105 \
      --raw-root sample_data/raw --output-root build/demo
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "spark" / "src"))

from pyspark.sql import Window  # noqa: E402
from pyspark.sql import functions as F  # noqa: E402
from pyspark.sql import types as T  # noqa: E402

from stone_core.cleaning import normalize_comment_record, normalize_danmaku_record  # noqa: E402
from stone_core.hbase_plans import comment_b_plan  # noqa: E402
from stone_core.pain_dict import load_pain_dict  # noqa: E402
from stone_spark.paths import JobPaths, default_output_root, default_raw_root  # noqa: E402
from stone_spark.schemas import CLEAN_COMMENT_SCHEMA, CLEAN_DANMAKU_SCHEMA  # noqa: E402
from stone_spark.spark_utils import create_spark, now_iso, write_json, write_text_plans  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="stone job1 clean")
    parser.add_argument("--batch", required=True, help="yyyyMMdd")
    parser.add_argument("--raw-root", default=str(default_raw_root()))
    parser.add_argument("--output-root", default=str(default_output_root()))
    parser.add_argument("--master", default=None)
    return parser.parse_args()


def _clean_comment_udf(pd, batch: str):
    def _fn(raw_json: str | None) -> str:
        if not raw_json:
            return json.dumps({"record": None, "reason": "invalid_json"}, ensure_ascii=False)
        try:
            record = json.loads(raw_json)
            cleaned, reason = normalize_comment_record(record, pd, batch=batch)
        except (TypeError, ValueError, KeyError, AttributeError):
            cleaned, reason = None, "invalid_record"
        return json.dumps({"record": cleaned, "reason": reason}, ensure_ascii=False)

    return F.udf(_fn, T.StringType())


def _clean_danmaku_udf(pd, batch: str):
    def _fn(raw_json: str | None) -> str:
        if not raw_json:
            return json.dumps({"record": None, "reason": "invalid_json"}, ensure_ascii=False)
        try:
            record = json.loads(raw_json)
            cleaned, reason = normalize_danmaku_record(record, pd, batch=batch)
        except (TypeError, ValueError, KeyError, AttributeError):
            cleaned, reason = None, "invalid_record"
        return json.dumps({"record": cleaned, "reason": reason}, ensure_ascii=False)

    return F.udf(_fn, T.StringType())


def _reason_counts(result_df, dropped_keys: tuple[str, ...]) -> dict[str, int]:
    dropped = {key: 0 for key in dropped_keys}
    for row in result_df.filter(F.col("reason").isNotNull()).groupBy("reason").count().collect():
        dropped[str(row["reason"])] = int(row["count"])
    return dropped


def run(args: argparse.Namespace) -> dict:
    started_wall = now_iso()
    t0 = time.time()
    pd = load_pain_dict()
    paths = JobPaths(Path(args.raw_root), Path(args.output_root))
    batch = args.batch
    comment_dir = paths.raw_comment_dir(batch)
    danmaku_dir = paths.raw_danmaku_dir(batch)
    if not comment_dir.exists():
        raise SystemExit(f"[job1] raw comment dir not found: {comment_dir}")

    spark = create_spark(f"stone-job1-clean-{batch}", args.master)
    try:
        # ---------------- 评论 ----------------
        raw = spark.read.text(str(comment_dir)).withColumn("raw_json", F.col("value")).drop("value").cache()
        raw_count = raw.count()
        keyed = (
            raw.withColumn("_bv", F.get_json_object("raw_json", "$.bv"))
            .withColumn("_rpid", F.get_json_object("raw_json", "$.rpid"))
            .withColumn("_like", F.get_json_object("raw_json", "$.like").cast("bigint"))
            .withColumn("_ctime", F.get_json_object("raw_json", "$.ctime").cast("bigint"))
        )
        valid_keys = keyed.filter(
            F.col("_bv").isNotNull()
            & (F.trim(F.col("_bv")) != "")
            & F.col("_rpid").isNotNull()
            & (F.trim(F.col("_rpid")) != "")
        ).cache()
        valid_key_count = valid_keys.count()
        invalid_key_count = raw_count - valid_key_count
        win = Window.partitionBy("_bv", "_rpid").orderBy(
            F.col("_like").desc_nulls_last(), F.col("_ctime").desc_nulls_last()
        )
        dedup = (
            valid_keys.withColumn("_rn", F.row_number().over(win))
            .filter(F.col("_rn") == 1)
            .select("raw_json")
        )
        dedup_count = dedup.count()
        duplicates = valid_key_count - dedup_count
        clean_udf = _clean_comment_udf(pd, batch)
        parsed = dedup.withColumn("_parsed", F.from_json(clean_udf("raw_json"), CLEAN_COMMENT_SCHEMA))
        result = parsed.select(
            F.col("_parsed.record").alias("record"), F.col("_parsed.reason").alias("reason")
        ).cache()
        dropped = _reason_counts(
            result,
            ("empty_content", "pure_emoji_symbol", "short_noise", "missing_mid_hash", "invalid_json", "invalid_record"),
        )
        dropped["missing_key"] = invalid_key_count
        cleaned = result.filter(F.col("reason").isNull()).select("record.*").cache()
        out_count = cleaned.count()
        comment_out = paths.ods_comment_batch(batch)
        if comment_out.exists():
            shutil.rmtree(comment_out)
        cleaned.write.mode("overwrite").parquet(str(comment_out))

        plan_udf = F.udf(
            lambda raw_json: json.dumps(comment_b_plan(json.loads(raw_json)), ensure_ascii=False, separators=(",", ":")),
            T.StringType(),
        )
        plan_rows = cleaned.select(
            plan_udf(F.to_json(F.struct(*[F.col(c) for c in cleaned.columns]))).alias("value")
        )
        write_text_plans(plan_rows, paths.plans_dir(batch, "job1_comment_b"))

        watermark = cleaned.agg(F.max("ctime").alias("m")).collect()[0]["m"] if out_count else None
        comment_report = {
            "input": raw_count,
            "duplicates": duplicates,
            "dropped": dropped,
            "output": out_count,
            "watermark_ctime": int(watermark) if watermark is not None else None,
        }
        raw.unpersist()
        valid_keys.unpersist()
        result.unpersist()
        cleaned.unpersist()

        # ---------------- 弹幕 ----------------
        if danmaku_dir.exists():
            raw_dm = spark.read.text(str(danmaku_dir)).withColumn("raw_json", F.col("value")).drop("value").cache()
            raw_dm_count = raw_dm.count()
            keyed_dm = (
                raw_dm.withColumn("_bv", F.get_json_object("raw_json", "$.bv"))
                .withColumn("_dm_id", F.get_json_object("raw_json", "$.dm_id"))
                .withColumn("_ctime", F.get_json_object("raw_json", "$.ctime").cast("bigint"))
            )
            valid_dm_keys = keyed_dm.filter(
                F.col("_bv").isNotNull()
                & (F.trim(F.col("_bv")) != "")
                & F.col("_dm_id").isNotNull()
                & (F.trim(F.col("_dm_id")) != "")
            ).cache()
            valid_dm_key_count = valid_dm_keys.count()
            invalid_dm_keys = raw_dm_count - valid_dm_key_count
            win_dm = Window.partitionBy("_bv", "_dm_id").orderBy(F.col("_ctime").desc_nulls_last())
            dedup_dm = (
                valid_dm_keys.withColumn("_rn", F.row_number().over(win_dm))
                .filter(F.col("_rn") == 1)
                .select("raw_json")
            )
            dup_dm = valid_dm_key_count - dedup_dm.count()
            clean_dm_udf = _clean_danmaku_udf(pd, batch)
            parsed_dm = dedup_dm.withColumn("_parsed", F.from_json(clean_dm_udf("raw_json"), CLEAN_DANMAKU_SCHEMA))
            result_dm = parsed_dm.select(
                F.col("_parsed.record").alias("record"), F.col("_parsed.reason").alias("reason")
            ).cache()
            dropped_dm = _reason_counts(
                result_dm, ("empty_content", "pure_emoji_symbol", "short_noise", "invalid_json", "invalid_record")
            )
            dropped_dm["missing_key"] = invalid_dm_keys
            cleaned_dm = result_dm.filter(F.col("reason").isNull()).select("record.*").cache()
            out_dm = cleaned_dm.count()
            dm_out = paths.ods_danmaku_batch(batch)
            if dm_out.exists():
                shutil.rmtree(dm_out)
            cleaned_dm.write.mode("overwrite").parquet(str(dm_out))
            max_progress = cleaned_dm.agg(F.max("progress_sec").alias("m")).collect()[0]["m"] if out_dm else None
            danmaku_report = {
                "input": raw_dm_count,
                "duplicates": dup_dm,
                "dropped": dropped_dm,
                "output": out_dm,
                "watermark_progress_sec": int(max_progress) if max_progress is not None else None,
            }
            raw_dm.unpersist()
            valid_dm_keys.unpersist()
            result_dm.unpersist()
            cleaned_dm.unpersist()
        else:
            danmaku_report = {"input": 0, "duplicates": 0, "dropped": {}, "output": 0, "note": "no danmaku directory"}

        report = {
            "job": "job1_clean",
            "batch": batch,
            "started_at": started_wall,
            "finished_at": now_iso(),
            "duration_ms": int((time.time() - t0) * 1000),
            "comment": comment_report,
            "danmaku": danmaku_report,
            "outputs": {
                "ods_comment": str(paths.ods_comment_batch(batch)),
                "ods_danmaku": str(paths.ods_danmaku_batch(batch)),
                "plans": str(paths.plans_dir(batch, "job1_comment_b")),
            },
            "rule_version": "rules-v1.1",
        }
        write_json(paths.report_file("job1", batch), report)
        print(json.dumps(report, ensure_ascii=False))
        return report
    finally:
        spark.stop()


if __name__ == "__main__":
    run(parse_args())
