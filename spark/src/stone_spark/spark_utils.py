"""SparkSession 创建、文本计划输出、run report 落盘的小工具。"""

from __future__ import annotations

import json
import os
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def create_spark(app_name: str, master: str | None = None):
    from pyspark.sql import SparkSession

    builder = (
        SparkSession.builder.appName(app_name)
        .config("spark.sql.session.timeZone", "Asia/Shanghai")
        .config("spark.sql.shuffle.partitions", os.environ.get("STONE_SHUFFLE_PARTITIONS", "8"))
        .config("spark.sql.ansi.enabled", "false")
        .config("spark.ui.enabled", os.environ.get("STONE_SPARK_UI", "false"))
    )
    # Windows 本地模式下多 Python worker 并发容易触发连接重置；开发默认单 worker，
    # 正式集群请通过 spark-submit --master 或 STONE_SPARK_MASTER 指定（如 yarn）。
    default_master = "local[1]" if os.name == "nt" else "local[*]"
    resolved_master = master or os.environ.get("STONE_SPARK_MASTER") or default_master
    builder = builder.master(resolved_master)
    spark = builder.getOrCreate()
    spark.sparkContext.setLogLevel(os.environ.get("STONE_SPARK_LOG_LEVEL", "WARN"))
    return spark


def write_text_plans(df, path: Path) -> None:
    """把一列名为 value 的 JSON 字符串写为目录（part 文件均为 JSONL）。"""
    target = str(path)
    if path.exists():
        shutil.rmtree(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.select("value").write.mode("overwrite").text(target)


def write_single_jsonl(lines: list[str], path: Path) -> None:
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True, exist_ok=True)
    (path / "part-00000.jsonl").write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def remove_dir(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path)
