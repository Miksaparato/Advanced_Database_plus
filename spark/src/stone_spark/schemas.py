"""job 输出/解析使用的 Spark StructType。字段名与 stone_core 的记录字典一致。"""

from __future__ import annotations

from pyspark.sql import types as T

COMMENT_RECORD_SCHEMA = T.StructType(
    [
        T.StructField("bv", T.StringType(), True),
        T.StructField("aid", T.LongType(), True),
        T.StructField("batch", T.StringType(), True),
        T.StructField("rpid", T.StringType(), True),
        T.StructField("parent", T.StringType(), True),
        T.StructField("root", T.StringType(), True),
        T.StructField("reply_type", T.StringType(), True),
        T.StructField("mid_hash", T.StringType(), True),
        T.StructField("ctime", T.LongType(), True),
        T.StructField("like", T.LongType(), True),
        T.StructField("content", T.StringType(), True),
        T.StructField("location", T.StringType(), True),
        T.StructField("rcount", T.LongType(), True),
        T.StructField("is_up_reply", T.BooleanType(), True),
    ]
)

DANMAKU_RECORD_SCHEMA = T.StructType(
    [
        T.StructField("bv", T.StringType(), True),
        T.StructField("aid", T.LongType(), True),
        T.StructField("batch", T.StringType(), True),
        T.StructField("dm_id", T.StringType(), True),
        T.StructField("progress_sec", T.LongType(), True),
        T.StructField("content", T.StringType(), True),
        T.StructField("mode", T.IntegerType(), True),
    ]
)

COMMENT_LABEL_SCHEMA = T.StructType(
    [
        T.StructField("sentiment", T.StringType(), True),
        T.StructField("conf", T.DoubleType(), True),
        T.StructField("pain_codes", T.ArrayType(T.StringType()), True),
        T.StructField("evidence", T.StringType(), True),
        T.StructField("risk", T.DoubleType(), True),
        T.StructField("is_ad", T.BooleanType(), True),
        T.StructField("ad_type", T.StringType(), True),
        T.StructField("ad_confidence", T.DoubleType(), True),
        T.StructField("shill_flag", T.BooleanType(), True),
        T.StructField("shill_suspect", T.BooleanType(), True),
        T.StructField("weight", T.DoubleType(), True),
        T.StructField("invalid", T.BooleanType(), True),
        T.StructField("review_reasons", T.ArrayType(T.StringType()), True),
        T.StructField("label_version", T.StringType(), True),
    ]
)

DANMAKU_LABEL_SCHEMA = T.StructType(
    [
        T.StructField("pain_codes", T.StringType(), True),
        T.StructField("sentiment", T.StringType(), True),
        T.StructField("conf", T.DoubleType(), True),
        T.StructField("label_version", T.StringType(), True),
    ]
)

COMMENT_PAYLOAD_SCHEMA = T.StructType(
    [
        T.StructField("label", COMMENT_LABEL_SCHEMA, True),
        T.StructField("ai_plan", T.StringType(), True),
        T.StructField("pain_plans", T.ArrayType(T.StringType()), True),
        T.StructField("queue_plan", T.StringType(), True),
    ]
)

DANMAKU_PAYLOAD_SCHEMA = T.StructType(
    [
        T.StructField("label", DANMAKU_LABEL_SCHEMA, True),
        T.StructField("plan", T.StringType(), True),
    ]
)

CLEAN_COMMENT_SCHEMA = T.StructType(
    [
        T.StructField("record", COMMENT_RECORD_SCHEMA, True),
        T.StructField("reason", T.StringType(), True),
    ]
)

CLEAN_DANMAKU_SCHEMA = T.StructType(
    [
        T.StructField("record", DANMAKU_RECORD_SCHEMA, True),
        T.StructField("reason", T.StringType(), True),
    ]
)
