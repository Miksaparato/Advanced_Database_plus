"""job2_label：ODS → 水军/软广/痛点/情感打标 → 带标签 Parquet + HBase 写入计划。

输出：
  labeled/comment/batch={batch}/      （ODS 字段 + AI 标签字段）
  labeled/danmaku/batch={batch}/
  hbase_plans/{batch}/job2_comment_a|job2_pain_index|job2_review_queue|job2_danmaku_a/
  run_reports/{batch}_job2.json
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

from stone_core.contracts import (  # noqa: E402
    LABEL_VERSION,
    LOW_CONF_THRESHOLD,
    SHILL_F1_FULL_COUNT,
    SHILL_F4_FULL_COUNT,
    SHILL_WINDOW_SECONDS,
)
from stone_core.hbase_plans import (  # noqa: E402
    comment_ai_plan,
    danmaku_ai_plan,
    pain_index_plans,
    review_queue_plan,
)
from stone_core.labeling import label_comment, label_danmaku  # noqa: E402
from stone_core.pain_dict import load_pain_dict  # noqa: E402
from stone_core.shill import hamming64, simhash64, simhash_bands  # noqa: E402
from stone_spark.paths import JobPaths, default_output_root  # noqa: E402
from stone_spark.schemas import (  # noqa: E402
    COMMENT_LABEL_SCHEMA,
    COMMENT_PAYLOAD_SCHEMA,
    DANMAKU_LABEL_SCHEMA,
    DANMAKU_PAYLOAD_SCHEMA,
)
from stone_spark.spark_utils import create_spark, now_iso, write_json, write_text_plans  # noqa: E402

MASK64 = (1 << 64) - 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="stone job2 label")
    parser.add_argument("--batch", required=True)
    parser.add_argument("--output-root", default=str(default_output_root()))
    parser.add_argument("--master", default=None)
    return parser.parse_args()


def _signed64(value: int) -> int:
    return value - (1 << 64) if value >= (1 << 63) else value


def compute_shill_features_spark(base):
    """按 mid_hash 聚合 f1~f4（实现与 stone_core.shill 参考实现一致）。"""
    simhash_udf = F.udf(lambda text: _signed64(simhash64(text or "")), T.LongType())
    bands_udf = F.udf(
        lambda value: [int(v) for v in simhash_bands(int(value) & MASK64)],
        T.ArrayType(T.IntegerType()),
    )
    hamming_udf = F.udf(lambda a, b: hamming64(int(a) & MASK64, int(b) & MASK64), T.IntegerType())

    # f1 单日发评数（Asia/Shanghai，会话时区已在 create_spark 固定）
    daily = (
        base.withColumn("_day", F.from_unixtime(F.col("ctime").cast("long"), "yyyy-MM-dd"))
        .groupBy("mid_hash", "_day")
        .agg(F.count(F.lit(1)).alias("_cnt"))
    )
    f1 = daily.groupBy("mid_hash").agg(F.max("_cnt").alias("max_daily"))

    # f4 任意 5 分钟窗口最高发评数
    win = Window.partitionBy("mid_hash").orderBy(F.col("ctime").cast("long")).rangeBetween(0, SHILL_WINDOW_SECONDS)
    f4 = (
        base.withColumn("_cnt5", F.count(F.lit(1)).over(win))
        .groupBy("mid_hash")
        .agg(F.max("_cnt5").alias("max_5min"))
    )

    # f3 同用户同文案跨 bv 复用占比
    uc = base.groupBy("mid_hash", "content").agg(F.countDistinct("bv").alias("_bv_cnt"))
    f3 = uc.groupBy("mid_hash").agg(
        F.avg(F.when(F.col("_bv_cnt") >= 2, F.lit(1.0)).otherwise(F.lit(0.0))).alias("f3")
    )

    # f2 与其他用户 simhash 距离 ≤3 的评论占比：用 4×16bit band 做候选自连接。
    sim = base.select("bv", "rpid", "mid_hash", "content").withColumn("h", simhash_udf(F.col("content")))
    bands = sim.withColumn("_bands", bands_udf(F.col("h"))).select(
        "bv",
        "rpid",
        "mid_hash",
        "h",
        F.posexplode(F.col("_bands")).alias("band_no", "band"),
    )
    a = bands.alias("a")
    b = bands.alias("b")
    pair_cond = (
        (F.col("a.band_no") == F.col("b.band_no"))
        & (F.col("a.band") == F.col("b.band"))
        & (F.col("a.mid_hash") < F.col("b.mid_hash"))
    )
    pairs = (
        a.join(b, pair_cond, "inner")
        .filter(hamming_udf(F.col("a.h"), F.col("b.h")) <= 3)
        .select(
            F.col("a.bv").alias("a_bv"),
            F.col("a.rpid").alias("a_rpid"),
            F.col("b.bv").alias("b_bv"),
            F.col("b.rpid").alias("b_rpid"),
        )
        .cache()
    )
    matched = (
        pairs.select(F.col("a_bv").alias("bv"), F.col("a_rpid").alias("rpid"))
        .unionByName(pairs.select(F.col("b_bv").alias("bv"), F.col("b_rpid").alias("rpid")))
        .distinct()
        .withColumn("_near", F.lit(1))
    )
    near_joined = base.join(matched, ["bv", "rpid"], "left").withColumn(
        "_near", F.coalesce(F.col("_near"), F.lit(0))
    )
    f2 = near_joined.groupBy("mid_hash").agg(F.avg("_near").alias("f2"))
    pairs.unpersist()

    features = (
        f1.join(f4, ["mid_hash"], "outer")
        .join(f3, ["mid_hash"], "outer")
        .join(f2, ["mid_hash"], "outer")
        .fillna({"max_daily": 0, "max_5min": 0, "f3": 0.0, "f2": 0.0})
    )
    f1_norm = F.least(
        F.lit(1.0), F.col("max_daily").cast("double") / F.lit(float(SHILL_F1_FULL_COUNT))
    )
    f4_norm = F.least(
        F.lit(1.0), F.col("max_5min").cast("double") / F.lit(float(SHILL_F4_FULL_COUNT))
    )
    score = (
        F.lit(0.4) * f1_norm
        + F.lit(0.3) * F.col("f2").cast("double")
        + F.lit(0.2) * F.col("f3").cast("double")
        + F.lit(0.1) * f4_norm
    )
    return features.select(
        "mid_hash",
        "max_daily",
        "max_5min",
        F.round(f1_norm, 4).alias("f1"),
        F.round(F.col("f2").cast("double"), 4).alias("f2"),
        F.round(F.col("f3").cast("double"), 4).alias("f3"),
        F.round(f4_norm, 4).alias("f4"),
        F.round(score, 4).alias("shill_score"),
    )


def _comment_payload_udf(pd):
    def _payload(raw_json: str, shill_score: float | None) -> str:
        rec = json.loads(raw_json)
        result = label_comment(rec.get("content") or "", pd, float(shill_score or 0.0))
        label = {
            "sentiment": result.sentiment,
            "conf": result.conf,
            "pain_codes": list(result.pain_codes),
            "evidence": result.evidence_json,
            "risk": result.risk,
            "is_ad": result.is_ad,
            "ad_type": result.ad_type,
            "ad_confidence": result.ad_confidence,
            "shill_flag": result.shill_flag,
            "shill_suspect": result.shill_suspect,
            "weight": result.weight,
            "invalid": result.invalid,
            "review_reasons": list(result.review_reasons),
            "label_version": LABEL_VERSION,
        }
        queue = review_queue_plan(rec, result)
        payload = {
            "label": label,
            "ai_plan": json.dumps(comment_ai_plan(rec, result), ensure_ascii=False, separators=(",", ":")),
            "pain_plans": [
                json.dumps(plan, ensure_ascii=False, separators=(",", ":")) for plan in pain_index_plans(rec, result)
            ],
            "queue_plan": None
            if queue is None
            else json.dumps(queue, ensure_ascii=False, separators=(",", ":")),
        }
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))

    return F.udf(_payload, T.StringType())


def _danmaku_payload_udf(pd):
    def _payload(raw_json: str) -> str:
        rec = json.loads(raw_json)
        labeled = label_danmaku(rec.get("content") or "", pd)
        conf = round(float(labeled["conf"]), 3)
        plan = danmaku_ai_plan(
            rec, {"pain_codes": labeled["pain_codes"], "conf": f"{conf:.3f}"}
        )
        payload = {
            "label": {
                "pain_codes": labeled["pain_codes"],
                "sentiment": labeled["sentiment"],
                "conf": conf,
                "label_version": LABEL_VERSION,
            },
            "plan": json.dumps(plan, ensure_ascii=False, separators=(",", ":")),
        }
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))

    return F.udf(_payload, T.StringType())


def _select_label_cols(label_col: str, schema) -> list:
    return [F.col(f"{label_col}.{field.name}").alias(field.name) for field in schema.fields]


def run(args: argparse.Namespace) -> dict:
    started_wall = now_iso()
    t0 = time.time()
    pd = load_pain_dict()
    paths = JobPaths(Path("."), Path(args.output_root))
    batch = args.batch
    ods_comment = paths.ods_comment_batch(batch)
    if not ods_comment.exists():
        raise SystemExit(f"[job2] ODS comment batch not found: {ods_comment}")
    spark = create_spark(f"stone-job2-label-{batch}", args.master)
    try:
        ods = spark.read.parquet(str(ods_comment)).cache()
        base = ods.select("bv", "rpid", "mid_hash", "content", "ctime")
        features = compute_shill_features_spark(base).cache()
        with_shill = ods.join(features.select("mid_hash", "shill_score"), ["mid_hash"], "left").fillna(
            {"shill_score": 0.0}
        )
        ods_cols = ods.columns
        row_json = F.to_json(F.struct(*[F.col(c) for c in with_shill.columns]))
        parsed = with_shill.withColumn(
            "_payload", F.from_json(_comment_payload_udf(pd)(row_json, F.col("shill_score")), COMMENT_PAYLOAD_SCHEMA)
        )
        labeled = parsed.withColumn("_label", F.col("_payload.label")).select(
            *[F.col(c) for c in with_shill.columns],
            *_select_label_cols("_label", COMMENT_LABEL_SCHEMA),
        ).cache()
        # 下游 job3/job4 需要 shill_score + 标签；上面已包含。
        del ods_cols

        labeled_out = paths.labeled_comment_batch(batch)
        if labeled_out.exists():
            shutil.rmtree(labeled_out)
        labeled.write.mode("overwrite").parquet(str(labeled_out))

        comment_a_plans = parsed.select(F.col("_payload.ai_plan").alias("value")).filter(F.col("value").isNotNull())
        pain_plans = parsed.select(F.explode(F.col("_payload.pain_plans")).alias("value"))
        queue_plans = parsed.select(F.col("_payload.queue_plan").alias("value")).filter(F.col("value").isNotNull())
        write_text_plans(comment_a_plans, paths.plans_dir(batch, "job2_comment_a"))
        write_text_plans(pain_plans, paths.plans_dir(batch, "job2_pain_index"))
        write_text_plans(queue_plans, paths.plans_dir(batch, "job2_review_queue"))

        labeled_count = labeled.count()
        summary_row = labeled.agg(
            F.count(F.lit(1)).alias("total"),
            F.sum(F.when(F.col("sentiment") == "neg", F.lit(1)).otherwise(F.lit(0))).alias("neg"),
            F.sum(F.when(F.col("sentiment") == "pos", F.lit(1)).otherwise(F.lit(0))).alias("pos"),
            F.sum(F.when(F.col("sentiment") == "neutral", F.lit(1)).otherwise(F.lit(0))).alias("neutral"),
            F.sum(F.when(F.col("is_ad"), F.lit(1)).otherwise(F.lit(0))).alias("ad"),
            F.sum(F.when(F.col("shill_flag"), F.lit(1)).otherwise(F.lit(0))).alias("shill_flagged_comments"),
            F.sum(F.when(F.col("invalid"), F.lit(1)).otherwise(F.lit(0))).alias("invalid"),
            F.sum(F.when(F.col("conf") < F.lit(LOW_CONF_THRESHOLD), F.lit(1)).otherwise(F.lit(0))).alias("low_conf"),
        ).collect()[0].asDict()
        shill_users = labeled.filter(F.col("shill_flag")).select("mid_hash").distinct().count()
        suspect_users = features.filter(
            (F.col("shill_score") >= F.lit(0.5)) & (F.col("shill_score") < F.lit(0.8))
        ).count()
        pain_counts = {
            str(row["code"]): int(row["count"])
            for row in labeled.select(F.explode("pain_codes").alias("code")).groupBy("code").count().collect()
        }
        queue_count = queue_plans.count()
        index_count = pain_plans.count()

        # ---------------- 弹幕 ----------------
        dm_report: dict = {"input": 0, "output": 0}
        ods_dm = paths.ods_danmaku_batch(batch)
        if ods_dm.exists():
            dm = spark.read.parquet(str(ods_dm))
            dm_json = F.to_json(F.struct(*[F.col(c) for c in dm.columns]))
            dm_parsed = dm.withColumn(
                "_payload", F.from_json(_danmaku_payload_udf(pd)(dm_json), DANMAKU_PAYLOAD_SCHEMA)
            )
            dm_labeled = dm_parsed.withColumn("_label", F.col("_payload.label")).select(
                *[F.col(c) for c in dm.columns],
                *_select_label_cols("_label", DANMAKU_LABEL_SCHEMA),
            ).cache()
            dm_out = paths.labeled_danmaku_batch(batch)
            if dm_out.exists():
                shutil.rmtree(dm_out)
            dm_labeled.write.mode("overwrite").parquet(str(dm_out))
            dm_plans = dm_parsed.select(F.col("_payload.plan").alias("value")).filter(F.col("value").isNotNull())
            write_text_plans(dm_plans, paths.plans_dir(batch, "job2_danmaku_a"))
            dm_report = {"input": dm.count(), "output": dm_labeled.count(), "labeled": str(dm_out)}
            dm_labeled.unpersist()

        report = {
            "job": "job2_label",
            "batch": batch,
            "started_at": started_wall,
            "finished_at": now_iso(),
            "duration_ms": int((time.time() - t0) * 1000),
            "comment": {
                "input": labeled_count,
                "output": labeled_count,
                "sentiment": {
                    "neg": int(summary_row.get("neg") or 0),
                    "pos": int(summary_row.get("pos") or 0),
                    "neutral": int(summary_row.get("neutral") or 0),
                },
                "ad_count": int(summary_row.get("ad") or 0),
                "shill_flagged_comments": int(summary_row.get("shill_flagged_comments") or 0),
                "shill_users": int(shill_users),
                "shill_suspect_users": int(suspect_users),
                "invalid_comments": int(summary_row.get("invalid") or 0),
                "low_conf_comments": int(summary_row.get("low_conf") or 0),
                "pain_index_rows": int(index_count),
                "review_queue_rows": int(queue_count),
                "pain_mention_counts": pain_counts,
            },
            "danmaku": dm_report,
            "outputs": {
                "labeled_comment": str(paths.labeled_comment_batch(batch)),
                "labeled_danmaku": str(paths.labeled_danmaku_batch(batch)),
                "plans": str(paths.output_root / "hbase_plans" / batch),
            },
            "rule_version": LABEL_VERSION,
        }
        write_json(paths.report_file("job2", batch), report)
        print(json.dumps(report, ensure_ascii=False))
        labeled.unpersist()
        features.unpersist()
        ods.unpersist()
        return report
    finally:
        spark.stop()


if __name__ == "__main__":
    run(parse_args())
